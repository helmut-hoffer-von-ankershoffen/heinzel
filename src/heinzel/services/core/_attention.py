"""Pure planning of the meeting countdown object; no provider access, storage or clock reads occur here.

hz owns one object per boundary (a meeting end or the next start) with absolute epoch seconds. Clients draw lines,
colour and sound from it with their own clock.
"""

import hashlib
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from heinzel.services.core._attention_choices import Can, Choice, Mode, choices, level, permitted
from heinzel.services.core._attention_models import (
    HATS,
    UNKNOWN,
    Also,
    Asked,
    AttentionAnswer,
    AttentionRead,
    CalendarEvents,
    CountdownAlert,
    Current,
    Done,
    Given,
    Next,
    Object,
    Running,
    Speaker,
    State,
    Unread,
    speaker_of,
)
from heinzel.services.core._meeting_events import (
    has_others,
    is_meeting,
    line,
    link_of,
    meetings,
    title_of,
    titled,
    unanswered,
)
from heinzel.services.core._meeting_place import meeting_place, near_places, street_address
from heinzel.spec._calendar import Event

HORIZON = timedelta(minutes=10)  # an untouched object appears this long before its target
LINGER = timedelta(minutes=15)  # and is gone this long after it
ANSWERED = timedelta(seconds=30)  # a joined, declined or ended one is gone this soon; a missed one stays to be seen
FOLLOW_GAP = timedelta(minutes=15)  # a start this soon after an end follows it; nobody is late before that start
TAKEOVER = timedelta(minutes=5)  # an upcoming target this close replaces an overdue one
MISSED = timedelta(minutes=5)
MOVED_FAR = timedelta(minutes=15)  # a next meeting that moved further is another one to the person
WAY = timedelta(minutes=5)  # on the way, the object is gone this long after the start
JOIN_CLOSES = timedelta(minutes=2)  # and stays offered at least this long after it, whoever else is invited
ALONE = timedelta(minutes=1)  # a block without other people or a link is gone this long after its start: nobody waits


@dataclass(frozen=True)
class Known:
    """What is known when one object is looked up again: the events, and what was done and answered here."""

    events: list[Event]
    provider: str = ""
    states: Sequence[State] = ()
    answers: Mapping[str, Given] = field(default_factory=dict[str, Given])


@dataclass(frozen=True)
class _Boundary:
    """A meeting's end (`current` set) or a meeting's start (`current` None)."""

    key: str
    current: Event | None
    upcoming: Event | None
    target: datetime
    also: Event | None = None


