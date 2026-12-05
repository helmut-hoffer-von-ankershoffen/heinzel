"""Narrow explicit owner recovery of legacy daemon integration (ADR 0132).

`heinzel.kernel._daemon_recovery` stays the published path and is this very module: every class and function keeps it as
its `__module__`, a setting made at either path (a test's `monkeypatch`) is seen by both, and a module loaded fresh
beneath a process that held the published module serves that resident namespace.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from heinzel.spec._published import publish_namespace as _publish_namespace


@dataclass(frozen=True, slots=True)
class DaemonRecoverySelection:
    """The dedicated head's validated standard receipt, bound again by the daemon authority."""

    standard_receipt: Path
    content: bytes


class DaemonRecoveryPlan(BaseModel):
    """An immutable read-only observation; the digest is explicit removal consent."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    historical_profile: Literal["unknown"] = "unknown"
    facts: dict[str, JsonValue]


class DaemonRecoveryResult(BaseModel):
    """A historical terminal operation, not a claim about the current service."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    status: Literal["retired", "restored"]
    message: str


@dataclass(frozen=True, slots=True)
class DaemonLegacyRecovery:
    """Trusted candidate console only; ordinary lifecycle operations never invoke it."""

    plan: Callable[[], DaemonRecoveryPlan]
    retire: Callable[[str], DaemonRecoveryResult]
    restore_plan: Callable[[str], DaemonRecoveryPlan]
    restore: Callable[[str, str], DaemonRecoveryResult]


@dataclass(frozen=True, slots=True)
class DaemonPackageHandoverRecovery:
    """Candidate console for one verified post-trial automatic update interruption."""

    # Separately reviewed incident SHA-256s: mutation, request, automatic updater failure.
    plan: Callable[[tuple[str, str, str]], dict[str, JsonValue]]
    resume: Callable[[tuple[str, str, str], str], dict[str, JsonValue]]


@dataclass(frozen=True, slots=True)
class DaemonInterruptedUpdateRecovery:
    """Candidate console for an interrupted 0.9.54 installation with a broken checkpoint."""

    plan: Callable[[], dict[str, JsonValue]]


# The kernel path stays the home of every class and function (pickles, resident processes).
_publish_namespace(globals(), "heinzel.kernel._daemon_recovery")
