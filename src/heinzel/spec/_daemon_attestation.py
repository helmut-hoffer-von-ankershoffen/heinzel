"""Read-only daemon status and separate trusted installation handover contracts.

`heinzel.kernel._daemon_attestation` stays the published path and is this very module: every class and function keeps it
as its `__module__`, a setting made at either path (a test's `monkeypatch`) is seen by both, and a module loaded fresh
beneath a process that held the published module serves that resident namespace.
"""

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from heinzel.spec._published import publish_namespace as _publish_namespace


class DaemonStatusAttestation(Protocol):
    """The version facts another module may check before enabling durable work."""

    installed: bool
    version: str | None
    installed_version: str | None
    version_mismatch: bool


@dataclass(frozen=True, slots=True)
class DaemonAttestation:
    """Read-only daemon status accessor shared across module boundaries."""

    status: Callable[[], DaemonStatusAttestation]
    job_running: Callable[[], bool] = lambda: False
    """Whether a daemon tick is running jobs right now; automatic updates wait for it (ADR 0116)."""
    task_running: Callable[[str], bool] = lambda _task: False
    """Whether the resident background service runs this task (`<module>:<job>`) right now (ADR 0169)."""
    paused: Callable[[], bool] = lambda: False
    """Whether the background service is installed and paused."""
    quarantined: Callable[[], Mapping[str, str]] = dict[str, str]
    """The jobs (`<module>:<job>`) it no longer runs after repeated failures, each with since when and why."""
    serving: Callable[[], bool] = lambda: False
    """Whether it is alive and starts jobs now, also when it runs in a terminal and is not installed."""


@dataclass(frozen=True, slots=True)
class DaemonHandoverPlan:
    """Opaque pre-change state, not a running-process or code attestation."""

    active: bool
    platform: str
    unit_signature: str | None


@dataclass(frozen=True, slots=True)
class DaemonHandoverRequest:
    """Manager request result; acceptance is not an execution observation."""

    requested: bool
    reason: str
    request_id: str | None = None


@dataclass(frozen=True, slots=True)
class DaemonHandoverObservation:
    """Manager-bound local tick metadata, not publisher or executable-code attestation."""

    request_id: str
    version: str
    fingerprint: str
    contributions: tuple[tuple[str, str, str], ...]
    tick_at: str
    old_unit_signature: str
    new_unit_signature: str


@dataclass(frozen=True, slots=True)
class DaemonHandoverAssessment:
    """A caller's explicit target compared with a fresh local tick observation."""

    status: Literal["pending", "matched", "mismatched"]
    observed: DaemonHandoverObservation | None


class DaemonMutationScope(Protocol):
    """Trusted, operation-scoped lifecycle mutation; it is not a human authorization."""

    @property
    def checkpoint_matched(self) -> bool:
        """Whether a continuity checkpoint matched before the mutation."""
        ...

    def capture(self) -> DaemonHandoverPlan:
        """Capture the pre-change daemon state once."""
        ...

    def record_added(self, constraints: tuple[str, ...], options: Mapping[str, object]) -> None:
        """Note, before uv runs, the receipt constraints and resolver options this change adds for that time."""
        ...

    def verified_complete(self, expected: str) -> None:
        """Validate the caller's independently checked generation and durable checkpoint."""
        ...

    def abort_unchanged(self) -> None:
        """Finish without handover only when the original local identity remains unchanged."""
        ...

    def request(self, plan: DaemonHandoverPlan) -> DaemonHandoverRequest:
        """Request handover of the captured active service without reacquiring the lock."""
        ...

    def finish_without_handover(self) -> None:
        """Close a verified mutation and leave the running daemon as it is, for a person who asked for that."""
        ...

    def finish_unproven(self, plan: DaemonHandoverPlan, *, restart: bool) -> DaemonHandoverRequest:
        """Close a mutation whose new files run but could not be compared; its record stays, so nothing trusts it."""
        ...


@dataclass(frozen=True, slots=True)
class DaemonLifecycleWait:
    """How long this head's lifecycle writers wait for a running tick or update to let go; heads bind their own.

    Unbound, nothing waits. The CLI waits minutes; the web head waits well under its request timeout.
    """

    seconds: float = 0.0


@dataclass(frozen=True, slots=True)
class DaemonInstallationLifecycle:
    """Trusted installer boundary; callers capture before mutation and request handover only after verification."""

    capture: Callable[[], DaemonHandoverPlan]
    request: Callable[[DaemonHandoverPlan], DaemonHandoverRequest]
    observation: Callable[[str], DaemonHandoverObservation | None]
    assess: Callable[[str, str, str, tuple[tuple[str, str, str], ...]], DaemonHandoverAssessment]
    admission: Callable[[], AbstractContextManager[None]]
    quiescent: Callable[[Path], AbstractContextManager[Mapping[str, object] | None]]
    recover_quiescent: Callable[[Path], None]
    """Retire an interrupted Standard fence after its writer group ended and the target checkpoint verifies."""
    mutation: Callable[[Callable[[], bool], Callable[[], str]], AbstractContextManager[DaemonMutationScope]]
    busy: Callable[[], bool]
    orphaned: Callable[[], bool] = lambda: False
    """Whether a pending change's owner provably ended beside no rollback copy: the standard install retires it."""
    working: Callable[[], bool] = lambda: False
    """Whether what a killed change had started, such as uv, still replaces the tool's files."""


# The kernel path stays the home of every class and function (pickles, resident processes).
_publish_namespace(globals(), "heinzel.kernel._daemon_attestation")
