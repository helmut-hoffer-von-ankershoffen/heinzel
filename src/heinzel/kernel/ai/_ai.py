"""The AI access capability: how hz reaches AI, whatever the way (ADR 0057).

An option is one way to reach AI: the Claude Code CLI, a model API through Pydantic AI, a company gateway CLI. Its
adapter says whether it is there and signed in without spending anything (`status`), and runs one cheap live check
when asked (`test`). `[capabilities] ai_access` is the one choice; the `ai` module lists every installed option.

This is the published path: the declarations live in `heinzel.spec._ai_access`, recording usage in
`heinzel.services.ai._usage`. Classes keep this module as their `__module__`, and setting a historical name here (a
test's `monkeypatch` of `datetime`) reaches the code that reads it.
"""

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Any, Literal, Protocol, cast

from pydantic import Field, StringConstraints, model_validator

import heinzel.spec._ai_access as _access
from heinzel.kernel.ai._agents import AgentResult, Billing, Effort
from heinzel.services.ai import _usage
from heinzel.services.ai._usage import record_usage
from heinzel.spec._ai_access import (
    COUNTS,
    PLUGIN_CAUSE_PATTERN,
    AccessStatus,
    AccessTest,
    AiAccess,
    AiAccessWebAttempt,
    AiAccessWebSignIn,
    CoreUsageCause,
    UsageCause,
    UsageEntry,
    UsageLog,
)
from heinzel.spec._model import BaseModel
from heinzel.spec._published import PatchPoints, keep_patch_points

__all__ = [
    "COUNTS",
    "PLUGIN_CAUSE_PATTERN",
    "TYPE_CHECKING",
    "UTC",
    "AccessStatus",
    "AccessTest",
    "AgentResult",
    "AiAccess",
    "AiAccessWebAttempt",
    "AiAccessWebSignIn",
    "Annotated",
    "Any",
    "BaseModel",
    "Billing",
    "CoreUsageCause",
    "Effort",
    "Field",
    "Literal",
    "Protocol",
    "StringConstraints",
    "UsageCause",
    "UsageEntry",
    "UsageLog",
    "cast",
    "dataclass",
    "datetime",
    "math",
    "model_validator",
    "record_usage",
]

# Historical globals the moved code reads at call time: setting one here sets it where that code looks.
_PATCH_POINTS: PatchPoints = {
    "COUNTS": ((_access, "COUNTS"),),
    "UTC": ((_access, "UTC"),),
    "UsageLog": ((_usage, "UsageLog"),),
    "datetime": ((_access, "datetime"),),
    "math": ((_access, "math"),),
}


keep_patch_points(__name__)
