"""What hz knows of the calendars, when it last looked, and which starts went by since without a look.

One rule for the countdown and the reminders: a calendar that can't be read is judged from its last good read, for
`GOOD_FOR`. A meeting is said late only if hz itself was away at its start: the computer slept, hz was not running, or
it knew nothing of that calendar any more. A corrected start, a meeting added at the last moment and a late invitation
have their own ways.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from pydantic import AwareDatetime, Field

from heinzel.services.core._meeting_events import has_others, titled
from heinzel.services.core._meeting_names import anchor_name, anchor_of
from heinzel.services.core._remembered import remembered
from heinzel.spec._calendar import Event
from heinzel.spec._model import BaseModel

GOOD_FOR = timedelta(hours=12)
"""How long the last good read of a calendar that fails is used."""
REACH = timedelta(hours=24)
"""How far ahead of it such a read is kept."""
ABSENT = timedelta(seconds=90)
"""A pause between two looks longer than this: hz was away. Awake it looks every 30 seconds."""
SLOW = timedelta(minutes=5)
"""A read that hangs can take this long: up to it a pause counts towards an outage, as `ABSENT` at most."""
LATE = timedelta(minutes=10)
"""How long after its start a missed meeting is still said."""
MOVED = timedelta(minutes=15)
"""A meeting whose start moved by at most this much is still the same one to the person."""


@dataclass(frozen=True)
class Source:
    """One calendar as it was read well last: when, and the starts of what it held, by event id."""

    at: datetime
    starts: Mapping[str, datetime]


@dataclass(frozen=True)
class Blind:
    """That a calendar can't be read now."""

    since: datetime
    clock: str
    """That time as every line says it, with the day when it was not today."""
    every: bool
    """Whether none can be read, or only one of several."""
    working: bool = True
    """Whether the person works now."""
    asked: timedelta = timedelta()
    """How long it was asked in vain without a pause: the computer awake and the network up."""


@dataclass(frozen=True)
class Around:
    """The meetings one look found, each one there is and not only the current and the next one."""

    provider: str
    events: Sequence[Event]
    sources: Mapping[str, Source] = field(default_factory=dict[str, Source])
    complete: bool = True
    """Whether each selected calendar is among `sources`."""
    old: frozenset[str] = frozenset()
    """The ids of the events known only from an old read."""
    blind: Blind | None = None
    unread: tuple[int | None, bool] | None = None
    """Since when a calendar can't be read, in epoch seconds, and whether none can; also one nothing is known of."""
    everything: Sequence[Event] = ()
    """The meetings and what else the calendars hold, such as where the person works that day."""
    settled: frozenset[str] = frozenset()
    """The ids of the events whose start is not said late: answered on a meeting card, or left for another one."""
    together: Mapping[str, str] = field(default_factory=dict[str, str])
    """For accepted meetings that start at once, by event id: the id of the one their common notice goes by."""
    several: frozenset[str] = frozenset()
    """The ids of the meetings the next reminder names in one line; empty when it names one."""

    def on(self, now: datetime) -> list[Event]:
        """The meetings running at `now`, the one that began first in front."""
        return sorted((e for e in self.events if e.start <= now < e.end), key=lambda e: (e.start, e.id))

    def note(self, event: Event) -> str:
        """What a line about `event` ends with when it is known only from an old read."""
        return "" if self.blind is None or event.id not in self.old else f" (as of {self.blind.clock})"


class Seen(BaseModel):
    """What one calendar held at its last good read: digests and starts in epoch seconds, no titles."""

    at: AwareDatetime
    starts: dict[str, int] = Field(default_factory=dict[str, int])


class Look(BaseModel):
    """One look, as it is kept."""

    at: AwareDatetime
    calendars: dict[str, Seen] = Field(default_factory=dict[str, Seen])
    mine: dict[str, int] = Field(default_factory=dict[str, int])
    """The meetings the person is in or was reminded of, with their starts then."""


