"""Whether the background service runs its jobs: loaded, and even alive, is not running (doctor and status).

After an update of 23 December the service was "up, loaded, every 1 minutes" while no job ran for four minutes: its
new process was still loading.
"""

__lazy_modules__ = [
    "heinzel.modules.system.daemon",
]

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo

from heinzel import Check, Status
from heinzel.modules.system.daemon import _schedule as schedule
from heinzel.modules.system.daemon._models import DaemonStatus, JobInfo

DUE = timedelta(minutes=2)
"""A job this long past its slot without a run counts: one start takes seconds, and minutes only under a heavy load."""
RESTART = "hz system daemon restart"
WAITS = "no job starts and no reminder comes until you resume it"
"""What a pause means, for the doctor and the status bar."""


@dataclass(frozen=True, slots=True)
class Idle:
    """Jobs are due and none runs: since when, why, and what to do."""

    minutes: int
    why: str
    fix: str

    @property
    def line(self) -> str:
        """For people."""
        return f"no job has run for {self.minutes} minutes: {self.why}"


def _missed(job: JobInfo, now: datetime, zone: tzinfo) -> bool:
    """Whether the first slot after the job's last run is long past; one that never ran, or can't, says nothing."""
    last = _seen(job)
    if last is None or job.next_run is None or job.problem or job.quarantine:
        return False
    every = None if job.every_seconds is None else timedelta(seconds=job.every_seconds)
    return now - schedule.next_due(job.schedule, every, last, zone) >= DUE


def _seen(job: JobInfo) -> datetime | None:
    """The newest slot the service handled: with a run, or without one because nothing was due."""
    if job.last_as_of is None:
        return None
    return max(at for at in (job.last_as_of, job.passed, _tried(job)) if at is not None)


def _tried(job: JobInfo) -> datetime | None:
    """When the service last started the job; a run that broke off as it began left no receipt (bead vkfl6)."""
    # The jobs of an hz up to 0.9.99rc70 that has replaced its files don't say it until that hz restarts.
    return getattr(job, "tried", None)


def idle(  # noqa: PLR0913 - the jobs, the clock and what is known of the service
    jobs: Sequence[JobInfo], now: datetime, zone: tzinfo, *, pending: bool, alive: bool, beat: datetime | None = None
) -> Idle | None:
    """Why no job runs though some should; None while jobs run, or none is due.

    `pending`: an installation change is open, which holds every job. `alive`: the supervisor writes its heartbeat,
    the last one at `beat`. Without it the jobs that always run, such as the meeting reminders, don't run either.
    """
    ran = max((at for job in jobs for at in (job.last_as_of, _tried(job)) if at is not None), default=None)
    missed = min((seen for job in jobs if _missed(job, now, zone) and (seen := _seen(job)) is not None), default=None)
    silent = not alive and beat is not None and now - beat >= DUE and bool(jobs)
    since = max((at for at in (ran, missed, beat if silent else None) if at is not None), default=None)
    if since is None or now - since < DUE or not (silent or missed is not None):
        return None
    minutes = int((now - since).total_seconds() // 60)
    if pending:
        return Idle(minutes, "a change of the installation isn't finished and holds them", "hz system doctor fix")
    if not alive:
        why = (
            "its process is still loading or doesn't answer, which can take minutes after an update on a busy computer"
        )
        return Idle(minutes, why, f"Wait a few minutes; if it stays so: {RESTART}")
    return Idle(minutes, "the service is there but starts none", RESTART)


def liveness_checks(status: DaemonStatus, since: datetime | None, now: datetime, stale: timedelta) -> list[Check]:
    """The doctor's checks of a loaded service: whether its jobs run, and its last tick."""
    checks: list[Check] = []
    if status.idle is not None and not status.paused:
        checks.append(Check(name="jobs", status=Status.DEGRADED, detail=status.idle, fix=status.idle_fix or RESTART))
    if status.paused or since is None or now - since <= stale:
        return [*checks, Check(name="last tick", status=Status.UP, detail=str(status.last_tick or "none yet"))]
    return [
        *checks,
        Check(
            name="last tick",
            status=Status.DEGRADED,
            detail=f"no tick since {status.last_tick or 'installation'}",
            fix="See `hz system daemon logs`; on macOS check Login Items in System Settings",
        ),
    ]
