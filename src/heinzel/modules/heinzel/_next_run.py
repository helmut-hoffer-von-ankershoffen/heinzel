"""When the daemon runs a Heinzelmännchen next, and which ones it no longer runs."""

from collections.abc import Mapping
from datetime import datetime

from heinzel import Kernel
from heinzel.kernel import DaemonAttestation


def next_run(schedule: str, now: datetime) -> datetime | None:
    """The next slot of a cron expression after `now`, local time, as the daemon reads it; none if it never fires."""
    from croniter import CroniterBadDateError, croniter  # noqa: PLC0415 - parse only when a schedule is used

    try:
        iterator = croniter(schedule, now.astimezone().replace(tzinfo=None))
        # Match the daemon: a repeated wall time runs once (fold0); a missing time shifts by the gap.
        slot = iterator.get_next(datetime).replace(fold=0).astimezone()
        while slot <= now:
            slot = iterator.get_next(datetime).replace(fold=0).astimezone()
    except (CroniterBadDateError, ValueError):
        return None
    return slot


def quarantined_jobs(kernel: Kernel) -> Mapping[str, str]:
    """The jobs the daemon stopped after repeated failures, each with since when and why; none without a daemon."""
    if not kernel.provides(DaemonAttestation):
        return dict[str, str]()
    return kernel.resolve(DaemonAttestation).quarantined()
