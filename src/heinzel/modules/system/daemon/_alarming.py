"""Which failing jobs the doctor and the tray report: one failure right after a good run is a hiccup (t3d2)."""

__lazy_modules__ = [
    "heinzel.modules.system.daemon",
    "heinzel.modules.system.daemon._ledger",
    "heinzel.modules.system.daemon._models",
]

from collections.abc import Collection
from datetime import datetime, timedelta, tzinfo
from typing import TYPE_CHECKING

from heinzel import Check, HeinzelError, Status
from heinzel.modules.system.daemon import _schedule as schedule
from heinzel.modules.system.daemon._ledger import Ledger
from heinzel.modules.system.daemon._models import Disposition, JobInfo

if TYPE_CHECKING:
    from heinzel.modules.system.daemon._models import Quarantine

_OVERDUE_PERIODS = 2
"""One failed run older than this many of its job's periods counts, though the run before it worked."""


def alarming_jobs(jobs: list[JobInfo], ledger: Ledger, now: datetime, zone: tzinfo) -> list[str]:
    """Jobs the doctor and the tray report: one failed run right after a good one is a hiccup, not yet a problem.

    `status().failing` still names every job whose last run failed. The doctor, the notice it raises and the tray
    wait for the second failed run in a row, so one unreachable feed doesn't degrade the whole installation, or
    for that one failure to grow older than two of the job's own periods, so a daily job isn't calm for two days.
    A quarantined job always counts: it doesn't run any more, and a killed run leaves no receipt that says so.
    """
    failing: list[str] = []
    for job in jobs:
        # The jobs of an hz up to 0.9.98 that has replaced its files don't say it until that hz restarts.
        if getattr(job, "quarantine", None) is not None:
            failing.append(job.job)
            continue
        if job.problem is None and job.last_disposition is not Disposition.FAILED:
            continue
        if job.problem is None and _failed_once_after_success(ledger, job.job) and not _overdue(job, now, zone):
            continue
        failing.append(job.job)
    return failing


def job_checks(  # noqa: PLR0913 - the jobs, the clock and what is known of the service
    jobs: list[JobInfo],
    ledger: Ledger,
    now: datetime,
    zone: tzinfo,
    alone: Collection[str] = (),
    *,
    working: bool = True,
) -> list[Check]:
    """The doctor's findings about jobs: each quarantined one with why and what lifts it, then the failing ones.

    `alone` are the jobs that start with only their own plugin loaded: if one fails, the way out of that is named too.
    `working`: the service is loaded and not paused. Else it tries no job again.
    """
    checks = [
        Check(
            name=f"job {job.job}",
            status=Status.DEGRADED,
            detail=job.quarantine.text,
            fix=job.quarantine.lifted_by + _load_all([job.job], alone),
            cause=f"The job {job.job} was stopped, because it kept failing",
            by_itself=_trial(job.quarantine) if working else None,
        )
        for job in jobs
        if job.quarantine is not None
    ]
    if failing := alarming_jobs([job for job in jobs if job.quarantine is None], ledger, now, zone):
        checks.append(
            Check(
                name="jobs",
                status=Status.DEGRADED,
                detail=f"failing: {', '.join(failing)}",
                fix="See `hz system daemon jobs` and `hz system daemon logs`" + _load_all(failing, alone),
                cause=f"The job {failing[0]} keeps failing"
                if len(failing) == 1
                else f"{len(failing)} jobs keep failing",
            )
        )
    return checks


def _trial(quarantine: "Quarantine") -> str | None:
    """What the background service does about a quarantined job; None if it never tries it again, or did in vain."""
    # Not yet known to an hz up to 0.9.98 that has replaced its files.
    if getattr(quarantine, "failed_again", False):
        return None
    if quarantine.trying:
        return "Heinzel is trying it again now"
    at = quarantine.next_trial
    return None if at is None else f"Heinzel tries it again by itself, next at {at:%Y-%m-%d %H:%M}"


def _load_all(failing: list[str], alone: Collection[str]) -> str:
    """How to load every plugin again for the failing jobs that start without, or nothing if there are none."""
    if not (jobs := [job for job in failing if job in alone]):
        return ""
    return (
        f". {', '.join(jobs)} started with only its own plugin loaded; to load every plugin again, run "
        "`hz system config set system.daemon.load_all_plugins true`, then `hz system daemon restart`"
    )


def _failed_once_after_success(ledger: Ledger, job: str) -> bool:
    """Whether the job's newest run failed and the run before it worked; skipped slots don't count as runs."""
    try:
        ran = [receipt for receipt in ledger.chain(job) if receipt.disposition is not Disposition.SKIPPED]
    except HeinzelError:
        return False
    return len(ran) > 1 and ran[-1].disposition is Disposition.FAILED and ran[-2].disposition is Disposition.RENDERED


def _overdue(job: JobInfo, now: datetime, zone: tzinfo) -> bool:
    """Whether the job's last run is older than two of its own periods; a resident job has none."""
    if job.last_as_of is None or job.trigger == "resident":
        return False
    if job.every_seconds:
        period = timedelta(seconds=job.every_seconds)
    else:
        try:
            first = schedule.next_due(job.schedule, None, job.last_as_of, zone)
            period = schedule.next_due(job.schedule, None, first, zone) - first
        except (HeinzelError, ValueError):
            return False
    return now - job.last_as_of > _OVERDUE_PERIODS * period
