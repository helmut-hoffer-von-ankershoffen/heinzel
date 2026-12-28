"""The times of a cron line as the times of a job, and whether both are the same (ADR 0250).

A job knows clock times, weekdays, and every so many minutes from one time to another. What fits is not believed: the
coming times of both are compared for four weeks.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._next_run",
]

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any, Final, cast

from croniter import CroniterError, croniter
from pydantic import ValidationError

from heinzel.modules.heinzel._job_models import MINUTES_APART, ClockTime, JobWhen, OneDay, Weekday
from heinzel.modules.heinzel._job_times import next_time, when_in_words
from heinzel.modules.heinzel._next_run import next_run

_FIELDS: Final = 5
_DAY: Final = 24 * 60
_AHEAD: Final = timedelta(days=28)
_MOST: Final = 3000
_MOST_CLOCKS: Final = 24
_WEEK: Final[tuple[Weekday, ...]] = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")
_BY_HAND: Final = "It has no times: it runs only when somebody starts it."


@dataclass(frozen=True, slots=True)
class Times:
    """The times of a task as a job would have them."""

    words: str
    """The old ones in words, as far as a job can say them; else the cron line itself."""
    when: JobWhen | None = None
    """None: a job can't have them."""
    same: bool = False
    why: str = ""
    """What is different, or why there is no job; empty when all is the same."""


def _clock(minute: int) -> ClockTime:
    return f"{minute // 60:02}:{minute % 60:02}"


def _all(field: Sequence[object], most: int) -> list[int]:
    """The numbers of a field; `*` is every one of them."""
    return list(range(most)) if "*" in field else sorted(int(cast("int", each)) for each in field)


def times_of(cron: str, once: datetime | None, now: datetime) -> Times:
    """What a job would have for a cron line in local time, or for one moment."""
    if once is not None and not cron:
        return _once(once.astimezone(), now)
    if not cron:
        return Times("only when asked", JobWhen(), same=True, why=_BY_HAND)
    if (fields := _fields(cron)) is None:
        return Times(cron, why=f"hz can't read its times: {cron}")
    return _by_cron(cron, fields, now)


def _fields(cron: str) -> list[list[Any]] | None:
    """The five fields as numbers; None when it is no such line."""
    if len(cron.split()) != _FIELDS:
        return None
    try:
        return cast("list[list[Any]]", croniter.expand(cron)[0])
    except (CroniterError, ValueError, KeyError, TypeError):
        return None


def _by_cron(cron: str, fields: list[list[Any]], now: datetime) -> Times:
    minutes, hours, days, months, week = fields
    if "*" not in days or "*" not in months:
        return Times(cron, why="It runs on certain days of the month. A Heinzel's job knows days of the week only.")
    clocks = [hour * 60 + minute for hour in _all(hours, 24) for minute in _all(minutes, 60)]
    on: list[Weekday] = [] if "*" in week else [_WEEK[int(cast("int", each)) % 7] for each in week]
    chosen: list[Weekday] = [] if len(set(on)) == len(_WEEK) else list(dict.fromkeys(on))
    if (when := _job_times(clocks, chosen)) is None:
        return Times(cron, why=f"A Heinzel's job can't have exactly these times: {cron}")
    if _same(cron, when, now):
        return Times(when_in_words(when), when, same=True)
    return Times(cron, when, why=f"It would come {when_in_words(when)}: a Heinzel runs every 5 minutes at most.")


def _once(at: datetime, now: datetime) -> Times:
    words = f"once, {at:%A, %Y-%m-%d, %H:%M}"
    if at <= now:
        return Times(words, why="Its one time is over.")
    return Times(words, JobWhen(but=[OneDay(day=at.date(), at=[f"{at:%H:%M}"])]), same=at.second == 0)


def _job_times(clocks: list[int], days: list[Weekday]) -> JobWhen | None:
    """As clock times if these are few, else as every so many minutes."""
    steps = {after - one for one, after in pairwise(clocks)}
    try:
        if len(clocks) <= _MOST_CLOCKS and (not steps or min(steps) >= MINUTES_APART):
            return _in_a_row(clocks, steps, days) or JobWhen(times=[_clock(each) for each in clocks], days=days)
        return _in_a_row(clocks, steps, days)
    except ValidationError:
        return None


def _in_a_row(clocks: list[int], steps: set[int], days: list[Weekday]) -> JobWhen | None:
    """Every so many minutes, when the same time lies between all of them; closer ones than 5 minutes become 5."""
    if len(steps) != 1 or len(clocks) <= 2:  # noqa: PLR2004 - two times are said as two
        return None
    step = max(steps.pop(), MINUTES_APART)
    if step % MINUTES_APART:
        return None
    whole_day = clocks[0] == 0 and clocks[-1] + step >= _DAY
    if whole_day and not days and (60 % step == 0 or (step % 60 == 0 and _DAY % step == 0)):
        return JobWhen(every_minutes=step)
    last = clocks[0] + (clocks[-1] - clocks[0]) // step * step
    return JobWhen(every_minutes=step, first=_clock(clocks[0]), last=_clock(last), days=days)


def _same(cron: str, when: JobWhen, now: datetime) -> bool:
    """Whether both come at the same moments in the next four weeks; the first that differs ends the look."""
    at, until = now, now + _AHEAD
    for _ in range(_MOST):
        old, new = next_run(cron, at), next_time(when, at)
        if old is None or old > until:
            return at > now and (new is None or new > until)
        if old != new:
            return False
        at = old
    return True


__all__ = ["Times", "times_of"]