def plan(  # noqa: PLR0913 - the events, the instant, the state and what places and voices the object
    events: list[Event],
    now: datetime,
    state: State | Iterable[State] | None = None,
    *,
    provider: str = "",
    speaker: Speaker | None = None,
    home: str | None = None,
    answers: Mapping[str, Given] | None = None,
) -> Object | None:
    """The one countdown object to show at an aware instant, or None.

    `events` must include the meetings that ended within the last `LINGER`. All-day, declined and cancelled events
    count as absent. `state` is one record or several, each for its own object. `home` is the user's IANA time zone,
    whose city is where they are on a day without a working location (see `near_places`).

    Raises:
        ValueError: If now is not timezone-aware.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        msg = "now must have a timezone"
        raise ValueError(msg)
    instant = now.astimezone(UTC)
    records = [state] if isinstance(state, State) else list(state or ())
    known = {record.id: record for record in records}
    objects: list[Object] = []
    boundaries = _all_boundaries(Known(events, provider, records, answers or {}), instant)
    known |= {b.key: _resolved(b, known[b.key], provider) for b in boundaries if b.key in known}
    for boundary in _open(boundaries, known):
        held = known.get(boundary.key)
        target = _target(boundary, held, instant)
        # Between a meeting and the next one the display stays, whatever the time to that start.
        between = boundary.current is not None and _mode(boundary, held, instant) == "free"
        opened = held is not None or between or instant >= target - HORIZON
        if opened and instant < target + _lasts(boundary, held, instant):
            objects.append(_object(boundary, held, target, instant, speaker or Speaker(), _Where(events, home)))
    item = _select(objects, instant)
    # Hidden only after the choice, so a finished object still keeps an older overdue one from returning.
    if item and item.done and item.done.kind != "missed" and instant.timestamp() >= item.done.at + ANSWERED.seconds:
        return None
    return item


def running(events: list[Event], now: datetime, home: str | None = None) -> Running | None:
    """The real meeting running at an aware instant that ends first, or None.

    Only an event that `titled` keeps counts: never an all-day or day-long block, someone else's entry, an invitation
    not accepted, one shown as free, or a kind that is not a meeting.

    Raises:
        ValueError: If now is not timezone-aware.
    """
    _aware(now)
    found = [event for event in events if titled(event) and event.start <= now < event.end]
    if not found:
        return None
    event = min(found, key=lambda event: (event.end, event.start, event.id))
    return _running(event, _Where(events, home))


def coming(events: list[Event], now: datetime, home: str | None = None) -> Running | None:
    """The real meeting that starts next after an aware instant, by the same rule as `running`, or None.

    Raises:
        ValueError: If now is not timezone-aware.
    """
    _aware(now)
    found = [event for event in events if titled(event) and event.start > now]
    if not found:
        return None
    event = min(found, key=lambda event: (event.start, event.end, event.id))
    return _running(event, _Where(events, home))


def unsettled(events: list[Event], now: datetime, before: datetime | None = None) -> Event | None:
    """The first meeting you have not answered or said maybe to, coming up or just begun, starting by `before`.

    Raises:
        ValueError: If now is not timezone-aware.
    """
    _aware(now)
    found = [
        event
        for event in events
        if is_meeting(event)
        and not titled(event)
        and event.start > now - MISSED
        and event.end > now
        and (before is None or event.start <= before)
    ]
    return min(found, key=lambda event: (event.start, event.end, event.id), default=None)


def asked(events: list[Event], now: datetime, home: str | None = None) -> Asked | None:
    """`unsettled` by the next settled start, with its place line, for the Mac's menu bar title."""
    nearest = coming(events, now, home)
    event = unsettled(events, now, None if nearest is None else datetime.fromtimestamp(nearest.start, UTC))
    if event is None or event.start <= now:
        return None
    shown = _running(event, _Where(events, home)).model_dump()
    return Asked(**shown, answer="tentative" if event.response == "tentative" else "pending")


@dataclass(frozen=True)
class _Where:
    """What places a meeting's location line: the events (for the day's working location) and the home zone."""

    events: list[Event]
    home: str | None

    def of(self, event: Event) -> str | None:
        return meeting_place(event, near_places(self.events, event.start, self.home))


def _running(event: Event, where: _Where) -> Running:
    return Running(
        title=title_of(event),
        start=int(event.start.timestamp()),
        end=int(event.end.timestamp()),
        where=where.of(event),
    )


def _aware(now: datetime) -> None:
    if now.tzinfo is None or now.utcoffset() is None:
        msg = "now must have a timezone"
        raise ValueError(msg)


def upcoming(day: Known, now: datetime, key: str) -> Event | None:
    """The meeting that follows the boundary `key` at an aware instant: the one late, decline and extend concern.

    Raises:
        ValueError: If now is not timezone-aware.
    """
    found = _boundary(day, now, key)
    return None if found is None else found.upcoming


def ending(day: Known, now: datetime, key: str) -> Event | None:
    """The running meeting whose end is the boundary `key`, the one `extend` lengthens; none for a start.

    Raises:
        ValueError: If now is not timezone-aware.
    """
    found = _boundary(day, now, key)
    return None if found is None else found.current


