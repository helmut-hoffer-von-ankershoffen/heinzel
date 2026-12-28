"""Days of a month a Heinzel wakes itself on: the 1st, the last day, the last Friday, the first workday (ADR 0206).

hz counts them itself, so no run is paid for that only looks at the calendar.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from calendar import monthrange
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Annotated, Final

from pydantic import BeforeValidator, Field

_DAYS: Final = {
    "mon": "Monday",
    "tue": "Tuesday",
    "wed": "Wednesday",
    "thu": "Thursday",
    "fri": "Friday",
    "sat": "Saturday",
    "sun": "Sunday",
    "workday": "workday",
}
_WEEK: Final = tuple(_DAYS)[:7]
_WORKDAYS: Final = 5
_WHICH: Final = ("first", "second", "third", "fourth", "last")
_SHORTEST: Final = 28
_NUMBER: Final = re.compile(r"(\d{1,2})(?:st|nd|rd|th|\.)?")


def _said(value: object) -> object:
    """What a model or a person writes for it: “1st”, “last day”, “Last Friday”, 31."""
    words = str(value).lower().replace("_", " ").replace("-", " ").removeprefix("the ").split()
    if words in (["last"], ["last", "day"]):
        return "last"
    if len(words) == 1 and (number := _NUMBER.fullmatch(words[0])) is not None:
        return str(int(number[1]))
    if len(words) == 2:  # noqa: PLR2004 - which one, and of what
        which, what = words
        if (number := _NUMBER.fullmatch(which)) is not None and 0 < int(number[1]) < len(_WHICH):
            which = _WHICH[int(number[1]) - 1]
        return f"{which} {what if what in _DAYS else 'workday' if what == 'weekday' else what[:3]}"
    return value


MonthDay = Annotated[
    str,
    BeforeValidator(_said),
    Field(pattern=rf"^([1-9]|[12]\d|3[01]|last|({'|'.join(_WHICH)}) ({'|'.join(_DAYS)}))$"),
]
"""“1”, “31”, “last”, “first mon”, “last fri”, “last workday”."""


def is_one_of(said: Sequence[str], day: date) -> bool:
    """Whether the day is one of these days of its month."""
    return any(_is(each, day) for each in said)


def _is(said: str, day: date) -> bool:
    length = monthrange(day.year, day.month)[1]
    if said == "last":
        return day.day == length
    if said.isdecimal():
        return day.day == min(int(said), length)  # a month without a 31st has its last day for it
    which, _, what = said.partition(" ")
    if not _fits(day, what):
        return False
    if which == "last":
        return not any(_fits(day + timedelta(days=n), what) for n in range(1, length - day.day + 1))
    return sum(_fits(day - timedelta(days=n), what) for n in range(day.day)) == _WHICH.index(which) + 1


def _fits(day: date, what: str) -> bool:
    return day.weekday() < _WORKDAYS if what == "workday" else _WEEK[day.weekday()] == what


def month_words(said: Sequence[str]) -> str:
    """“the 1st and the 15th of each month”, “the last Friday of each month”."""
    words = [_words(each) for each in said]
    joined = " and ".join(filter(None, [", ".join(words[:-1]), *words[-1:]]))
    short = any(each.isdecimal() and int(each) > _SHORTEST for each in said)
    return f"{joined} of each month" + (" (or its last day)" if short else "")


def _words(said: str) -> str:
    if said == "last":
        return "the last day"
    if said.isdecimal():
        teen = said in {"11", "12", "13"}
        return f"the {said}{'th' if teen else {'1': 'st', '2': 'nd', '3': 'rd'}.get(said[-1], 'th')}"
    which, _, what = said.partition(" ")
    return f"the {which} {_DAYS[what]}"


__all__ = ["MonthDay", "is_one_of", "month_words"]
