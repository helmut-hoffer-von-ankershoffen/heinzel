"""What an agent may do with an operation that changes things: the write policy per operation (ADR 0162, amends 0045).

Every write operation carries a marker, `@module.operation(..., agents=...)`:

- `direct`: an agent's call runs at once and is audited;
- `approve`: an agent's call never runs by itself: in a Heinzel's chat it is proposed to the person (`ActionGate`),
  for an outside agent over MCP it is refused with the command the person can run;
- `never`: the person's own operations (confirming, declining, approving): refused on every agent path;
- `propose`: the behaviour before this policy (proposed in a chat, run over MCP), for code not yet reviewed.

No marker means `propose`. The marker is the operation's own word, so the kernel bounds it: a plugin's write that
requires a capability which reaches other people (`CEILING`) is never above `approve`, whatever it declares.
A marker may depend on the call's arguments (`ByArguments`): changing a bookmark's address is `approve`, renaming it
is `direct`. Rule for whoever marks an operation: the marker is at least as strict as everything the operation can
trigger.

The caller of an operation (`Caller`) is set by the head that authenticated the call, read from a context variable
and injected by type. It is never built from arguments, and an operation asking for it without one is refused.

This is the published path: the declarations live in `heinzel.spec._agent_write_policy`, the caller's context
variable, the write budget and the audit line in `heinzel.services.ai._callers`. Classes keep this module as their
`__module__`, and setting a historical name here (a test's `monkeypatch`) reaches the code that reads it.
"""

import contextlib
import hashlib
import hmac
import json
import logging
import re
import secrets
import sys as _sys
import threading
import time
from collections import deque
from collections.abc import Callable, Generator, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from types import ModuleType as _ModuleType
from typing import TYPE_CHECKING, Any, Final, Literal, get_args

from heinzel.kernel._errors import HeinzelError
from heinzel.kernel._logging import get_logger, log_event

if TYPE_CHECKING:
    from heinzel.services.ai._callers import (
        WriteBudget,
        audit,
        audit_write,
        caller_or_none,
        calling,
        current_caller,
    )
    from heinzel.spec._agent_write_policy import (
        AGENT_WRITES,
        ATTENDED,
        CEILING,
        HUMAN_AUTHENTICATIONS,
        SESSION_ARGUMENTS,
        UNATTENDED,
        AgentWriteLog,
        AgentWrites,
        Budget,
        ByArguments,
        Caller,
        CallerKind,
        WriteOutcome,
        agent_writes,
        arguments_digest,
        bound_to_caller,
        declared_agent_writes,
        person_caller,
        reaches_people,
        stricter,
        target_of,
    )

_RESIDENT_PATH = "heinzel.kernel._agent_writes"
"""Where 0.9.52 and 0.9.53 defined these names; such a process still holds that module after a wheel swap."""

# Each name of this path: which leaf serves it, and under which name.
_EXPORTS: dict[str, tuple[str, str]] = {
    **{
        name: ("policy", name)
        for name in (
            "AGENT_WRITES",
            "ATTENDED",
            "CEILING",
            "HUMAN_AUTHENTICATIONS",
            "SESSION_ARGUMENTS",
            "UNATTENDED",
            "AgentWriteLog",
            "AgentWrites",
            "Budget",
            "ByArguments",
            "Caller",
            "CallerKind",
            "WriteOutcome",
            "agent_writes",
            "arguments_digest",
            "bound_to_caller",
            "declared_agent_writes",
            "person_caller",
            "reaches_people",
            "stricter",
            "target_of",
        )
    },
    "_ID": ("policy", "ID_PATTERN"),
    "_PROCESS_SALT": ("policy", "PROCESS_SALT"),
    "_STRICTNESS": ("policy", "STRICTNESS"),
    **{
        name: ("runtime", name)
        for name in ("WriteBudget", "audit", "audit_write", "caller_or_none", "calling", "current_caller")
    },
    "_caller": ("runtime", "caller_variable"),
}

# Historical globals the moved code reads at call time, with the leaf names it reads them by.
_READ_AT_CALL: dict[str, tuple[tuple[str, str], ...]] = {
    "_STRICTNESS": (("policy", "STRICTNESS"),),
    "CEILING": (("policy", "CEILING"),),
    "AGENT_WRITES": (("policy", "AGENT_WRITES"),),
    "HUMAN_AUTHENTICATIONS": (("policy", "HUMAN_AUTHENTICATIONS"),),
    "SESSION_ARGUMENTS": (("policy", "SESSION_ARGUMENTS"),),
    "_ID": (("policy", "ID_PATTERN"),),
    "_PROCESS_SALT": (("policy", "PROCESS_SALT"),),
    "ByArguments": (("policy", "ByArguments"),),
    "Caller": (("policy", "Caller"),),
    "stricter": (("policy", "stricter"),),
    "reaches_people": (("policy", "reaches_people"),),
    "HeinzelError": (("policy", "HeinzelError"), ("runtime", "HeinzelError")),
    "ATTENDED": (("runtime", "ATTENDED"),),
    "UNATTENDED": (("runtime", "UNATTENDED"),),
    "_caller": (("runtime", "caller_variable"),),
    "audit": (("runtime", "audit"),),
    "log_event": (("runtime", "log_event"),),
    "target_of": (("runtime", "target_of"),),
    "arguments_digest": (("runtime", "arguments_digest"),),
    "logging": (("runtime", "logging"),),
    "time": (("runtime", "time"),),
}