def resolved(day: Known, now: datetime, state: State) -> State:
    """`state` as it holds with these events: without what was said about a next meeting that is another one now.

    Only ever a view: the next read may bring that meeting back, and with it what was said.
    """
    found = _boundary(day, now, state.id)
    return state if found is None else _resolved(found, state, day.provider)


def _resolved(boundary: _Boundary, state: State, provider: str) -> State:
    """What was promised to one meeting is not promised to another: it moved far, was cancelled or declined.

    The running meeting stays left: the next one is counted down to as always, and with nothing after it, it is over.
    """
    event = boundary.upcoming
    if state.to is None or same_next(event, state, provider):
        return state
    if state.other and boundary.also is not None and same_next(boundary.also, state, provider):
        return state
    if boundary.current is None:
        return state
    left = state.mode is not None or (state.done is not None and state.done.kind in {"joined", "ended"})
    fresh = State(id=state.id, rev=state.rev, muted=state.muted)
    if not left:
        return (
            state
            if state.done is not None or event is None
            else fresh.model_copy(update={"target": None if state.told else state.target})
        )
    if event is None:
        at = state.since or (state.done.at if state.done else 0)
        return fresh.model_copy(update={"done": Done(kind="ended", at=at)})
    return fresh.model_copy(update={"mode": "free", "since": state.since})


def same_next(event: Event | None, state: State, provider: str = "") -> bool:
    """Whether `event` is the next meeting the state's acts were about, give or take `MOVED_FAR`."""
    if event is None or not state.to:
        return event is None and not state.to
    near = abs(int(event.start.timestamp()) - state.to_start) <= MOVED_FAR.total_seconds()
    return near and anchor_of(event, provider) == state.to


def towards(state: State, event: Event | None, provider: str = "") -> State:
    """`state` as said about `event`, the next meeting; about none when nothing follows."""
    name, start = ("", 0) if event is None else (anchor_of(event, provider), int(event.start.timestamp()))
    return state.model_copy(update={"to": name, "to_start": start})


def anchor_of(event: Event, provider: str = "") -> str:
    """The name of a meeting that a new time does not change."""
    return anchor_name(event.id, provider)


def anchor_name(event_id: str, provider: str = "") -> str:
    """`anchor_of` the meeting with this id."""
    return hashlib.sha256(f"{provider}\0{event_id}\0meeting".encode()).hexdigest()[:16]


def anchor(day: Known, now: datetime, key: str) -> tuple[str, int] | None:
    """A name for the boundary `key` that a new start time doesn't change, and its meeting's start in epoch seconds.

    Raises:
        ValueError: If now is not timezone-aware.
    """
    found = _boundary(day, now, key)
    own = found and (found.current or found.upcoming)
    if not found or not own:
        return None
    identity = f"{day.provider}\0{own.id}\0{'end' if found.current else 'start'}"
    return hashlib.sha256(identity.encode()).hexdigest()[:16], int(own.start.timestamp())


def _boundary(day: Known, now: datetime, key: str) -> _Boundary | None:
    if now.tzinfo is None or now.utcoffset() is None:
        msg = "now must have a timezone"
        raise ValueError(msg)
    found = (b for b in _all_boundaries(day, now.astimezone(UTC)) if b.key == key)
    return next(found, None)


def stage(item: Object, now: datetime) -> int:
    """0 to 5 for more than 5, 2, 1 and 0 minutes left, then zero and overdue; minutes round up."""
    minutes = math.ceil((item.target - now.timestamp()) / 60)
    if minutes < 0:
        return 5
    return sum(minutes <= limit for limit in (5, 2, 1, 0))


def _known_answers(events: list[Event], answers: Mapping[str, Given], provider: str) -> list[Event]:
    """The meetings, with the answers given here that still count; one declined here is gone.

    Which ones still count is decided where the calendar's reads are known (`_attention_answers.believe`).
    """
    given = {name: held for name, sent in answers.items() if (held := sent.counts) is not None}
    if not given:
        return meetings(events)
    known = [
        event if held is None else event.model_copy(update={"response": held.answer})
        for event in events
        for held in (given.get(anchor_of(event, provider)),)
    ]
    return meetings(known)


