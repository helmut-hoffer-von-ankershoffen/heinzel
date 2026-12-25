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
    """One cron expression for each clock time, by that time; `every` for an interval that fits into hour or day.

    So every 60 minutes is on the full hour of the workspace's clock, also where that is not the full hour elsewhere.
    """
    if (every := when.every_minutes) is not None:
        fits = {60: "0 * * * *", 1440: "0 0 * * *"}
        if 60 % every == 0:
            fits.setdefault(every, f"*/{every} * * * *")
        elif every % 60 == 0 and 1440 % every == 0:
            fits.setdefault(every, f"0 */{every // 60} * * *")
        return {"every": fits[every]} if every in fits else {}
    days = ",".join(day.upper() for day in _WEEK if day in when.days) or "*"
    return {time: f"{int(time[3:])} {int(time[:2])} * * {days}" for time in sorted(when.times)}


def interval(when: JobWhen) -> timedelta | None:
    """The time between two runs, for an interval that no clock divides evenly, like every 45 minutes."""
    return timedelta(minutes=when.every_minutes) if when.every_minutes is not None and not crons(when) else None


def next_time(when: JobWhen, now: datetime) -> datetime | None:
    """When the job is due next, on the same grid as the background service; None when it only runs when asked."""
    if (every := interval(when)) is not None:
        return _EPOCH + every * ((now - _EPOCH) // every + 1)
    found = [slot for cron in crons(when).values() if (slot := next_run(cron, now)) is not None]
    return min(found, default=None)


def when_in_words(when: JobWhen) -> str:
    """The times as a person says them, for the terminal and for the Heinzel."""
    if when.every_minutes is not None:
        if when.every_minutes == 24 * 60:
            return "every day at 00:00"
        hours, rest = divmod(when.every_minutes, 60)
        if rest:
            return f"every {when.every_minutes} minutes"
        return "every hour, on the hour" if hours == 1 else f"every {hours} hours, on the hour"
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
