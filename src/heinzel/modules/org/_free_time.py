"""When you are free, worked out by hz from every calendar you show (ADR 0248).

An AI that is handed a week reads a gap out of it and forgets the way to the practice, the hour that summer time takes
or the calendar that could not be read. So hz does the sum: your working hours and your time zone from your profile,
less everything that takes time, less the way to an entry that has a place. A calendar that was not read makes no time
free: then the times stand apart, as what is free unless that calendar holds something.

The answer names times only and no word of an entry, so nothing a stranger wrote comes in with it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.org._coming",
    "heinzel.modules.org._models",
    "heinzel.modules.org._selection",
]

from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Annotated, Final, Self

from pydantic import AwareDatetime, Field, model_validator

from heinzel import Calendar, Event, HeinzelError, Module, Window
from heinzel.kernel import CapabilityView
from heinzel.modules.org._agenda import (
    CALENDAR,
    Bindings,
    Chosen,
    effective_selection,
    local_now,
    single_source_note,
    week_sources,
)
from heinzel.modules.org._coming import register as register_coming
from heinzel.modules.org._models import OrgSettings
from heinzel.modules.org._selection import CalendarChoice
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from rich.console import RenderableType

type Stretch = tuple[datetime, datetime]

LONGEST: Final = 62
"""Days one question may cover."""
SHOWN: Final = 12
_WORKDAYS: Final = frozenset(range(5))
_QUARTER: Final = 15
_TAKE_NO_TIME: Final = frozenset({"working_location", "birthday"})
_CLOCK: Final = r"^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$"
_NAMED: Final = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

Minutes = Annotated[int, Field(ge=5, le=720, description="How long it has to be, in minutes.")]
Between = Annotated[
    str | None,
    Field(pattern=_CLOCK, description="Clock times such as `18:00-21:00`; none: the working hours of your profile."),
]


class FreeAsk(BaseModel):
    """What is asked for."""

    minutes: Minutes
    since: date = Field(description="The first day.")
    until: date = Field(description="The last day, itself included.")
    between: Between = None
    weekends: bool = Field(default=False, description="Whether Saturday and Sunday count too.")
    away: bool = Field(default=False, description="Whether it is at a place you have to go to.")

    @model_validator(mode="after")
    def _in_order(self) -> Self:
        if self.until < self.since:
            msg = "`until` is before `since`"
            raise ValueError(msg)
        if (self.until - self.since).days >= LONGEST:
            msg = f"One question covers {LONGEST} days at most"
            raise ValueError(msg)
        if self.between is not None and self.between[:5] >= self.between[6:]:
            msg = "`between` begins before it ends, on one day"
            raise ValueError(msg)
        return self


class FreeStretch(BaseModel):
    """A time with nothing in it."""

    start: AwareDatetime = Field(description="When it begins, in your time zone.")
    end: AwareDatetime = Field(description="When it ends.")
    says: str = Field(description="The same in words.")


class FreeTimes(BaseModel):
    """When you are free, and what was looked at to know it."""

    says: str = Field(description="The answer in words.")
    sure: bool = Field(default=False, description="Whether every calendar you show was read.")
    problem: str | None = Field(default=None, description="What could not be read; none when all of it was.")
    times: list[FreeStretch] = Field(default_factory=list[FreeStretch], description="The free times, the first first.")
    unless_there: list[FreeStretch] = Field(
        default_factory=list[FreeStretch],
        description="Free as far as was read; what could not be read may stand there.",
    )
    more: int = Field(default=0, description="How many later ones are not shown.")
    calendars: list[str] = Field(default_factory=list[str], description="The calendars that were asked.")
    switched_off: int = Field(default=0, description="How many calendars you have switched off; they were not asked.")
    hours: str = Field(default="", description="Between which clock times it looked.")
    timezone: str | None = Field(default=None, description="The time zone of all of it.")
    travel_minutes: int = Field(default=0, description="Minutes kept free on each side of an entry with a place.")


def takes_time(event: Event) -> bool:
    """Whether somebody with `event` in the calendar is busy then; an invitation nobody answered counts."""
    return not (
        event.free or event.response == "declined" or event.status == "cancelled" or event.kind in _TAKE_NO_TIME
    )


def has_a_way(event: Event) -> bool:
    """Whether one has to go somewhere for it: it has a place, and is neither a call nor a whole day."""
    place = (event.location or "").strip()
    return bool(place) and "://" not in place and not event.conference_url and not event.all_day


def _clock(said: str) -> time:
    return time(int(said[:2]), int(said[3:]))


def _hours_of(day: date, ask: FreeAsk, now: datetime, hours: tuple[int, int]) -> Stretch:
    """The first and the last moment of `day` that count, as moments: between them lies what the clocks really give."""
    first, last = (time(hours[0]), hours[1]) if ask.between is None else (_clock(ask.between[:5]), None)
    begin = datetime.combine(day, first, tzinfo=now.tzinfo)
    if last is None:
        end = datetime.combine(day, _clock((ask.between or "")[6:]), tzinfo=now.tzinfo)
    else:  # a working day may end at 24
        end = datetime.combine(day + timedelta(days=last // 24), time(last % 24), tzinfo=now.tzinfo)
    return begin.astimezone(UTC), end.astimezone(UTC)


def _on_a_quarter(moment: datetime) -> datetime:
    whole = moment.replace(second=0, microsecond=0)
    whole += timedelta(minutes=1) if whole < moment else timedelta()
    return whole + timedelta(minutes=-whole.minute % _QUARTER)


def free_stretches(
    events: Iterable[Event], ask: FreeAsk, now: datetime, hours: tuple[int, int], travel: int
) -> list[Stretch]:
    """Every time between now and the last day that is long enough, in the zone of `now`."""
    busy = list[Stretch]()
    for event in filter(takes_time, events):
        way = timedelta(minutes=travel if ask.away or has_a_way(event) else 0)
        start, end = event.start, event.end
        if event.all_day:  # its dates count, for a calendar may give them as midnights of another zone
            start, end = (datetime.combine(each.date(), time(), now.tzinfo) for each in (start, end))
        busy.append((start.astimezone(UTC) - way, end.astimezone(UTC) + way))
    busy.sort()
    found, long = list[Stretch](), timedelta(minutes=ask.minutes)
    days = [ask.since + timedelta(days=ahead) for ahead in range((ask.until - ask.since).days + 1)]
    only_weekend = all(day.weekday() not in _WORKDAYS for day in days)  # then they named it
    for day in days:
        if not (ask.weekends or only_weekend) and day.weekday() not in _WORKDAYS:
            continue
        begin, end = _hours_of(day, ask, now, hours)
        begin = max(begin, _on_a_quarter(now.astimezone(UTC)))
        for start, stop in busy:
            if stop <= begin or start >= end:
                continue
            if start - begin >= long:
                found.append((begin, start))
            begin = max(begin, stop)
        if end - begin >= long:
            found.append((begin, end))
    return [(start.astimezone(now.tzinfo), stop.astimezone(now.tzinfo)) for start, stop in found]


def _said(start: datetime, end: datetime) -> str:
    return f"{_NAMED[start.weekday()]}, {start:%Y-%m-%d}, {start:%H:%M} to {end:%H:%M}"


def read_free(  # noqa: PLR0913, PLR0917 - who is asked, and what for
    calendar: Calendar, bindings: Bindings, settings: OrgSettings, choice: Chosen, ask: FreeAsk, now: datetime
) -> FreeTimes:
    """Work out when you are free; it never fails, but says why it doesn't know."""
    hours = ask.between or f"{settings.working_hours[0]:02}:00-{settings.working_hours[1]:02}:00"
    known = FreeTimes(
        says="Nothing is known about free times: no calendar was read.",
        hours=hours if ask.weekends else f"{hours}, Monday to Friday",
        timezone=settings.timezone or getattr(now.tzinfo, "key", None),
        travel_minutes=settings.travel_minutes,
    )
    adapter, problem = bindings.serves(CALENDAR)
    if adapter is None or problem is not None:
        return known.model_copy(update={"problem": f"No calendar can be read. {bindings.fix(CALENDAR.capability)}"})
    used, way = effective_selection(adapter, None, choice), timedelta(minutes=settings.travel_minutes)
    first = datetime.combine(ask.since, time(), tzinfo=now.tzinfo) - way
    last = datetime.combine(ask.until + timedelta(days=1), time(), tzinfo=now.tzinfo) + way
    try:
        events, sources, warnings = week_sources(calendar, Window(since=first, until=last), adapter, used)
    except HeinzelError as exc:
        return known.model_copy(update={"problem": str(exc)})
    except Exception as exc:  # noqa: BLE001 - a broken connector is a sentence in the answer, as in the agenda
        return known.model_copy(update={"problem": f"Reading your calendar failed: {type(exc).__name__}"})
    asked = [each for each in sources or [] if each.id not in used.excluded]
    if sources is None:
        warnings = [*warnings, single_source_note(adapter)]
    elif not asked:
        return known.model_copy(update={"problem": "Every calendar is switched off.", "switched_off": len(sources)})
    found = free_stretches(events, ask, now, settings.working_hours, settings.travel_minutes)
    shown = [FreeStretch(start=start, end=end, says=_said(start, end)) for start, end in found[:SHOWN]]
    span = f"from {_NAMED[ask.since.weekday()]}, {ask.since} to {_NAMED[ask.until.weekday()]}, {ask.until}"
    if warnings:
        says = f"Not sure: a calendar could not be read. Never say that a time {span} is free without saying that."
    elif found:
        says = f"{len(found)} free times of {ask.minutes} minutes or more {span}."
    else:
        says = f"No {ask.minutes} minutes in one piece are free {span}, between {known.hours}."
    return known.model_copy(
        update={
            "says": says,
            "sure": not warnings,
            "problem": " ".join(warnings) or None,
            "unless_there" if warnings else "times": shown,
            "more": len(found) - len(shown),
            "calendars": [" ".join(each.title.split())[:80] for each in asked],
            "switched_off": len(sources or []) - len(asked),
        }
    )


