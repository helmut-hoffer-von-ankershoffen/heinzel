"""What the resident scheduler knows, remembers and tells about one job (ADR 0169).

`Task` is the job as declared, `TaskState` what is kept in `scheduler.json` across restarts, with the rule for the
trials of a stopped job, and `TaskStatus` what the heartbeat says. `_scheduler` decides with them.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from heinzel import CatchUp
from heinzel.services.core._remembered import SLIP, remembered

TRIAL_AFTER = timedelta(hours=1)
"""How long after its last run a task that was quarantined only for running too long may get one trial run.

Children run at background priority, so on a busy machine a run of ten seconds can take minutes, and five in a row soon
come together. That passes; a crash or a memory limit says something about the job, so those wait for a change.
"""


@dataclass(frozen=True, slots=True)
class Task:
    """What the scheduler needs to know about one job."""

    id: str
    trigger: Literal["cron", "every", "resident"]
    schedule: str = ""
    every: timedelta | None = None
    max_parallel: int = 1
    overlap: Literal["skip", "queue"] = "skip"
    timeout: timedelta = timedelta(minutes=15)
    catch_up: CatchUp = CatchUp.LATEST
    release: str = ""
    """The plugin and version the job comes from, empty for hz's own: another version may carry the fix."""


@dataclass(slots=True)
class TaskState:
    """What the scheduler remembers about one task, durably in `scheduler.json`."""

    last_slot: datetime | None = None
    failures: int = 0
    backoff_until: datetime | None = None
    quarantined: str | None = None
    """The version of hz, and of the job's plugin, that quarantined it; another version of either lifts it."""
    quarantined_at: datetime | None = None
    timeouts: int = 0
    """How many of the `failures` in a row were runs that used up their time."""
    trials: bool = False
    """Whether the quarantined task may be tried again: every failure that stopped it was a timeout, and so was every
    failed trial since."""
    last_start: datetime | None = None
    last_end: datetime | None = None
    last_exit: int | None = None
    last_error: str | None = None
    skipped: int = 0
    restart_at: datetime | None = None
    passed: datetime | None = None
    """The newest slot that went by without a run, because the job had said that nothing is due yet."""

    def trial_from(self, now: datetime) -> datetime | None:
        """The earliest time of the next trial, at least `now`; None when the quarantine allows none."""
        if self.quarantined is None or not self.trials:
            return None
        if self.last_end is None or self.last_end > now:  # a clock that was ahead must not hold it for days
            return now
        return max(now, self.last_end + TRIAL_AFTER)

    def set_right(self, now: datetime, longest: timedelta) -> None:
        """Drop the waits a clock that was ahead set: the calendar reminders would not start before that time comes.

        Every wait begins as a run ends, and none is longer than `longest`.
        """
        if self.last_end is not None and remembered(self.last_end, now, -SLIP) is None:
            self.restart_at = self.backoff_until = None
        self.restart_at = remembered(self.restart_at, now, longest)
        self.backoff_until = remembered(self.backoff_until, now, longest)

    def lift(self) -> None:
        """End the quarantine and the backoff."""
        self.quarantined, self.quarantined_at, self.failures, self.backoff_until = None, None, 0, None
        self.timeouts, self.trials = 0, False

    def dump(self, waiting: Sequence[datetime] = ()) -> dict[str, str | int | bool | None]:
        """As JSON. Only the cursor survives a restart, so leave unstarted slots for the job's catch-up policy."""
        cursor = self.last_slot
        if waiting and cursor is not None and waiting[0] <= cursor:
            cursor = waiting[0].astimezone(UTC) - timedelta.resolution
        return {
            "last_slot": iso(cursor),
            "failures": self.failures,
            "backoff_until": iso(self.backoff_until),
            "quarantined": self.quarantined,
            "quarantined_at": iso(self.quarantined_at),
            "timeouts": self.timeouts,
            "trials": self.trials,
            "last_start": iso(self.last_start),
            "last_end": iso(self.last_end),
            "last_exit": self.last_exit,
            "last_error": self.last_error,
            "skipped": self.skipped,
            "restart_at": iso(self.restart_at),
            "passed": iso(self.passed),
        }

    @classmethod
    def load(cls, data: Mapping[str, object]) -> "TaskState":
        """From JSON; what is missing or malformed falls back to its default."""
        failures, skipped, last_exit = data.get("failures"), data.get("skipped"), data.get("last_exit")
        timeouts = data.get("timeouts")
        if timeouts is None:  # an older hz did not tell timeouts from crashes: its count says nothing about trials
            failures = 0
        quarantined, error = data.get("quarantined"), data.get("last_error")
        since = _parse(data.get("quarantined_at")) or _parse(data.get("last_end"))  # older files lack the time
        return cls(
            last_slot=_parse(data.get("last_slot")),
            failures=failures if type(failures) is int and failures >= 0 else 0,
            backoff_until=_parse(data.get("backoff_until")),
            quarantined=quarantined if isinstance(quarantined, str) else None,
            quarantined_at=since if isinstance(quarantined, str) else None,
            timeouts=timeouts if type(timeouts) is int and timeouts >= 0 else 0,
            trials=data.get("trials") is True,
            last_start=_parse(data.get("last_start")),
            last_end=_parse(data.get("last_end")),
            last_exit=last_exit if type(last_exit) is int else None,
            last_error=error if isinstance(error, str) else None,
            skipped=skipped if type(skipped) is int and skipped >= 0 else 0,
            restart_at=_parse(data.get("restart_at")),
            passed=_parse(data.get("passed")),
        )


@dataclass(frozen=True, slots=True)
class TaskStatus:
    """One task in the heartbeat and in `hz system daemon status`."""

    id: str
    trigger: str
    next: datetime | None
    running: int
    last: datetime | None
    failing: bool
    rss_mb: float | None
    quarantined: bool
    overdue: bool
    error: str | None
    since: datetime | None = None
    """When its oldest running run started."""
    quarantined_since: datetime | None = None
    trial: bool = False
    """Whether its trial run goes now; `next` is when the next one may start."""
    passed: datetime | None = None
    """The newest slot that went by without a run, because nothing was due."""

    def dump(self) -> dict[str, object]:
        """As JSON."""
        return {
            "id": self.id,
            "trigger": self.trigger,
            "next": iso(self.next),
            "running": self.running,
            "last": iso(self.last),
            "failing": self.failing,
            "rss_mb": self.rss_mb,
            "quarantined": self.quarantined,
            "overdue": self.overdue,
            "error": self.error,
            "since": iso(self.since),
            "quarantined_since": iso(self.quarantined_since),
            "trial": self.trial,
            "passed": iso(self.passed),
        }


def iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment is not None else None


def _parse(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None