def _follows(first: Event, second: Event) -> bool:
    return first.start < second.start <= first.end + FOLLOW_GAP


def _firm(event: Event) -> int:
    """Which of several meetings at one time comes first: accepted or one's own, then maybe, then with others."""
    return {"tentative": 2, "pending": 4}.get(event.response or "", 0) + (not has_others(event))


def _all_boundaries(day: Known, now: datetime) -> list[_Boundary]:
    """The boundaries with what the person already did to them: answers given here, meetings gone to or joined."""
    # One declined just now is still shown as declined for a moment, then it is gone.
    instant = now.timestamp()
    shown = {
        state.to
        for state in day.states
        if state.done is not None and state.done.kind == "declined" and instant < state.done.at + ANSWERED.seconds
    }
    answers = {name: held for name, held in day.answers.items() if name not in shown}
    acted = frozenset(state.id for state in day.states if state.mode is not None or state.done is not None)
    return _boundaries(_known_answers(day.events, answers, day.provider), now, day.provider, acted)


def _boundaries(
    meetings: list[Event], now: datetime, provider: str, acted: frozenset[str] = frozenset()
) -> list[_Boundary]:
    found: list[_Boundary] = []
    # Of meetings that start together one is counted down to; the best of the others is its quiet line.
    first: dict[datetime, Event] = {}
    second: dict[datetime, Event] = {}
    for event in sorted(meetings, key=lambda event: (event.start, _firm(event), event.id)):
        if event.start not in first:
            first[event.start] = event
        else:
            second.setdefault(event.start, event)
    # One not answered, or answered maybe, is nobody's next and has no end: you may not be in it. Going to it, or
    # joining it, puts you in.
    attended = [event for event in meetings if titled(event) or _key(provider, event, "start") in acted]
    # Each meeting hands over to the first that follows it. A later one, at the end of a meeting that had another
    # inside it, is nobody's next: it counts from its own start.
    leading = [
        event
        for event in attended
        if titled(event) and first[event.start] is event and _key(provider, event, "start") not in acted
    ]
    handed = [next((other for other in leading if _follows(event, other)), None) for event in attended]
    for event, after in zip(attended, handed, strict=True):
        if event.start <= now:
            end = event.end if after is None else min(event.end, after.start)
            asked = next((other for other in meetings if not titled(other) and _follows(event, other)), None)
            also = asked if after is None else second.get(after.start)
            found.append(_Boundary(_key(provider, event, "end"), event, after, end.astimezone(UTC), also))
    found += [
        _Boundary(_key(provider, event, "start"), None, event, start.astimezone(UTC), second.get(start))
        for start, event in first.items()
        if not any(event is other for other in handed)
    ]
    return found


def _open(boundaries: list[_Boundary], known: dict[str, State]) -> list[_Boundary]:
    """Without the meetings that count as over: once you go to, join or wait for a start, no earlier end calls again."""
    settled: list[_Boundary] = []
    for boundary in boundaries:
        held = known.get(boundary.key)
        if held is None or boundary.upcoming is None:
            continue
        if held.mode is not None or (held.done is not None and held.done.kind == "joined"):
            settled.append(boundary)

    def over(boundary: _Boundary) -> bool:
        current = boundary.current
        return current is not None and any(
            other is not boundary
            and other.upcoming is not None
            and current.start < other.upcoming.start
            and (boundary.upcoming is other.upcoming or boundary.target <= other.upcoming.start)
            for other in settled
        )

    return [boundary for boundary in boundaries if not over(boundary)]


def _key(provider: str, event: Event, kind: str) -> str:
    identity = f"{provider}\0{event.id}\0{event.start.astimezone(UTC).isoformat()}\0{kind}"
    return hashlib.sha256(identity.encode()).hexdigest()[:16]


