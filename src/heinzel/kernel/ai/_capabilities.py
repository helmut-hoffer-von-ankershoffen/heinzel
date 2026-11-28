"""Capabilities: named protocols the core defines, with the access mode of every method (ADR 0028, published path).

The declarations live in `heinzel.spec._capability_types`: `Capability` and `Requirement` keep this module as their
`__module__`, and the functions read `CAPABILITIES` here at call time, so setting it here (a test's `monkeypatch`)
still applies. The protocols load from their published paths first, so the table names what this process holds.
"""

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal, cast

from heinzel.kernel._calendar_sources import CalendarSources
from heinzel.kernel._protocols import (
    Calendar,
    Chat,
    CodeHost,
    Directory,
    Documents,
    Mail,
    MailQuery,
    Meetings,
    TeamGraph,
    Tracker,
    free_busy_people,
)
from heinzel.kernel.ai._agents import AgentRunner
from heinzel.kernel.ai._ai import AiAccess
from heinzel.kernel.ai._ai_models import AiModels
from heinzel.spec import _capability_types as _types
from heinzel.spec._capability_types import (
    ADAPTER_NAME,
    MODES,
    NO_ADAPTER,
    Capability,
    Mode,
    Requirement,
    capability_of,
    declared_unsupported,
    parse_requirements,
)

_ADAPTER = ADAPTER_NAME
CAPABILITIES: Mapping[str, Capability] = _types.registered_capabilities()
"""Every capability the core defines, by name."""

__all__ = [
    "CAPABILITIES",
    "MODES",
    "NO_ADAPTER",
    "_ADAPTER",
    "AgentRunner",
    "AiAccess",
    "AiModels",
    "Any",
    "Calendar",
    "CalendarSources",
    "Callable",
    "Capability",
    "Chat",
    "CodeHost",
    "Directory",
    "Documents",
    "Iterable",
    "Literal",
    "Mail",
    "MailQuery",
    "Mapping",
    "MappingProxyType",
    "Meetings",
    "Mode",
    "Requirement",
    "TeamGraph",
    "Tracker",
    "capability_of",
    "cast",
    "dataclass",
    "declared_unsupported",
    "field",
    "free_busy_people",
    "parse_requirements",
    "re",
]
