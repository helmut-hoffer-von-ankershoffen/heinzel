"""Pure playbook asset and template declarations (ADR 0037)."""

import json
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from heinzel.spec._text import clean_text


def _published[T](contract: type[T]) -> type[T]:
    """Preserve resident public classes before building their dependents."""
    contract.__module__ = "heinzel.kernel.ai._playbooks"
    for path in ("heinzel.kernel.ai._playbooks", "heinzel.kernel._playbooks"):
        resident = sys.modules.get(path)
        if resident is not None and contract.__name__ in vars(resident):
            return cast("type[T]", vars(resident)[contract.__name__])
    return contract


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


MAX_CHAT_DRAFT = 4000


def validate_slug(kind: str, name: str) -> None:
    if not SLUG.fullmatch(name) or len(name) > MAX_SLUG:
        msg = f"{kind} name {name!r} must be lowercase words joined by single dashes, at most {MAX_SLUG} characters"
        raise ValueError(msg)


@_published
@dataclass(frozen=True, kw_only=True, slots=True)
class AssetType:
    """A kind of thing a team keeps true, such as its weekly report, with where to look for it."""

    name: str
    """Lowercase words joined by dashes, e.g. `weekly-report`; templates refer to it as `{{asset:<name>}}`."""
    description: str
    """What it is, for the person choosing which of the candidates it is."""
    hints: tuple[Any, ...] = ()
    kept_by: str | None = None
    """The playbook's template whose output keeps this asset true, e.g. a rolling report document kept by the
    weekly report contract. Drafts are local today; the approved version is read from where the asset lives."""

    def __post_init__(self) -> None:
        """Refuse a bad name or an empty description.

        Raises:
            ValueError: If the name isn't a slug or the description is empty.
        """
        validate_slug("Asset type", self.name)
        if not self.description.strip():
            msg = f"Asset type {self.name!r} needs a description; people choose candidates by it"
            raise ValueError(msg)
        object.__setattr__(self, "hints", tuple(self.hints))


@_published
@dataclass(frozen=True, kw_only=True, slots=True)
class ChatDraftTemplate:
    """Inert, untrusted draft material for chat, never a legacy workflow contract."""

    name: str
    text: str

    def __post_init__(self) -> None:
        """Validate a bounded text snapshot.

        Raises:
            ValueError: If the name or text is invalid.
        """
        validate_slug("Chat draft", self.name)
        text = cast("object", self.text)
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_CHAT_DRAFT:
            msg = f"Chat draft {self.name!r} must contain at most 4000 characters"
            raise ValueError(msg)
        if re.search(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", self.text):
            msg = f"Chat draft {self.name!r} contains unsupported control characters"
            raise ValueError(msg)
        try:
            self.text.encode("utf-8")
        except UnicodeError as exc:
            msg = f"Chat draft {self.name!r} is not valid UTF-8"
            raise ValueError(msg) from exc


@_published
@dataclass(frozen=True, kw_only=True, slots=True)
class ContractTemplate:
    """A workflow contract a playbook offers: the text of a `<name>.prose.md`, with `{{asset:<type>}}` placeholders."""

    name: str
    text: str

    def __post_init__(self) -> None:
        """Refuse a bad name, an empty text, an active schedule and placeholders outside double-quoted strings.

        A schedule is the person's decision, never a plugin's: a template that had one would run on the daemon the
        moment it is written. A placeholder belongs in a double-quoted YAML string in the frontmatter, where a filled
        reference stays one string; anywhere else it could add keys or reach the agent's instructions.

        Raises:
            ValueError: If the template breaks one of these rules.
        """
        validate_slug("Template", self.name)
        if not self.text.strip():
            msg = f"Template {self.name!r} is empty"
            raise ValueError(msg)
        frontmatter, body = split_frontmatter(self.text)
        if _SCHEDULE.search(frontmatter):
            msg = f"Template {self.name!r} has an active schedule; comment it out: the person decides when it runs"
            raise ValueError(msg)
        if _PLACEHOLDER.search(body):
            msg = f"Template {self.name!r} has a placeholder outside the frontmatter; put them in its input arguments"
            raise ValueError(msg)
        for line in frontmatter.splitlines():
            quoted = [m.span() for m in _QUOTED.finditer(line)]
            for match in _PLACEHOLDER.finditer(line):
                if not any(start < match.start() and match.end() < end for start, end in quoted):
                    msg = f"Template {self.name!r}: put {match.group(0)} in a double-quoted string, e.g. ref: "
                    msg += f'"{match.group(0)}"'
                    raise ValueError(msg)

    @classmethod
    def from_file(cls, path: Path) -> "ContractTemplate":
        """The template in `path`, named after the file: `weekly-report.prose.md` is `weekly-report`.

        Raises:
            ValueError: If the file isn't a `*.prose.md`, or its name or text is invalid.
            OSError: If it can't be read.
        """
        if not path.name.endswith(TEMPLATE_SUFFIX):
            msg = f"Template {path} must be a {TEMPLATE_SUFFIX} file"
            raise ValueError(msg)
        return cls(name=path.name.removesuffix(TEMPLATE_SUFFIX), text=path.read_text(encoding="utf-8"))

    def fill(self, assets: Mapping[str, str]) -> str:
        """The text with the placeholders of `assets` replaced by their references; the others stay as they are.

        One pass, so a reference that looks like a placeholder stays as it is. A reference is cleaned (`clean_text`)
        and inserted JSON-escaped into the double-quoted string its placeholder is in, which stays one string.
        """

        def replace(match: re.Match[str]) -> str:
            ref = assets.get(match.group(1))
            return match.group(0) if ref is None else json.dumps(clean_text(ref), ensure_ascii=False)[1:-1]

        return _PLACEHOLDER.sub(replace, self.text)

    def placeholders(self) -> list[str]:
        """The asset types its placeholders name, in order of first use."""
        return list(dict.fromkeys(_PLACEHOLDER.findall(self.text)))


def split_frontmatter(text: str) -> tuple[str, str]:
    """The frontmatter between the leading `---` lines and the rest; no frontmatter, everything is body."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return "", text
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return "".join(lines[1:index]), "".join(lines[index + 1 :])
    return "".join(lines[1:]), ""


# Keep serialized callable references on their established lookup paths.
for _callable, _legacy_name in (
    (validate_slug, "_slug"),
    (split_frontmatter, "_split"),
):
    _callable.__module__ = "heinzel.kernel.ai._playbooks"
    _callable.__name__ = _legacy_name
    _callable.__qualname__ = _legacy_name