def _leaves() -> dict[str, _ModuleType]:
    """The modules behind this path: the resident 0.9.52 or 0.9.53 one when a process holds it, else spec and services.

    A process of those releases keeps one `Caller`, one context variable and one write log type across the swap.
    """
    resident = _sys.modules.get(_RESIDENT_PATH)
    if resident is not None and all(name in vars(resident) for name in _EXPORTS):
        return {"policy": resident, "runtime": resident, "resident": resident}
    import heinzel.services.ai._callers as runtime  # noqa: PLC0415 - only a generation without a resident module
    import heinzel.spec._agent_write_policy as policy  # noqa: PLC0415 - only a generation without a resident module

    return {"policy": policy, "runtime": runtime}


def _patch_points(leaves: dict[str, _ModuleType]) -> dict[str, tuple[tuple[_ModuleType, str], ...]]:
    """Where setting a historical name must land: the resident module under its own name, else each leaf."""
    if "resident" in leaves:
        return {name: ((leaves["resident"], name),) for name in _READ_AT_CALL}
    return {name: tuple((leaves[kind], target) for kind, target in found) for name, found in _READ_AT_CALL.items()}


_sources = _leaves()
_PATCH_POINTS = _patch_points(_sources)


def _export(name: str) -> object:
    """The object behind one name of this path, from the resident module or the leaf that now defines it."""
    if "resident" in _sources:
        return vars(_sources["resident"])[name]
    kind, target = _EXPORTS[name]
    return vars(_sources[kind])[target]


if not TYPE_CHECKING:
    AGENT_WRITES = _export("AGENT_WRITES")
    ATTENDED = _export("ATTENDED")
    CEILING = _export("CEILING")
    HUMAN_AUTHENTICATIONS = _export("HUMAN_AUTHENTICATIONS")
    SESSION_ARGUMENTS = _export("SESSION_ARGUMENTS")
    UNATTENDED = _export("UNATTENDED")
    AgentWriteLog = _export("AgentWriteLog")
    AgentWrites = _export("AgentWrites")
    Budget = _export("Budget")
    ByArguments = _export("ByArguments")
    Caller = _export("Caller")
    CallerKind = _export("CallerKind")
    WriteOutcome = _export("WriteOutcome")
    agent_writes = _export("agent_writes")
    arguments_digest = _export("arguments_digest")
    bound_to_caller = _export("bound_to_caller")
    declared_agent_writes = _export("declared_agent_writes")
    person_caller = _export("person_caller")
    reaches_people = _export("reaches_people")
    stricter = _export("stricter")
    target_of = _export("target_of")
    WriteBudget = _export("WriteBudget")
    audit = _export("audit")
    audit_write = _export("audit_write")
    caller_or_none = _export("caller_or_none")
    calling = _export("calling")
    current_caller = _export("current_caller")
    _ID = _export("_ID")
    _PROCESS_SALT = _export("_PROCESS_SALT")
    _STRICTNESS = _export("_STRICTNESS")
    _caller = _export("_caller")

__all__ = [
    "AGENT_WRITES",
    "ATTENDED",
    "CEILING",
    "HUMAN_AUTHENTICATIONS",
    "SESSION_ARGUMENTS",
    "TYPE_CHECKING",
    "UNATTENDED",
    "AgentWriteLog",
    "AgentWrites",
    "Any",
    "Budget",
    "ByArguments",
    "Callable",
    "Caller",
    "CallerKind",
    "ContextVar",
    "Final",
    "Generator",
    "HeinzelError",
    "Literal",
    "Mapping",
    "WriteBudget",
    "WriteOutcome",
    "agent_writes",
    "arguments_digest",
    "audit",
    "audit_write",
    "bound_to_caller",
    "caller_or_none",
    "calling",
    "contextlib",
    "current_caller",
    "dataclass",
    "declared_agent_writes",
    "deque",
    "get_args",
    "get_logger",
    "hashlib",
    "hmac",
    "json",
    "log_event",
    "logging",
    "person_caller",
    "re",
    "reaches_people",
    "secrets",
    "stricter",
    "target_of",
    "threading",
    "time",
]


class _CompatibilityModule(_ModuleType):
    """Keep historical patch points synchronized, including deletion and restoration."""

    def __setattr__(self, name: str, value: object) -> None:
        for leaf, target in _PATCH_POINTS.get(name, ()):
            setattr(leaf, target, value)
        super().__setattr__(name, value)

    def __delattr__(self, name: str) -> None:
        super().__delattr__(name)
        for leaf, target in _PATCH_POINTS.get(name, ()):
            delattr(leaf, target)


_sys.modules[__name__].__class__ = _CompatibilityModule
