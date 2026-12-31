"""Whether the background service runs its jobs: loaded, and even alive, is not running (doctor and status).

After an update of 23 December the service was "up, loaded, every 1 minutes" while no job ran for four minutes: its
new process was still loading.
"""

__lazy_modules__ = [
    "heinzel.modules.system.daemon",
    "heinzel.modules.system.daemon._handover_request",
]

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo
from typing import TYPE_CHECKING, Literal

from heinzel import Check, Status
from heinzel.modules.system.daemon import _schedule as schedule
from heinzel.modules.system.daemon._handover_request import STALE_TICKS
from heinzel.modules.system.daemon._models import DaemonStatus, JobInfo

if TYPE_CHECKING:
    from heinzel.modules.system.daemon._resident import ResidentView

DUE = timedelta(minutes=2)
"""A job this long past its slot without a run counts: one start takes seconds, and minutes only under a heavy load."""
RESTART = "hz system daemon restart"
DEFAULT_MINUTES = 5
"""What counts for an installation that recorded no interval."""
IN_APP = "under Settings, Background service"
"""Where the app shows the service with its buttons (`web/src/layout/DaemonSettings.tsx`)."""
type Repair = Literal["tries", "failed", "blocked"]
"""What the background repair does about a stopped service (`_heal_note.background_repair`)."""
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


def _missed(job: JobInfo, now: datetime, zone: tzinfo, since: datetime | None) -> bool:
    """Whether the first slot after the job's last run is long past; one that never ran, or can't, says nothing."""
    last = _seen(job)
    if last is None or job.next_run is None or job.problem or job.quarantine:
        return False
    if since is not None and last < since:
        last = since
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


def _current_slots(resident: "ResidentView | None", ran: datetime | None, now: datetime) -> dict[str, datetime]:
    """A miss before this supervisor started says nothing about whether it can run jobs now.

    Use that boundary only once work actually started, and only for jobs the supervisor knows have no run waiting.
    """
    if not resident or not resident.supervisor or not ran:
        return {}
    started = resident.supervisor.since
    if not started.tzinfo or not started <= ran <= now:
        return {}
    return {
        task.id: started
        for task in resident.tasks
        if not task.overdue and task.next and task.next.tzinfo and task.next > now
    }


def idle(  # noqa: PLR0913 - the jobs, the clock and what is known of the service
    jobs: Sequence[JobInfo],
    now: datetime,
    zone: tzinfo,
    *,
    pending: bool,
    alive: bool,
    beat: datetime | None = None,
    resident: "ResidentView | None" = None,
) -> Idle | None:
    """Why no job runs though some should; None while jobs run, or none is due.

    `pending`: an installation change is open, which holds every job. `alive`: the supervisor writes its heartbeat,
    the last one at `beat`. Without it the jobs that always run, such as the meeting reminders, don't run either.
    """
    ran = max((at for job in jobs for at in (job.last_as_of, _tried(job)) if at is not None), default=None)
    current = _current_slots(resident, ran, now) if alive and not pending else {}
    missed = min(
        (seen for job in jobs if _missed(job, now, zone, current.get(job.job)) and (seen := _seen(job)) is not None),
        default=None,
    )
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


def service_checks(status: DaemonStatus, load: str, repair: Repair | None) -> list[Check]:
    """The doctor's first check: the service is there, Heinzel's own and loaded.

    `load` is the fix of one that is not loaded, `repair` what the background repair does about it.
    """
    if not status.installed:
        detail = "not installed; `hz system daemon install` runs jobs"
        return [Check(name="daemon", status=Status.UP, detail=detail)]
    if not status.owned:
        return [
            Check(
                name="daemon",
                status=Status.DEGRADED,
                detail="the service files or manager identity are not verified for this selected profile",
                fix="Run `hz system doctor fix`; `--dry-run` shows its plan first",
                cause="Heinzel doesn't recognise its background service here",
            )
        ]
    if not status.loaded and repair == "failed":
        return [
            Check(
                name="daemon",
                status=Status.DEGRADED,
                detail="installed but not loaded, so no ticks run; the background repair could not load it",
                fix=load,
                cause="The background service doesn't start, so no job or reminder runs",
                remedy=f"Restart it {IN_APP}",
            )
        ]
    if not status.loaded:
        return [
            Check(
                name="daemon",
                status=Status.DEGRADED,
                detail="installed but not loaded, so no ticks run",
                fix=load,
                cause="The background service isn't running, so no job or reminder runs",
                remedy="Allow Heinzel in the background in System Settings" if repair == "blocked" else None,
                by_itself="Heinzel tries to start it again by itself" if repair == "tries" else None,
            )
        ]
    return [Check(name="daemon", status=Status.UP, detail=f"loaded, every {status.interval_minutes} minutes")]


def service_health(status: DaemonStatus, load: str, repair: Repair | None, now: datetime) -> list[Check]:
    """The doctor's checks of the service itself: there, loaded, at work and not paused."""
    checks = service_checks(status, load, repair)
    if status.installed and status.owned and status.loaded:
        since = status.last_tick or status.installed_at
        checks += liveness_checks(status, since, now, stale_after(status.interval_minutes))
    return [*checks, paused_check()] if status.paused else checks


def stale_after(interval_minutes: int | None) -> timedelta:
    """How long a service that looks at its jobs so often may stay silent."""
    return STALE_TICKS * timedelta(minutes=interval_minutes or DEFAULT_MINUTES)


def paused_check() -> Check:
    """The doctor's finding while the person has paused the service."""
    return Check(
        name="paused",
        status=Status.DEGRADED,
        detail=f"paused: {WAITS}",
        fix="hz system daemon resume",
        cause="The background service is paused, so no job or reminder runs",
        remedy=f"Resume it {IN_APP}",
    )


def silent(since: datetime | None, now: datetime, stale: timedelta) -> bool:
    """Whether the service has shown no sign of life since `since`, its last tick or its installation, for too long."""
    return since is not None and now - since > stale


def compile_check(error: str) -> Check:
    """The doctor's finding while the contracts can't be made into jobs."""
    return Check(
        name="compiled jobs",
        status=Status.DEGRADED,
        detail=f"compiling jobs failed, so only declared jobs run: {error}",
        fix="See `hz system daemon logs`; `hz heinzel check` lists problems in contracts",
        cause="Some scheduled Heinzels don't run",
    )


def liveness_checks(status: DaemonStatus, since: datetime | None, now: datetime, stale: timedelta) -> list[Check]:
    """The doctor's checks of a loaded service: whether its jobs run, and its last tick."""
    checks: list[Check] = []
    if status.idle is not None and not status.paused:
        checks.append(
            Check(
                name="jobs",
                status=Status.DEGRADED,
                detail=status.idle,
                fix=status.idle_fix or RESTART,
                cause="The background service runs, but starts no jobs",
            )
        )
    if status.paused or not silent(since, now, stale):
        return [*checks, Check(name="last tick", status=Status.UP, detail=str(status.last_tick or "none yet"))]
    return [
        *checks,
        Check(
            name="last tick",
            status=Status.DEGRADED,
            detail=f"no tick since {status.last_tick or 'installation'}",
            fix="See `hz system daemon logs`; on macOS check Login Items in System Settings",
            cause="The background service has done nothing for a while",
            remedy=f"Restart it {IN_APP}",
        ),
    ]
