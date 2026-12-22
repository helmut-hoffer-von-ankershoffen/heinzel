"""The moments the countdown counts to: a running meeting's end, or the start of the next one.

A meeting set aside because the person chose another one has no moment of its own; it is the quiet line of the chosen.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from heinzel.services.core._attention_models import State
from heinzel.services.core._attention_overlap import counts, meets, rank
from heinzel.services.core._meeting_events import has_others, titled
from heinzel.services.core._meeting_names import anchor_of, end_key, start_key
from heinzel.spec._calendar import Event

FOLLOW_GAP = timedelta(minutes=15)  # a start this soon after an end follows it; nobody is late before that start

SOFT = timedelta(minutes=5)  # a block of my own that began during a meeting is named this long


@dataclass(frozen=True)
class Boundary:
    """A meeting's end (`current` set) or a meeting's start (`current` None)."""

    key: str
    current: Event | None
    upcoming: Event | None
    target: datetime
    also: Event | None = None
    left: frozenset[str] = frozenset()
    """The names of the short meetings inside `current` that are over: whoever stepped out for one may be back."""


@dataclass(frozen=True)
class Seen:
    """Who looks: the calendar's name, the person's own address, what they went to and what they set aside."""

    provider: str = ""
    me: str = ""
    acted: frozenset[str] = frozenset()
    aside: frozenset[str] = frozenset()


def _follows(first: Event, second: Event) -> bool:
    return first.start < second.start <= first.end + FOLLOW_GAP


def _begins(running: Event, block: Event, now: datetime) -> bool:
    """Whether my own `block` begins while `running` is on, soon or a moment ago."""
    return running.start < block.start < running.end and now < block.start + SOFT


def _firm(event: Event) -> int:
    """Which of several meetings at one time comes first: accepted or one's own, then maybe, then with others."""
    return {"tentative": 2, "pending": 4}.get(event.response or "", 0) + (not has_others(event))


def _beside(event: Event | None, aside: Sequence[Event]) -> Event | None:
    """The meeting set aside that is on at the same time as `event`."""
    return None if event is None else next((other for other in aside if meets(event, other)), None)


def boundaries(everything: Sequence[Event], now: datetime, seen: Seen) -> list[Boundary]:
    """Every moment of the meetings: the end of each one that began, handed over to what follows, and each start."""
    provider = seen.provider
    aside = [event for event in everything if counts(event) and anchor_of(event, provider) in seen.aside]
    meetings = [event for event in everything if not any(event is other for other in aside)]
    # Of meetings that start together one is counted down to; the best of the others is its quiet line.
    first: dict[datetime, Event] = {}
    second: dict[datetime, Event] = {}
    for event in sorted(meetings, key=lambda event: (event.start, _firm(event), *rank(event, seen.me))):
        if event.start not in first:
            first[event.start] = event
        else:
            second.setdefault(event.start, event)
    # One not answered, or answered maybe, is nobody's next and has no end: you may not be in it. Going to it, or
    # joining it, puts you in.
    attended = [event for event in meetings if titled(event) or start_key(event, provider) in seen.acted]
    # A plain block of my own is no meeting: nobody waits, so it is named as what comes next and never handed over to.
    # Each meeting hands over to the first that follows it. A later one, at the end of a meeting that had another
    # inside it, is nobody's next: it counts from its own start.
    leading = [
        event
        for event in attended
        if counts(event) and first[event.start] is event and start_key(event, provider) not in seen.acted
    ]
    found: list[Boundary] = []
    handed: list[Event] = []
    for event in attended:
        # A short meeting inside this one that is over hands back: from then on this one's own end counts again.
        over = [other for other in leading if event.start < other.start and other.end < event.end and other.end <= now]
        after = next((other for other in leading if _follows(event, other) and other not in over), None)
        handed += [*over, *([] if after is None else [after])]
        if event.start > now:
            continue
        end = event.end if after is None else min(event.end, after.start)
        asked = next((other for other in meetings if not titled(other) and _follows(event, other)), None)
        also = asked if after is None else second.get(after.start)
        if also is None:  # a block of my own that begins meanwhile is said, softly
            also = next((o for o in meetings if titled(o) and not counts(o) and _begins(event, o, now)), None)
        if also is None:
            also = _beside(after or event, [other for other in aside if other.end > now])
        left = frozenset(anchor_of(other, provider) for other in over)
        found.append(Boundary(end_key(event, provider), event, after, end.astimezone(UTC), also, left))
    found += [
        Boundary(
            start_key(event, provider), None, event, start.astimezone(UTC), second.get(start) or _beside(event, aside)
        )
        for start, event in first.items()
        if not any(event is other for other in handed)
    ]
    return found


def still_open(moments: Sequence[Boundary], known: Mapping[str, State]) -> list[Boundary]:
    """Without the meetings that count as over: once you go to, join or wait for a start, no earlier end calls again."""
    settled: list[Boundary] = []
    for moment in moments:
        held = known.get(moment.key)
        if held is None or moment.upcoming is None:
            continue
        if held.mode is not None or (held.done is not None and held.done.kind == "joined"):
            settled.append(moment)

    def over(moment: Boundary) -> bool:
        current = moment.current
        return current is not None and any(
            other is not moment
            and other.upcoming is not None
            and current.start < other.upcoming.start
            and (moment.upcoming is other.upcoming or moment.target <= other.upcoming.start)
            for other in settled
        )

    return [moment for moment in moments if not over(moment)]