class Outage(BaseModel):
    """A calendar that can't be read, as every process of hz knows it."""

    since: AwareDatetime
    """When it was read last."""
    at: AwareDatetime
    """The last look in vain."""
    asked: float = 0.0
    """Seconds it was asked in vain so far; a sleep, or a while without a network, adds nothing and takes nothing."""


def in_vain(last: Outage | None, since: datetime, now: datetime, *, online: bool) -> Outage:
    """The outage after one more look in vain at `now`."""
    if last is None or remembered(last.at, now) is None or now - last.since >= GOOD_FOR:
        return Outage(since=since, at=now)
    pause = now - last.at
    counts = online and timedelta(0) <= pause <= SLOW
    asked = last.asked + (min(pause, ABSENT).total_seconds() if counts else 0.0)
    return Outage(since=last.since, at=max(now, last.at), asked=asked)


def look(around: Around, now: datetime, reminded: Iterable[Event], last: Look | None) -> Look:
    """What to keep of a look at `now`; `reminded` are the meetings about to begin that were said.

    What it did not see is carried over from the `last` one: a calendar that gives nothing now forgets nothing.
    """
    calendars = {
        name: Seen(
            at=source.at, starts={anchor_name(id_, around.provider): _epoch(s) for id_, s in source.starts.items()}
        )
        for name, source in around.sources.items()
        if now - source.at < GOOD_FOR
    }
    inside = [event for event in around.on(now) if titled(event)]
    mine = {anchor_of(event, around.provider): _epoch(event.start) for event in [*inside, *reminded]}
    if last is not None and remembered(last.at, now) is not None:
        there = around.sources.keys() if around.complete else last.calendars.keys()
        blank = {name: seen for name, seen in last.calendars.items() if name in there and name not in calendars}
        if blank:
            calendars |= blank
            today = _epoch(now - REACH)
            mine = {name: start for name, start in last.mine.items() if start > today} | mine
    return Look(at=now, calendars=calendars, mine=mine)


def missed(around: Around, now: datetime, last: Look | None) -> list[Event]:
    """The meetings that began a moment ago while hz was away, the first one in front; none before the first look.

    Whoever is in a meeting hears of no invitation that is not accepted.
    """
    if last is None:
        return []
    on, own = around.on(now), remembered(last.at, now)
    # A look at a time still to come was made by a wrong clock: it saw no true start, nor what the person is in.
    mine = {} if own is None else last.mine

    def inside(event: Event) -> bool:
        start = mine.get(anchor_of(event, around.provider))
        return start is not None and abs(_epoch(event.start) - start) <= MOVED.total_seconds()

    began = [
        event
        for event in on
        if now - event.start < LATE
        and event.id not in around.settled
        and not inside(event)
        and (own is None or _unseen(event, around, now, last))
    ]
    if any(inside(event) and has_others(event) for event in on):
        began = [event for event in began if titled(event)]
    return began


def _unseen(event: Event, around: Around, now: datetime, last: Look) -> bool:
    """Whether hz was away when `event` began, as far as it knew of it then."""
    names = [name for name, source in around.sources.items() if event.id in source.starts]
    before = [last.calendars[name] for name in names if name in last.calendars]
    if not before:  # its calendar was never read before
        return False
    anchor, start = anchor_of(event, around.provider), _epoch(event.start)
    known = [seen for seen in before if anchor in seen.starts]
    if any(seen.starts[anchor] == start and event.start - seen.at < GOOD_FOR for seen in known):
        at = last.at  # each look since then knew this start, also one that could not read the calendar
    elif known or all(event.start - seen.at >= REACH for seen in before):
        at = max(seen.at for seen in before)
    else:  # added since, or an invitation that came late
        return False
    return at < event.start and now - at > ABSENT


def _epoch(moment: datetime) -> int:
    return int(moment.timestamp())
