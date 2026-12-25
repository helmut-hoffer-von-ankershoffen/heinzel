"""When a job runs: its times as the background service reads them, the next one, and all of it in words (ADR 0194).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._next_run"]

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final

from heinzel.modules.heinzel._job_models import JobWhen
from heinzel.modules.heinzel._next_run import next_run
from heinzel.spec._timezones import is_timezone

_WEEK: Final = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_LOCALTIME: Final = Path("/etc/localtime")
_EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)


def crons(when: JobWhen) -> dict[str, str]:
    """One cron expression for each clock time, by that time."""
    days = ",".join(day.upper() for day in _WEEK if day in when.days) or "*"
    return {time: f"{int(time[3:])} {int(time[:2])} * * {days}" for time in sorted(when.times)}


def interval(when: JobWhen) -> timedelta | None:
    """The time between two runs, for a job that runs every so many minutes."""
    return timedelta(minutes=when.every_minutes) if when.every_minutes is not None else None


def next_time(when: JobWhen, now: datetime) -> datetime | None:
    """When the job is due next, on the same grid as the background service; None when it only runs when asked."""
    if (every := interval(when)) is not None:
        return _EPOCH + every * ((now - _EPOCH) // every + 1)
    found = [slot for cron in crons(when).values() if (slot := next_run(cron, now)) is not None]
    return min(found, default=None)


def when_in_words(when: JobWhen) -> str:
    """The times as a person says them, for the terminal and for the Heinzel."""
    if when.every_minutes is not None:
        return f"every {when.every_minutes} minutes"
    if not when.times:
        return "only when asked"
    days = ", ".join(day.capitalize() for day in _WEEK if day in when.days) or "every day"
    return f"{days} at {', '.join(sorted(when.times))}"


def zone_name() -> str:
    """The name of the zone the times mean, as the background service reads it: `TZ`, else /etc/localtime.

    Without a name, e.g. in a bare container, the offset of now.
    """
    _, _, linked = str(_LOCALTIME.resolve()).partition("zoneinfo/")
    for name in (os.environ.get("TZ", "").removeprefix(":"), linked):
        if name and is_timezone(name):
            return name
    return datetime.now().astimezone().tzname() or "UTC"
