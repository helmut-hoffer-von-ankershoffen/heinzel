"""What comes after a meeting, by the type the calendar gives it, and what staying longer costs (ADR 0191).

A type is never guessed from a title: a meeting has other people, focus time and out of office are the calendar's own
kinds, a block without guests is one's own. Pure, like the countdown's planning.
"""

from datetime import datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import ConfigDict, Field

from heinzel.services.core._meeting_events import has_others, link_of, meetings, people, title_of, titled
from heinzel.services.core._meeting_place import is_somewhere, street_address
from heinzel.spec._calendar import Event
from heinzel.spec._model import BaseModel

FOLLOWS = timedelta(minutes=15)
"""What starts this soon after an end comes right after it."""
EXTENSIONS = (5, 10, 15)
"""The minutes a meeting can be made longer by, each with its price."""
SHORT = timedelta(minutes=15)
"""A meeting this short shows its end only in its last `SHORT_HORIZON`, so the display does not fill it."""
SHORT_HORIZON = timedelta(minutes=5)
LINK_LEAD = 2
ROOM_LEAD = 5
UNKNOWN_WAY = 20
"""Minutes to set out before a meeting at an address whose travel time nobody knows."""
BREAK = timedelta(minutes=3)
"""A break shorter than this is none: it is not offered."""

AfterKind = Literal["meeting", "focus", "away", "place", "own", "later", "last", "back", "still"]


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True)


class Tomorrow(_Record):
    title: str = Field(description="Tomorrow's first meeting.")
    start: int = Field(description="When it starts, in epoch seconds.")


class After(_Record):
    """What follows the running meeting."""

    kind: AfterKind = Field(
        description="meeting (right after), focus, away (out of office), place (another working location), own (a "
        "block without guests), later (something later today), last (nothing more today), back (the longer meeting "
        "you stepped out of is still on) or still (the one you did not choose is still on)."
    )
    title: str | None = Field(default=None, description="Its title; null for the last one and for a private entry.")
    start: int | None = Field(default=None, description="When it starts, in epoch seconds; you are free until then.")
    end: int | None = Field(default=None, description="When it ends, in epoch seconds.")
    join: str | None = Field(default=None, description="Of a meeting that is still on: its https video link.")
    tomorrow: Tomorrow | None = Field(default=None, description="After the last one: tomorrow's first meeting.")
    as_of: str | None = Field(
        default=None,
        description="When its calendar was last read, such as 09:40, if that can't be read now: it may have changed.",
    )


class Price(_Record):
    """What a stay-longer costs, shown before it is chosen."""

    minutes: int = Field(description="How much longer.")
    costs: Literal["nothing", "waits", "focus", "own", "away"] = Field(
        description="Nothing, a meeting that waits, or minutes of focus time, your own block or your time off."
    )
    title: str | None = Field(default=None, description="What it costs, by title.")
    takes: int = Field(default=0, description="Minutes the others wait, or that are taken from it.")
    people: int = Field(default=0, description="How many people wait.")
    late: int = Field(default=0, description="How many meetings become late, the ones after the first included.")
    says: str = Field(
        default="",
        description="What goes to whom and what moves at once with it, by your standing yes; empty when nobody is told "
        "or a preview comes first.",
    )
    without: str = Field(
        default="", description="Which calendars can't be read, and what a stay-longer leaves alone for that."
    )
    until: int = Field(default=0, description="The new end, in epoch seconds, as it is shown; 0 where a preview comes.")
    key: str = Field(
        default="",
        description="A digest of what goes out and moves with it. A stay-longer without a preview sends it back with "
        "`until`, and is made only while it would still do the same.",
    )


def lead(event: Event, travel: int | None = None) -> int:
    """Minutes before its start at which one sets out: a call 2, a room 5, an address the way there plus 5."""
    if is_address(event):
        return (travel if travel is not None else UNKNOWN_WAY - ROOM_LEAD) + ROOM_LEAD
    return ROOM_LEAD if is_somewhere(event) or link_of(event) is None else LINK_LEAD


def is_address(event: Event) -> bool:
    """Whether one has to travel to it: a written address, not a booked room and not a named place."""
    return street_address(event.location) is not None and not _room(event)


def _room(event: Event) -> bool:
    """A booked room, or a place named without a street: a number and a comma make an address, `Room Linde` none."""
    text = event.location or ""
    return bool(event.rooms) or not ("," in text and any(char.isdigit() for char in text))


def horizon(current: Event | None) -> timedelta | None:
    """How long before its end a short meeting shows; None for the usual time."""
    return SHORT_HORIZON if current is not None and current.end - current.start <= SHORT else None


