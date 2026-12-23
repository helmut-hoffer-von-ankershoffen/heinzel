"""What hz saw when it last looked at the calendar, and which starts went by since without a look.

A meeting is said late only if hz itself was away at its start: the computer slept, or hz was not running. While hz
looks every half minute no start is missed; a corrected start, a meeting added at the last moment and a late
invitation have their own ways. Whoever is in a meeting is told of no other one.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from pydantic import AwareDatetime, BaseModel, Field

from heinzel.services.core._meeting_events import has_others, titled
from heinzel.services.core._meeting_names import anchor_of
from heinzel.services.core._remembered import remembered
from heinzel.spec._calendar import Event

ABSENT = timedelta(seconds=90)
"""A pause between two looks longer than this: hz was away. Awake it looks every 30 seconds."""
LATE = timedelta(minutes=10)
"""How long after its start a missed meeting is still said."""
MOVED = timedelta(minutes=15)
"""A meeting whose start moved by at most this much is still the same one to the person."""


@dataclass(frozen=True)
class Around:
    """The meetings one look found, each one there is and not only the current and the next one."""

    provider: str
    events: Sequence[Event]
    until: datetime | None = None
    """How far ahead they were read; None when a calendar is missing in them."""

    def on(self, now: datetime) -> list[Event]:
        """The meetings running at `now`, the one that began first in front."""
        return sorted((e for e in self.events if e.start <= now < e.end), key=lambda e: (e.start, e.id))


class Look(BaseModel):
    """One look, as it is kept: digests and times, no titles."""

    at: AwareDatetime
    until: AwareDatetime | None = None
    known: list[str] = Field(default_factory=list[str])
    """The meetings the calendar held up to `until`."""
    mine: dict[str, AwareDatetime] = Field(default_factory=dict[str, AwareDatetime])
    """The meetings the person is in or was reminded of, with their starts then."""


def look(around: Around, now: datetime, reminded: Iterable[Event]) -> Look:
    """What to keep of a look at `now`; `reminded` are the meetings about to begin that were said."""
    inside = [event for event in around.on(now) if titled(event)]
    return Look(
        at=now.astimezone(UTC),
        until=around.until,
        known=sorted({anchor_of(event, around.provider) for event in around.events}),
        mine={anchor_of(event, around.provider): event.start for event in [*inside, *reminded]},
    )


def missed(around: Around, now: datetime, last: Look | None) -> list[Event]:
    """The meetings that began a moment ago while hz was away; none for whoever is in one, or before the first look."""
    if last is None:
        return []
    at = remembered(last.at, now)
    if at is not None and now - at <= ABSENT:
        return []
    # A look at a time still to come was made by a wrong clock: it saw no true start, nor what the person is in.
    seen = Look(at=now) if at is None else last
    began = [event for event in around.on(now) if now - event.start < LATE and (at is None or at < event.start)]
    names = {event.id: anchor_of(event, around.provider) for event in around.events}

    def inside(event: Event) -> bool:
        start = seen.mine.get(names[event.id])
        return start is not None and abs(event.start - start) <= MOVED

    def added(event: Event) -> bool:
        return seen.until is not None and event.start < seen.until and names[event.id] not in seen.known

    if any(inside(event) and has_others(event) for event in around.on(now)):
        return []
    return [event for event in began if not inside(event) and not added(event)]
