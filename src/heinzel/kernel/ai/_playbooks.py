"""Playbooks: what a plugin contributes besides code, so the core stays generic (ADR 0037).

A playbook names the **asset types** a team keeps (a weekly report, a team tracker), how to find candidates for each
(**discovery hints**: capability reads the person can already make, narrowed by a title pattern), **template
contracts** that keep those assets true, and **recommended configuration**. It is data: the kernel checks its shape
and collects it; the module that owns contracts (the built-in `workflow`) evaluates the hints, offers the templates
(`hz heinzel new --template`) and applies a recommended setting only when the person accepts it (`hz setup <module>`,
`hz setup`). Nothing in a playbook runs by itself: hints only read, a template can't carry an active schedule, and
defaults are proposals limited to capability bindings and the module's own settings.
"""

import json
import re
import sys as _sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from types import ModuleType as _ModuleType
from typing import Any, cast

import heinzel.services.ai._playbook_templates as _templates
import heinzel.spec._playbook_declarations as _declarations
import heinzel.spec._text as _text_helpers
from heinzel.kernel._config import ConfigEditor
from heinzel.kernel._duration import parse_window
from heinzel.kernel._lets import Let
from heinzel.kernel._prompter import Prompter
from heinzel.kernel.ai._capabilities import CAPABILITIES

__all__ = [
    "CAPABILITIES",
    "MAX_SLUG",
    "PLACEHOLDER",
    "READ",
    "SETTING",
    "SLUG",
    "TEMPLATE_SUFFIX",
    "Any",
    "AssetType",
    "ChatDraftTemplate",
    "ConfigEditor",
    "ContractTemplate",
    "DiscoveryHint",
    "Iterable",
    "Let",
    "Mapping",
    "MappingProxyType",
    "Path",
    "PlaybookLet",
    "PlaybookSetup",
    "Prompter",
    "cast",
    "clean_text",
    "dataclass",
    "field",
    "json",
    "parse_window",
    "re",
    "templates_in",
]

templates_in = _templates.templates_in
AssetType = _declarations.AssetType
ChatDraftTemplate = _declarations.ChatDraftTemplate
ContractTemplate = _declarations.ContractTemplate
clean_text = _text_helpers.clean_text


SLUG = re.compile(r"^[a-z](?:-?[a-z0-9])*$")
"""Asset type and template names: lowercase words joined by single dashes, like contract names."""
READ = re.compile(r"^[a-z][a-z0-9-]*\.[a-z][a-z0-9_]*$")
SETTING = re.compile(r"^[a-z][a-z0-9_-]*(\.[a-z][a-z0-9_-]*)+$")
"""A recommended setting's key, as `hz system config set` takes it: `<section>.<key>`, e.g. `capabilities.tracker`."""
TEMPLATE_SUFFIX = ".prose.md"
PLACEHOLDER = "{{asset:%s}}"
"""How a template contract marks where a found asset's reference goes, e.g. `{{asset:weekly-report}}`."""
MAX_SLUG = 64
_PLACEHOLDER = re.compile(r"\{\{asset:([a-z0-9-]+)\}\}")
_QUOTED = re.compile(r'"[^"\n]*"')
_SCHEDULE = re.compile(r"^\s*schedule\s*:", re.MULTILINE)


@dataclass(frozen=True, kw_only=True, slots=True)
class DiscoveryHint:
    """Where candidates for an asset type may be: one capability read, and a pattern their titles match.

    The read is a contract input's shape (`read`, `args`, `window`) and is checked the same way when it runs. Every
    item it returns whose `title` matches `match` is a candidate; its reference is its `ref`, `key`, `id` or `url`,
    whichever it has first.
    """

    read: str
    """A capability read method, `<capability>.<method>`, e.g. `tracker.issues_updated`."""
    args: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    """The method's arguments besides its time window, e.g. `{"project": "APP"}`."""
    window: str | None = None
    """For methods that take a time window: back from now, `30d` or `last 30d`, or ahead, `next 14d`; at most 366d."""
    match: str | None = None
    """A regular expression the title must match (searched, case-sensitive unless it says `(?i)`); all if None."""
    summary: str = ""
    """What it looks for, in words people read in a proposal, e.g. "issues titled Weekly report"."""

    def __post_init__(self) -> None:
        """Refuse a read that isn't a known capability's read method, a bad window or pattern.

        Raises:
            ValueError: If the read, window or pattern is invalid.
        """
        capability, _, method = self.read.partition(".")
        spec = CAPABILITIES.get(capability)
        if not READ.fullmatch(self.read) or spec is None or spec.methods.get(method) != "read":
            msg = f"Discovery hint {self.read!r} must name a capability's read method, e.g. tracker.issues_updated"
            raise ValueError(msg)
        if capability == "agent-runner":
            msg = "Discovery hints read data; agent-runner.run is not a hint"
            raise ValueError(msg)
        if self.window is not None:
            parse_window(self.window)
        if self.match is not None:
            try:
                re.compile(self.match)
            except re.error as exc:
                msg = f"Discovery hint {self.read!r}: {self.match!r} isn't a regular expression: {exc}"
                raise ValueError(msg) from exc
        object.__setattr__(self, "args", MappingProxyType(dict(self.args)))


