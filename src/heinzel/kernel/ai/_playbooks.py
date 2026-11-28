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
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast

import heinzel.services.ai._playbook_setup as _setup
import heinzel.services.ai._playbook_templates as _templates
import heinzel.spec._playbook_declarations as _declarations
import heinzel.spec._text as _text_helpers
from heinzel.kernel._config import ConfigEditor
from heinzel.kernel._duration import parse_window
from heinzel.kernel._lets import Let
from heinzel.kernel._prompter import Prompter
from heinzel.kernel.ai._capabilities import CAPABILITIES
from heinzel.spec._published import PatchPoints, keep_patch_points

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


SLUG = _declarations.SLUG
"""Asset type and template names: lowercase words joined by single dashes, like contract names."""
READ = _declarations.READ
SETTING = _declarations.SETTING
"""A recommended setting's key, as `hz system config set` takes it: `<section>.<key>`, e.g. `capabilities.tracker`."""
TEMPLATE_SUFFIX = _declarations.TEMPLATE_SUFFIX
PLACEHOLDER = _declarations.PLACEHOLDER
"""How a template contract marks where a found asset's reference goes, e.g. `{{asset:weekly-report}}`."""
MAX_SLUG = _declarations.MAX_SLUG
_PLACEHOLDER = re.compile(r"\{\{asset:([a-z0-9-]+)\}\}")
_QUOTED = re.compile(r'"[^"\n]*"')
_SCHEDULE = re.compile(r"^\s*schedule\s*:", re.MULTILINE)


DiscoveryHint = _declarations.DiscoveryHint
PlaybookLet = _declarations.PlaybookLet
PlaybookSetup = _setup.PlaybookSetup


_slug = _declarations.validate_slug
_split = _declarations.split_frontmatter
_MAX_CHAT_DRAFT = _declarations.MAX_CHAT_DRAFT


# Explicit legacy globals read by the extracted implementations.
_PATCH_POINTS: PatchPoints = {
    "CAPABILITIES": ((_declarations, "CAPABILITIES"),),
    "ContractTemplate": ((_templates, "ContractTemplate"),),
    "MAX_SLUG": ((_declarations, "MAX_SLUG"),),
    "Path": ((_declarations, "Path"), (_templates, "Path")),
    "READ": ((_declarations, "READ"),),
    "SETTING": ((_declarations, "SETTING"),),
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
    "parse_window": ((_declarations, "parse_window"),),
    "re": ((_declarations, "re"),),
    "templates_in": ((_templates, "templates_in"),),
}


keep_patch_points(__name__)