def _mode(boundary: _Boundary, state: State | None, now: datetime) -> Mode:
    if boundary.current is None:
        # `onmyway` before a meeting: on the way to it, no longer counted down.
        return "going" if state is not None and state.mode == "going" else "free"
    if boundary.upcoming is None:
        return "meet-none"
    if state is not None and state.mode is not None:
        return state.mode
    end = boundary.target if state is None or state.target is None else datetime.fromtimestamp(state.target, UTC)
    # Over, and the next one has not started: free until then.
    return "free" if now >= end and end < boundary.upcoming.start else "meet-follow"


def _lasts(boundary: _Boundary, state: State | None, now: datetime) -> timedelta:
    """How long after its target an object stays: a block of one's own goes soon, but never before Join closes."""
    upcoming, mode = boundary.upcoming, _mode(boundary, state, now)
    if state is not None and state.done is not None:
        return LINGER
    if mode == "going":
        late = 0 if state is None or state.since is None else state.since - _target(boundary, state, now).timestamp()
        return WAY + timedelta(seconds=max(0, late))
    if mode != "free":
        return LINGER
    if upcoming is not None and upcoming.response in {"pending", "tentative"}:
        return MISSED
    if has_others(upcoming):
        return LINGER
    return JOIN_CLOSES if upcoming is not None and link_of(upcoming) is not None else ALONE


def _target(boundary: _Boundary, state: State | None, now: datetime) -> datetime:
    given = None if state is None or state.target is None else datetime.fromtimestamp(state.target, UTC)
    if boundary.upcoming is not None and _mode(boundary, state, now) in {"free", "going"}:
        start = boundary.upcoming.start.astimezone(UTC)
        return given if given is not None and given > start else start
    return given or boundary.target


def _object(  # noqa: PLR0913, PLR0917 - the boundary, its state and what the object shows
    boundary: _Boundary, state: State | None, target: datetime, now: datetime, speaker: Speaker, where: _Where
) -> Object:
    held = state or State(id=boundary.key)
    mode = _mode(boundary, state, now)
    current = boundary.current if mode in {"meet-none", "meet-follow"} else None
    upcoming, also = boundary.upcoming, boundary.also
    if held.other and also is not None:
        upcoming, also = also, None
    done = held.done
    answer = None if upcoming is None or upcoming.response == "declined" else upcoming.response
    loud = level(upcoming, others=has_others(upcoming), running=current is not None)
    if done is None and mode == "free" and now >= target + MISSED and answer not in {"tentative", "pending"}:
        done = Done(kind="missed", at=int((target + MISSED).timestamp()))
    then = level(upcoming, others=has_others(upcoming), running=False)
    gap = mode == "meet-follow" and upcoming is not None and target < upcoming.start
    alone = mode == "free" and boundary.current is not None and held.mode is None and done is None
    row = [] if done else row_for(mode, upcoming, announced=held.announced)
    return Object(
        id=boundary.key,
        rev=held.rev,
        mode=mode,
        target=int(target.timestamp()),
        next_start=None if upcoming is None else int(upcoming.start.timestamp()),
        current=None if current is None else Current(title=title_of(current)),
        next=None if upcoming is None else _next(upcoming, where),
        speaker=speaker,
        told=held.told,
        muted=held.muted,
        skip=held.skip,
        quiet=loud == "silent",
        done=done,
        can=permitted(row) if row else [],
        level=loud,
        answer=answer,
        organizer=_asks(upcoming) if answer == "pending" else None,
        choices=row,
        also=None if also is None or done else _also(also, where),
        follows=gap,
        level_after=then if current is not None and upcoming is not None and then != loud else None,
        ended_at=int(_ended(boundary, held).timestamp()) if alone else None,
    )