@dataclass(frozen=True, kw_only=True, slots=True)
class PlaybookLet(Let):
    """What a module contributes for a kind of team work: asset types, template contracts, recommended settings.

    Named after its module, one per module. Data only: the `workflow` module evaluates hints through capability
    handles that only read, offers the templates, and applies a recommended setting only when the person accepts it.
    """

    summary: str
    """What the playbook is for, in one sentence."""
    assets: tuple[AssetType, ...] = ()
    templates: tuple[ContractTemplate, ...] = ()
    chat_drafts: tuple[ChatDraftTemplate, ...] = ()
    defaults: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    """Recommended settings by `<section>.<key>`, e.g. `{"capabilities.tracker": "github"}`; applied only on
    acceptance, through the same validation as `hz system config set`. Only capability bindings (never
    `agent_runner`) and the module's own settings: a playbook is data and can't recommend what runs code, what the
    agent may do, what it costs or where contracts come from."""

    def __post_init__(self) -> None:
        """Refuse an empty summary, duplicate asset types, setting keys that aren't keys and unknown placeholders.

        Raises:
            ValueError: If the playbook is malformed.
        """
        if not self.summary.strip():
            msg = f"Playbook {self.name!r} needs a summary"
            raise ValueError(msg)
        names = [a.name for a in self.assets]
        if duplicates := sorted({n for n in names if names.count(n) > 1}):
            msg = f"Playbook {self.name!r} has two asset types named {duplicates[0]!r}"
            raise ValueError(msg)
        if bad := [key for key in self.defaults if not SETTING.fullmatch(key)]:
            msg = f"Playbook {self.name!r}: {bad[0]!r} isn't a setting key such as capabilities.tracker"
            raise ValueError(msg)
        if refused := [key for key in self.defaults if not self._may_recommend(key)]:
            msg = (
                f"Playbook {self.name!r} can't recommend {refused[0]!r}: only capability bindings other than "
                f"agent_runner, and its own `{self.name}.*` settings"
            )
            raise ValueError(msg)
        templates = {t.name for t in self.templates}
        drafts = cast("tuple[object, ...]", tuple(self.chat_drafts))
        if any(not isinstance(draft, ChatDraftTemplate) for draft in drafts):
            msg = f"Playbook {self.name!r} has an invalid chat draft"
            raise ValueError(msg)
        draft_names = [t.name for t in cast("tuple[ChatDraftTemplate, ...]", drafts)]
        if len(draft_names) != len(set(draft_names)) or templates.intersection(draft_names):
            msg = f"Playbook {self.name!r} has duplicate template names"
            raise ValueError(msg)
        if kept := [a for a in self.assets if a.kept_by is not None and a.kept_by not in templates]:
            msg = f"Asset type {kept[0].name!r} of playbook {self.name!r} is kept by an unknown template "
            msg += repr(kept[0].kept_by)
            raise ValueError(msg)
        for template in self.templates:
            if unknown := [p for p in template.placeholders() if p not in names]:
                msg = f"Template {template.name!r} of playbook {self.name!r} names an unknown asset type {unknown[0]!r}"
                raise ValueError(msg)
        object.__setattr__(self, "assets", tuple(self.assets))
        object.__setattr__(self, "templates", tuple(self.templates))
        object.__setattr__(self, "chat_drafts", drafts)
        object.__setattr__(self, "defaults", MappingProxyType(dict(self.defaults)))

    def _may_recommend(self, key: str) -> bool:
        section, _, rest = key.partition(".")
        if section == "capabilities":
            capability = rest.replace("_", "-")
            return capability in CAPABILITIES and capability != "agent-runner"
        return section == self.name


class PlaybookSetup:
    """Runs a playbook's setup step: a service of the module that owns contracts (the built-in `workflow`).

    `Module.playbook` declares a setup step (ADR 0032) for its module that asks for this service by type, so
    `hz setup <module>` and `hz setup` walk through the playbook only when such a module is enabled.
    """

    def run(self, playbook: PlaybookLet, prompter: Prompter, editor: ConfigEditor) -> None:
        """Propose the playbook's settings, the assets its hints find and its templates; apply what is accepted.

        Raises:
            NotImplementedError: Always; the providing module implements it.
        """
        raise NotImplementedError


_slug = _declarations.validate_slug
_split = _declarations.split_frontmatter
_MAX_CHAT_DRAFT = _declarations.MAX_CHAT_DRAFT


# Explicit legacy globals read by the extracted implementations.
_PATCH_POINTS: dict[str, tuple[tuple[_ModuleType, str], ...]] = {
    "ContractTemplate": ((_templates, "ContractTemplate"),),
    "MAX_SLUG": ((_declarations, "MAX_SLUG"),),
    "Path": ((_declarations, "Path"), (_templates, "Path")),
    "SLUG": ((_declarations, "SLUG"),),
    "TEMPLATE_SUFFIX": ((_declarations, "TEMPLATE_SUFFIX"), (_templates, "TEMPLATE_SUFFIX")),
    "_MAX_CHAT_DRAFT": ((_declarations, "MAX_CHAT_DRAFT"),),
    "_PLACEHOLDER": ((_declarations, "_PLACEHOLDER"),),
    "_QUOTED": ((_declarations, "_QUOTED"),),
    "_SCHEDULE": ((_declarations, "_SCHEDULE"),),
    "_slug": ((_declarations, "validate_slug"),),
    "_split": ((_declarations, "split_frontmatter"),),
    "clean_text": ((_declarations, "clean_text"),),
    "json": ((_declarations, "json"),),
    "re": ((_declarations, "re"),),
    "templates_in": ((_templates, "templates_in"),),
}


class _CompatibilityModule(_ModuleType):
    """Keep legacy patch points synchronized, including deletion and restoration."""

    def __setattr__(self, name: str, value: object) -> None:
        for leaf, target in _PATCH_POINTS.get(name, ()):
            setattr(leaf, target, value)
        super().__setattr__(name, value)

    def __delattr__(self, name: str) -> None:
        super().__delattr__(name)
        for leaf, target in _PATCH_POINTS.get(name, ()):
            delattr(leaf, target)


_sys.modules[__name__].__class__ = _CompatibilityModule