def what_follows(events: list[Event], current: Event, now: datetime, home: str | None = None) -> After:
    """What follows `current` when no meeting comes right after it, by the calendar's own types."""
    zone = ZoneInfo(home) if home else current.end.tzinfo
    end = current.end.astimezone(zone)
    midnight = datetime.combine(end.date() + timedelta(days=1), time(), tzinfo=zone)
    coming = sorted((e for e in _plans(events) if e is not current and e.end > end and e.start < midnight), key=_order)
    coming = [event for event in coming if event.start >= current.start]
    for event in coming:
        if event.start > end + FOLLOWS:
            break
        kind: AfterKind = _KINDS.get(event.kind) or ("meeting" if has_others(event) else "own")
        return _entry(kind, event)
    moved = _other_place(events, current, midnight)
    if moved is not None and (not coming or moved.start <= coming[0].start):
        return _entry("place", moved, title=moved.working_location.label if moved.working_location else None)
    if coming:
        return _entry(_KINDS.get(coming[0].kind) if coming[0].kind == "out_of_office" else "later", coming[0])
    del now
    dawn = [event for event in _plans(events) if event.start >= midnight and event.kind not in _KINDS]
    first = min(dawn, key=_order, default=None)
    return After(
        kind="last",
        tomorrow=None if first is None else Tomorrow(title=title_of(first), start=int(first.start.timestamp())),
    )


_KINDS: dict[str, AfterKind] = {"focus_time": "focus", "out_of_office": "away"}


def _order(event: Event) -> tuple[datetime, bool, str]:
    return event.start, not has_others(event), event.id


def _plans(events: list[Event]) -> list[Event]:
    """What I have agreed to or planned: meetings, my own blocks, focus time and time off; never all-day entries."""
    mine = [event for event in meetings(events) if titled(event)]
    own = [
        event
        for event in events
        if event.kind in _KINDS
        and not event.all_day
        and event.status.casefold() not in {"cancelled", "canceled"}
        and event.response != "declined"
    ]
    return mine + own


def _other_place(events: list[Event], current: Event, midnight: datetime) -> Event | None:
    """Where the day goes on elsewhere: a working location starting later today, other than the one at `current`."""
    places = sorted((e for e in events if e.kind == "working_location" and e.working_location), key=_order)
    here = next((e.working_location for e in places if e.start <= current.start < e.end), None)
    return next(
        (e for e in places if current.end <= e.start < midnight and here is not None and e.working_location != here),
        None,
    )


def _entry(kind: AfterKind | None, event: Event, title: str | None = None) -> After:
    named = None if event.private else title or title_of(event)
    return After(kind=kind or "later", title=named, start=int(event.start.timestamp()), end=int(event.end.timestamp()))


def prices(events: list[Event], current: Event, following: Event | None, target: datetime) -> list[Price]:
    """What each stay-longer from `target` costs: the first thing it runs into, a meeting before anything else."""
    found: list[Price] = []
    planned = sorted((e for e in _plans(events) if e is not current and e.start >= current.start), key=_order)
    for minutes in EXTENSIONS:
        until = target + timedelta(minutes=minutes)
        if following is not None and following.start < until:
            if has_others(following):
                found.append(_price(minutes, "waits", following, until, _delayed(events, following, until)))
            else:  # an appointment of my own: nobody waits, it only gets shorter
                found.append(_price(minutes, "own", following, until))
            continue
        hit = [event for event in planned if event.start < until and event.end > target]
        first = next((event for event in hit if has_others(event)), None) or (hit[0] if hit else None)
        if first is None:
            found.append(Price(minutes=minutes, costs="nothing"))
        elif has_others(first) and first.kind not in _KINDS:
            found.append(_price(minutes, "waits", first, until, _delayed(events, first, until)))
        else:
            costs = {"focus_time": "focus", "out_of_office": "away"}.get(first.kind, "own")
            found.append(_price(minutes, costs, first, until))
    return found


def _delayed(events: list[Event], first: Event, until: datetime) -> int:
    """How many meetings start late when `first` starts at `until` and every one keeps its length."""
    late, end = 1, first.end + (until - first.start)
    for event in sorted((e for e in meetings(events) if titled(e) and has_others(e)), key=_order):
        if event.id == first.id or event.start < first.start:
            continue
        if event.start >= end:
            break
        late, end = late + 1, event.end + (end - event.start)
    return late


def _price(minutes: int, costs: str, event: Event, until: datetime, late: int = 0) -> Price:
    return Price.model_validate(
        {
            "minutes": minutes,
            "costs": costs,
            "title": None if event.private else title_of(event),
            "takes": max(0, -int((event.start - until).total_seconds() // 60)),
            "people": people(event) if costs == "waits" else 0,
            "late": late,
        }
    )