def render_free(found: FreeTimes) -> "RenderableType":
    """One line for each time."""
    from rich.text import Text  # noqa: PLC0415 - only a terminal needs it

    lines = [found.says, *(each.says for each in (*found.times, *found.unless_there))]
    return Text("\n".join([*lines, *([found.problem] if found.problem else [])]))


def register_reads(module: Module) -> None:
    """Give the org module what it reads of your calendars for you: what is coming, and when you are free.

    No Heinzel gets `free` as it stands: its own tool asks hz for it, and that marks a turn less (ADR 0248).
    """
    register_coming(module)

    @module.operation(
        render=render_free,
        private=True,
        heads={"cli", "web"},
        requires=["calendar:read"],
        optional=True,
    )
    def free(  # noqa: PLR0913, PLR0917 - what is asked for, one word each
        calendar: Calendar,
        view: CapabilityView,
        settings: OrgSettings,
        choice: CalendarChoice,
        since: Annotated[date, Field(description="The first day, as 2027-01-04.")],
        until: Annotated[date, Field(description="The last day, itself included.")],
        minutes: Minutes = 60,
        between: Between = None,
        weekends: Annotated[bool, Field(description="Whether Saturday and Sunday count too.")] = False,
        away: Annotated[bool, Field(description="Whether it is at a place you have to go to.")] = False,
    ) -> FreeTimes:
        """Work out when you are free, from every calendar you show, your working hours and the way to places.

        Raises:
            HeinzelError: If the days or the clock times are in the wrong order, or too many.
        """
        try:
            ask = FreeAsk(minutes=minutes, since=since, until=until, between=between, weekends=weekends, away=away)
        except ValueError as exc:
            msg = str(exc).splitlines()[-2].strip() if "\n" in str(exc) else str(exc)
            raise HeinzelError(msg) from None
        return read_free(calendar, view, settings, choice, ask, local_now(settings.timezone))
