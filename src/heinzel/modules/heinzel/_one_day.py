"""One day on which a job, or an entry of a Heinzel's own schedule, comes at other times or not at all (ADR 0206).

“Tomorrow at 8 pm instead of 6” changes one day and nothing else. Without it a Heinzel paused itself until the day
after, and the tablets of today were never spoken of.

A file of its own, which no published hz has loaded (ADR 0180): an hz in memory may hold times that know no such day.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._own_months",
]

import re
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Annotated, Any, Final, cast

from pydantic import BeforeValidator, ConfigDict, Field, JsonValue, field_validator

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_models import ClockTime
from heinzel.modules.heinzel._own_months import is_one_of
from heinzel.services.core._restart_first import RESTART_FIRST
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.modules.heinzel._job_models import JobWhen, OneDay

_NAMES: Final = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_KEPT: Final = timedelta(days=2)
"""How long a day that has passed stays with the times: the Mac may have slept at its hour."""
ONE_DAY: Final[JsonValue] = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "day": {"type": "string", "description": "today, tomorrow, a weekday like tue, or 2026-12-29."},
            "at": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Every time it comes on that day, also those that stay; empty: not at all.",
            },
        },
        "required": ["day", "at"],
        "additionalProperties": False,
    },
    "description": "One day is different and all the rest stays, today's times too. “Just tomorrow at 8 pm "
    "instead”: day tomorrow, at 20:00. “Not tomorrow”: day tomorrow, at empty. “Today an hour later”: day today and "
    "the new time. A reason that holds for one day changes one day alone. "
    "Think which day helps: for “I get up at six tomorrow” the good night comes earlier today, so day today, and the "
    "call to get up tomorrow. If every day could be meant, take the one and say so. "
    "Leave the other times out of the call, and never pause for this.",
}


_A_DAY: Final = (
    r"(?:today|tonight|tomorrow|(?:on\s+)?(?:mon|tues|wednes|thurs|fri|satur|sun)day|heute|morgen|"
    r"montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag)"
)
_ONE_DAY_SAID: Final = re.compile(
    rf"\b(?:just|only|nur)\s+(?:(?:for|am|für)\s+)?{_A_DAY}\b|\b{_A_DAY}\s+only\b|\b(?:instead\s+of|statt)\s+(?:um\s+)?\d",
    re.IGNORECASE,
)
_A_REST_SAID: Final = re.compile(r"\b(?:pause\w*|break|quiet|silent|holiday|ruhe|still|urlaub)\b", re.IGNORECASE)


def refuse_a_pause_for_one_day(words: str) -> None:
    """A pause begins now and takes today's times with it: not for “just tomorrow at 8 instead”.

    Raises:
        HeinzelError: If the person spoke of one day and of no rest; the text is for the model.
    """
    if _ONE_DAY_SAID.search(words) and not _A_REST_SAID.search(words):
        msg = (
            "Nothing has changed yet. Your person spoke of one day, and a pause would leave out today's times too. "
            "Change that day with one_day, with every time it comes then (empty: not at all), without pause; every "
            "other day stays"
        )
        raise HeinzelError(msg)


def _padded(said: object) -> object:
    """“8:00” as the clock writes it; whatever is no time is refused where it is read, in words."""
    return f"0{said}" if isinstance(said, str) and len(said) == len("8:00") and said[1] == ":" else said


class SaidDay(BaseModel):
    """What a model says of one day."""

    model_config = ConfigDict(extra="forbid")

    day: date
    at: list[Annotated[ClockTime, BeforeValidator(_padded)]] = Field(default_factory=list[str])

    @field_validator("day", mode="before")
    @classmethod
    def in_words(cls, said: object) -> object:
        """A day by its name is the next one of it."""
        today = datetime.now().astimezone().date()
        name = str(said).strip().casefold()
        if name in {"today", "tomorrow"}:
            return today + timedelta(days=name == "tomorrow")
        if name.isalpha() and name[:3] in _NAMES:
            return today + timedelta(days=(_NAMES.index(name[:3]) - today.weekday() - 1) % 7 + 1)
        return said


def apart(when: "JobWhen") -> dict[date, list[str]]:
    """The days with times of their own."""
    days = cast("list[OneDay]", getattr(when, "but", None) or [])
    return {each.day: sorted(each.at) for each in days}


def same_but_days(one: "JobWhen", other: "JobWhen") -> bool:
    """Whether two states of the times differ on single days at most: what comes today stays due then."""
    return one.model_dump(exclude={"but"}) == other.model_dump(exclude={"but"})


def moment_on(day: date, clock: str) -> datetime:
    """A clock time of a day, where the person is."""
    return datetime.combine(day, time.fromisoformat(clock)).astimezone()


def own_moments(when: "JobWhen") -> list[datetime]:
    """Every time of those days."""
    return sorted(moment_on(day, clock) for day, clocks in apart(when).items() for clock in clocks)


def in_its_month(when: "JobWhen", day: date) -> bool:
    """Whether this is one of the days of the month it comes on; every day is where none are named."""
    named = getattr(when, "of_month", None)
    return not named or is_one_of(named, day)


def comes_at(when: "JobWhen", slot: datetime) -> bool:
    """Whether a time of the usual ones counts: on a day with times of its own only if it is one of these."""
    here = slot.astimezone()
    own = apart(when).get(here.date())
    return in_its_month(when, here.date()) if own is None else f"{here:%H:%M}" in own


def with_days(
    before: "JobWhen", times: "JobWhen", said: Sequence[Mapping[str, Any]], usual: Callable[[date], list[str]]
) -> "JobWhen":
    """`times` with the days of `before` that are still to come, and those just `said`; `usual`: its times of a day.

    Raises:
        HeinzelError: If a day or all its times have passed, or a time is none; the text is for the model.
    """
    now = datetime.now().astimezone()
    days = {day: clocks for day, clocks in apart(before).items() if day > now.date() - _KEPT}
    for each in said:
        day, clocks = each["day"], list(dict.fromkeys(each["at"]))
        if day < now.date():
            msg = f"{day} has passed; it is {now:%Y-%m-%d %H:%M} now by the workspace's clock"
            raise HeinzelError(msg)
        if clocks and moment_on(day, max(clocks)) <= now:
            msg = f"{max(clocks)} has passed today; it is {now:%H:%M} now by the workspace's clock"
            raise HeinzelError(msg)
        days[day] = sorted(clocks)
        if days[day] == usual(day):
            del days[day]  # it is a day like any other again
    if days and "but" not in type(times).model_fields:  # an hz that has replaced its files while it runs (ADR 0180)
        raise HeinzelError(RESTART_FIRST)
    kept = [{"day": day, "at": clocks} for day, clocks in sorted(days.items())]
    return type(times).model_validate(times.model_dump() | ({"but": kept or None} if apart(times) or kept else {}))


def but_words(when: "JobWhen", now: datetime | None = None) -> str:
    """“, but tomorrow at 20:00 and not on 4 January”; empty when no such day is to come."""
    today = (now or datetime.now(UTC)).astimezone().date()
    said = [
        f"{_day(day, today)} at {', '.join(clocks)}" if clocks else f"not {_day(day, today)}"
        for day, clocks in sorted(apart(when).items())
        if day >= today
    ]
    return f", but {' and '.join(said)}" if said else ""


def _day(day: date, today: date) -> str:
    return {today: "today", today + timedelta(days=1): "tomorrow"}.get(day, f"on {day.day} {day:%B}")


def left_today(slots: Callable[[datetime], datetime | None], now: datetime, until: datetime | None) -> list[str]:
    """The times that were still to come today and fall into a pause that begins now; `slots`: the next after one."""
    found, at = list[str](), now
    today = now.astimezone().date()
    while (slot := slots(at)) is not None and slot.astimezone().date() == today and (until is None or slot < until):
        found.append(f"{slot.astimezone():%H:%M}")
        at = slot
    return found


__all__ = [
    "ONE_DAY",
    "SaidDay",
    "apart",
    "but_words",
    "comes_at",
    "in_its_month",
    "left_today",
    "moment_on",
    "own_moments",
    "refuse_a_pause_for_one_day",
    "same_but_days",
    "with_days",
]