def _ended(boundary: _Boundary, state: State) -> datetime:
    return boundary.target if state.target is None or state.told else datetime.fromtimestamp(state.target, UTC)


def for_apps(item: Object) -> Object:
    """`item` as every app is told it: a gap before the next meeting is no reason to be called late (see `follows`)."""
    return item.model_copy(update={"mode": "meet-none"}) if item.follows else item


def row_for(mode: Mode, upcoming: Event | None, *, can: Can | None = None, announced: bool = False) -> list[Choice]:
    """The row of acts for `mode` and the next meeting; see `_attention_choices`."""
    return choices(
        mode,
        upcoming,
        link=upcoming is not None and link_of(upcoming) is not None,
        others=has_others(upcoming),
        can=can,
        announced=announced,
    )


def start_key(event: Event, provider: str = "") -> str:
    """The name of one meeting's start, by which an answer given here finds it again."""
    return _key(provider, event, "start")


def beside(day: Known, now: datetime, key: str) -> Event | None:
    """The other meeting at the same time, or the one not settled after the running one, of the boundary `key`."""
    found = _boundary(day, now, key)
    return None if found is None else found.also


def _asks(event: Event | None) -> str | None:
    """Who sent the invitation, by display name; never an address."""
    name = line((event.organizer.name if event and event.organizer else None) or "")
    return name if name and "@" not in name else None


def _also(event: Event, where: _Where) -> Also:
    return Also(
        title=title_of(event),
        start=int(event.start.timestamp()),
        where=where.of(event),
        join=link_of(event),
        unanswered=unanswered(event),
        maybe=event.response == "tentative",
    )


def _next(event: Event, where: _Where) -> Next:
    return Next(
        title=title_of(event),
        place=line(event.location or "") or None,
        where=where.of(event),
        join=link_of(event),
        address=street_address(event.location),
    )


def _select(objects: list[Object], now: datetime) -> Object | None:
    """Live before done; then an open Join, a target within `TAKEOVER`, the latest overdue one, or the earliest ahead.

    A live object whose target lies before a finished one's is over: an old end never returns after a later start. An
    overdue start that offers Join keeps it for `JOIN_CLOSES` even when a nearby target would replace it. A silent one
    (an unanswered invitation, a block of one's own) and one you said maybe to never take the place of one that counts.
    """
    closed = max((item.target for item in objects if item.done is not None), default=None)
    live = [item for item in objects if item.done is None and (closed is None or item.target >= closed)]
    if not live:
        return max(objects, key=lambda item: (item.target, item.id), default=None)
    instant = now.timestamp()
    live = [item for item in live if item.level == "full"] or [item for item in live if not item.quiet] or live
    ahead = sorted((item for item in live if item.target >= instant), key=lambda item: (item.target, item.id))
    overdue = sorted((item for item in live if item.target < instant), key=lambda item: (item.target, item.id))
    joining = [
        item
        for item in overdue
        if item.mode in {"free", "going"} and "join" in item.can and instant < item.target + JOIN_CLOSES.total_seconds()
    ]
    if joining:
        return joining[-1]
    if ahead and (not overdue or ahead[0].target - instant <= TAKEOVER.total_seconds()):
        return ahead[0]
    return overdue[-1]


__all__ = [
    "HATS",
    "MOVED_FAR",
    "UNKNOWN",
    "Also",
    "Asked",
    "AttentionAnswer",
    "AttentionRead",
    "CalendarEvents",
    "CountdownAlert",
    "Current",
    "Done",
    "Given",
    "Known",
    "Next",
    "Object",
    "Running",
    "Speaker",
    "State",
    "Unread",
    "anchor",
    "anchor_name",
    "anchor_of",
    "asked",
    "beside",
    "coming",
    "ending",
    "for_apps",
    "plan",
    "resolved",
    "row_for",
    "running",
    "same_next",
    "speaker_of",
    "stage",
    "start_key",
    "towards",
    "unsettled",
    "upcoming",
]
