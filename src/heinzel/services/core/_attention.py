"""Pure planning of the meeting countdown object; no provider access, storage or clock reads occur here.

hz owns one object per boundary (a meeting end or the next start) with absolute epoch seconds. Clients draw lines,
colour and sound from it with their own clock.
"""

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

from heinzel.services.core._attention_choices import Can, Choice, Level, Mode, Way, choices, level, permitted
from heinzel.services.core._attention_models import (
    HATS,
    UNKNOWN,
    Also,
    Asked,
    AttentionAnswer,
    AttentionRead,
    Blind,
    CalendarEvents,
    Changed,
    CountdownAlert,
    Current,
    Done,
    Given,
    Next,
    Object,
    Running,
    Saved,
    Speaker,
    State,
    Unread,
    speaker_of,
)
from heinzel.services.core._attention_moments import Boundary, Seen, still_open
from heinzel.services.core._attention_moments import boundaries as moments
from heinzel.services.core._attention_next import BREAK, After, horizon, lead, prices, what_follows
from heinzel.services.core._attention_overlap import (
    MOVED_FAR,
    Day,
    Overlap,
    Picked,
    chain,
    once,
    out_of_office,
    overlaps,
    set_aside,
    undecided,
    unfinished,
)
from heinzel.services.core._meeting_events import (
    has_others,
    is_meeting,
    line,
    link_of,
    meetings,
    people,
    title_of,
    titled,
    unanswered,
)
from heinzel.services.core._meeting_names import anchor_name, anchor_of, end_key, moment_anchor, start_key
from heinzel.services.core._meeting_place import meeting_place, near_places, street_address
from heinzel.spec._calendar import Event

HORIZON = timedelta(minutes=10)  # an untouched object appears this long before its target
NEAR = timedelta(hours=1)  # what the person did to it is shown this long before, not days ahead
LINGER = timedelta(minutes=15)  # and is gone this long after it
ANSWERED = timedelta(seconds=30)  # a joined, declined or ended one is gone this soon; a missed one stays to be seen
TAKEOVER = timedelta(minutes=5)  # an upcoming target this close replaces an overdue one
MISSED = timedelta(minutes=5)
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
    picks: Mapping[str, Picked] = field(default_factory=dict[str, Picked])
    """Which of several meetings at once the person goes to."""
    complete: bool = True
    me: str = ""
    home: str | None = None


def plan(  # noqa: PLR0913 - the events, the instant, the state and what places and voices the object
    events: list[Event],
    now: datetime,
    state: State | Iterable[State] | None = None,
    *,
    provider: str = "",
    speaker: Speaker | None = None,
    home: str | None = None,
    answers: Mapping[str, Given] | None = None,
    picks: Mapping[str, Picked] | None = None,
) -> Object | None:
    """`plan_day` of these parts."""
    records = [state] if isinstance(state, State) else list(state or ())
    day = Known(events, provider, records, answers or {}, picks or {}, home=home)
    return plan_day(day, now, speaker)


def plan_day(day: Known, now: datetime, speaker: Speaker | None = None) -> Object | None:
    """The one countdown object to show at an aware instant, or None.

    Its events must include the meetings that ended within the last `LINGER`. All-day, declined and cancelled events
    count as absent. Each state is for its own object. `home` is the user's IANA time zone, whose city is where they
    are on a day without a working location (see `near_places`).

    Raises:
        ValueError: If now is not timezone-aware.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        msg = "now must have a timezone"
        raise ValueError(msg)
    instant = now.astimezone(UTC)
    known = {record.id: record for record in day.states}
    objects: list[Object] = []
    boundaries = _all_boundaries(day, instant)
    known |= {b.key: _resolved(b, known[b.key], day.provider) for b in boundaries if b.key in known}
    where = _where(day)
    for boundary in still_open(boundaries, known):
        held = known.get(boundary.key)
        target = _target(boundary, held, instant)
        # Between a meeting and the next one the display stays, whatever the time to that start.
        between = boundary.current is not None and _mode(boundary, held, instant) == "free"
        # The way there, found ahead of time, does not open it.
        touched = held is not None and held != State(id=held.id, rev=held.rev, travel=held.travel)
        near = (touched or between) and instant > target - NEAR
        opened = near or instant >= target - _opens(boundary, held)
        if opened and instant < target + _lasts(boundary, held, instant):
            objects.append(_object(boundary, held, target, instant, speaker or Speaker(), where))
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


def coming(events: list[Event], now: datetime, home: str | None = None, provider: str = "") -> Running | None:
    """The real meeting that starts next after an aware instant, by the same rule as `running`, or None.

    Raises:
        ValueError: If now is not timezone-aware.
    """
    _aware(now)
    found = [event for event in events if titled(event) and event.start > now]
    if not found:
        return None
    event = min(found, key=lambda event: (event.start, event.end, event.id))
    way = street_address(event.location)
    named = {"id": start_key(event, provider), "address": way} if way else {}
    return _running(event, _Where(events, home)).model_copy(update=named)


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
    going: list[Event] = field(default_factory=list[Event])
    """The meetings that count, once each, without those set aside."""
    all: list[Event] = field(default_factory=list[Event])
    aside: frozenset[str] = frozenset()
    provider: str = ""

    @property
    def plans(self) -> list[Event]:
        """The meetings that count and what is planned besides them: focus time, time off."""
        return self.going + [event for event in self.events if not is_meeting(event)]

    def of(self, event: Event) -> str | None:
        return meeting_place(event, near_places(self.events, event.start, self.home))


def counted(day: Known) -> list[Event]:
    """The day's meetings, once each, with the answers given here."""
    return once(_known_answers(day.events, day.answers, day.provider))


def aside_of(day: Known) -> frozenset[str]:
    """The names of the meetings the person does not go to, because they chose another one at that time."""
    return set_aside(counted(day), day.picks, day.provider, complete=day.complete)


def going(day: Known) -> list[Event]:
    """The day's entries without the meetings set aside and without second copies."""
    known, aside = counted(day), aside_of(day)
    ids = {event.id for event in known if anchor_of(event, day.provider) not in aside}
    return [event for event in day.events if event.id in ids or not is_meeting(event)]


def _where(day: Known) -> _Where:
    known, aside = counted(day), aside_of(day)
    left = [event for event in known if anchor_of(event, day.provider) not in aside]
    return _Where(day.events, day.home, left, known, aside, day.provider)


def questions(day: Known, now: datetime, can: Callable[[Event], Can] = lambda _: Can()) -> list[Overlap]:
    """The accepted meetings that overlap, group by group, as the question each of them is now."""
    known = _known_answers(day.events, day.answers, day.provider)
    parts = Day(
        events=known,
        picks=dict(day.picks),
        provider=day.provider,
        home=day.home,
        me=day.me,
        complete=day.complete,
    )
    return overlaps(parts, now, where=_Where(day.events, day.home).of, can=can)


def start_of(  # the meeting on its own, whatever else is on
    day: Known, event: Event, now: datetime, speaker: Speaker | None = None
) -> Object:
    """The object of one meeting's start by itself: what is asked or told about one that was set aside."""
    key = start_key(event, day.provider)
    held = next((state for state in day.states if state.id == key), None)
    boundary = Boundary(key, None, event, event.start.astimezone(UTC))
    instant = now.astimezone(UTC)
    return _object(boundary, held, _target(boundary, held, instant), instant, speaker or Speaker(), _where(day))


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


def told_late(day: Known, now: datetime, current: Event) -> list[Event]:
    """The next meeting a longer `current` makes me late for: with others, one I go to, and not begun yet.

    More than one when several begin together and nobody chose.
    """
    later = [e for e in going(day) if titled(e) and has_others(e) and e.id != current.id and e.start > now]
    first = min((event.start for event in later), default=None)
    return sorted((event for event in later if event.start == first), key=lambda event: event.id)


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


def _resolved(boundary: Boundary, state: State, provider: str) -> State:
    """What was promised to one meeting is not promised to another: it moved far, was cancelled or declined.

    The running meeting stays left: the next one is counted down to as always, and with nothing after it, it is over.
    """
    event = boundary.upcoming
    if state.to in boundary.left:
        # Stepped out for a short meeting that is over: the longer one's own end counts again.
        return State(id=state.id, rev=state.rev, muted=state.muted)
    joined_other = state.other and boundary.also is not None and same_next(boundary.also, state, provider)
    if state.to is None or same_next(event, state, provider) or joined_other or boundary.current is None:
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


def anchor(day: Known, now: datetime, key: str) -> tuple[str, int] | None:
    """A name for the boundary `key` that a new start time doesn't change, and its meeting's start in epoch seconds.

    Raises:
        ValueError: If now is not timezone-aware.
    """
    found = _boundary(day, now, key)
    own = found and (found.current or found.upcoming)
    if not found or not own:
        return None
    return moment_anchor(own, day.provider, "end" if found.current else "start"), int(own.start.timestamp())


def _boundary(day: Known, now: datetime, key: str) -> Boundary | None:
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


def _all_boundaries(day: Known, now: datetime) -> list[Boundary]:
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
    started = {state.focus for state in day.states if state.focus}
    focus = [
        Boundary(name, event, None, event.end.astimezone(UTC))
        for event in day.events
        if started and event.kind == "focus_time" and (name := end_key(event, day.provider)) in started
    ]
    known = once(_known_answers(day.events, answers, day.provider))
    aside = set_aside(known, day.picks, day.provider, complete=day.complete)
    return moments(known, now, Seen(day.provider, day.me, acted, aside)) + focus


def _opens(boundary: Boundary, state: State | None) -> timedelta:
    """How long before its target an untouched object appears: a short meeting's end later, a long way sooner."""
    if boundary.current is not None:
        # Focus time you started is not counted down: one soft line at its end.
        return timedelta(0) if _kind(boundary.current) == "focus" else horizon(boundary.current) or HORIZON
    way = lead(boundary.upcoming, None if state is None else state.travel) if boundary.upcoming else 0
    return max(HORIZON, timedelta(minutes=way))


def _mode(boundary: Boundary, state: State | None, now: datetime) -> Mode:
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


def _lasts(boundary: Boundary, state: State | None, now: datetime) -> timedelta:
    """How long after its target an object stays: a block of one's own goes soon, but never before Join closes."""
    upcoming, mode = boundary.upcoming, _mode(boundary, state, now)
    if state is not None and state.done is not None:
        return LINGER
    if mode == "going":
        late = 0 if state is None or state.since is None else state.since - _target(boundary, state, now).timestamp()
        return WAY + timedelta(seconds=max(0, late))
    if mode != "free":
        return JOIN_CLOSES if boundary.current is not None and _kind(boundary.current) == "focus" else LINGER
    if upcoming is not None and upcoming.response in {"pending", "tentative"}:
        return MISSED
    if has_others(upcoming):
        return LINGER
    return JOIN_CLOSES if upcoming is not None and link_of(upcoming) is not None else ALONE


def _target(boundary: Boundary, state: State | None, now: datetime) -> datetime:
    given = None if state is None or state.target is None else datetime.fromtimestamp(state.target, UTC)
    if boundary.upcoming is not None and _mode(boundary, state, now) in {"free", "going"}:
        start = boundary.upcoming.start.astimezone(UTC)
        return given if given is not None and given > start else start
    return given or boundary.target


def _object(  # noqa: PLR0913, PLR0917 - the boundary, its state and what the object shows
    boundary: Boundary, state: State | None, target: datetime, now: datetime, speaker: Speaker, where: _Where
) -> Object:
    held = state or State(id=boundary.key)
    mode = _mode(boundary, state, now)
    current = boundary.current if mode in {"meet-none", "meet-follow"} else None
    upcoming, also = boundary.upcoming, boundary.also
    if held.other and also is not None:
        upcoming, also = also, None
    done = held.done
    answer = None if upcoming is None or upcoming.response == "declined" else upcoming.response
    go = None if upcoming is None else upcoming.start - timedelta(minutes=lead(upcoming, held.travel))
    pause = held.pause and mode == "free" and go is not None and now < go
    loud = _loud(current, upcoming)
    if done is None and mode == "free" and now >= target + MISSED and answer not in {"tentative", "pending"}:
        done = Done(kind="missed", at=int((target + MISSED).timestamp()))
    then = level(upcoming, others=has_others(upcoming), running=False)
    gap = mode == "meet-follow" and upcoming is not None and target < upcoming.start
    alone = mode == "free" and boundary.current is not None and held.mode is None and done is None
    plain = _after(where, current, now) if current is not None and upcoming is None else None
    either = mode in {"free", "meet-follow"} and undecided(where.all, upcoming, where.aside, where.provider)
    ends = None if current is None else int(current.end.timestamp())
    leaves = mode == "meet-follow" and current is not None and upcoming is not None and upcoming.start < current.end
    way = Way(
        announced=held.announced,
        after=None if plain is None else plain.kind,
        overlaps=leaves and current is not None and _kind(current) == "meeting",
        away=out_of_office(where.events, upcoming),
    )
    fresh = held.saved is not None and now.timestamp() < held.saved.at + ANSWERED.seconds
    room = go is not None and go - max(now, target if mode == "meet-follow" else now) >= BREAK
    way = way.model_copy(update={"time_left": room})
    row = [] if done else row_for(mode, upcoming, way)
    return Object(
        id=boundary.key,
        rev=held.rev,
        mode=mode,
        target=int(target.timestamp()),
        next_start=None if upcoming is None else int(upcoming.start.timestamp()),
        current=None
        if current is None
        else Current(title=title_of(current), kind=_kind(current), private=current.private),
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
        also=None if also is None or done else _also(also, where, either=either),
        follows=gap,
        level_after=then if current is not None and upcoming is not None and then != loud else None,
        ended_at=int(_ended(boundary, held).timestamp()) if alone else None,
        after=plain,
        prices=[] if current is None or done else prices(where.plans, current, upcoming, max(now, target)),
        extended=held.extended,
        go_at=None if go is None else int(go.timestamp()),
        pause=pause,
        nudge=mode == "free" and loud == "silent" and _during(where.going, upcoming),
        saved=held.saved if fresh else None,
        either=row_for(mode, upcoming, way.model_copy(update={"either": True})) if either and row else None,
        runs_until=ends if leaves else None,
        then=None if upcoming is None or done else chain(where.going, upcoming),
        away=way.away,
    )


def _during(going: list[Event], event: Event | None) -> bool:
    """Whether my own block `event` begins while a meeting runs."""
    return (
        event is not None
        and not has_others(event)
        and any(other is not event and has_others(other) and other.start < event.start < other.end for other in going)
    )


def _ended(boundary: Boundary, state: State) -> datetime:
    return boundary.target if state.target is None or state.told else datetime.fromtimestamp(state.target, UTC)


def for_apps(item: Object) -> Object:
    """`item` as every app is told it: a gap before the next meeting is no reason to be called late (see `follows`)."""
    return item.model_copy(update={"mode": "meet-none"}) if item.follows else item


def _loud(current: Event | None, upcoming: Event | None) -> Level:
    """Loud before a meeting and at a meeting's end; the end of a block of my own or of focus time is one soft step."""
    if current is not None and upcoming is None and _kind(current) != "meeting":
        return "soft"
    return level(upcoming, others=has_others(upcoming), running=current is not None)


def _kind(event: Event) -> Literal["meeting", "own", "focus"]:
    if event.kind == "focus_time":
        return "focus"
    return "meeting" if has_others(event) else "own"


def _after(where: _Where, current: Event, now: datetime) -> After:
    """What follows `current`: a longer meeting that is still on, else what the calendar says."""
    still = unfinished(where.all, current)
    if still is None:
        return what_follows(where.plans, current, now, where.home)
    aside = anchor_of(still, where.provider) in where.aside
    return After(
        kind="back" if still.start < current.start and not aside else "still",
        title=title_of(still),
        start=int(still.start.timestamp()),
        end=int(still.end.timestamp()),
        join=link_of(still),
    )


def way_of(item: Object, *, announced: bool) -> Way:
    """What decided the row of `item`, to draw it again with what can be carried out."""
    return Way(
        announced=announced,
        after=None if item.after is None else item.after.kind,
        time_left=any(choice.act == "break" for choice in item.choices),
        overlaps=item.runs_until is not None and item.current is not None and item.current.kind == "meeting",
        away=item.away,
    )


def row_for(mode: Mode, upcoming: Event | None, way: Way | None = None, can: Can | None = None) -> list[Choice]:
    """The row of acts for `mode` and what comes next; see `_attention_choices`."""
    way = (way or Way()).model_copy(
        update={"link": upcoming is not None and link_of(upcoming) is not None, "others": has_others(upcoming)}
    )
    return choices(mode, upcoming, way, can)


def beside(day: Known, now: datetime, key: str) -> Event | None:
    """The other meeting at the same time, or the one not settled after the running one, of the boundary `key`."""
    found = _boundary(day, now, key)
    return None if found is None else found.also


def _asks(event: Event | None) -> str | None:
    """Who sent the invitation, by display name; never an address."""
    name = line((event.organizer.name if event and event.organizer else None) or "")
    return name if name and "@" not in name else None


def _also(event: Event, where: _Where, *, either: bool = False) -> Also:
    return Also(
        id=start_key(event, where.provider),
        title=title_of(event),
        private=event.private,
        start=int(event.start.timestamp()),
        where=where.of(event),
        join=link_of(event),
        unanswered=unanswered(event),
        maybe=event.response == "tentative",
        aside=not either and anchor_of(event, where.provider) in where.aside,
        own=titled(event) and not has_others(event),
    )


def _next(event: Event, where: _Where) -> Next:
    return Next(
        id=start_key(event, where.provider),
        title=title_of(event),
        private=event.private,
        place=line(event.location or "") or None,
        where=where.of(event),
        join=link_of(event),
        address=street_address(event.location),
        people=people(event),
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
    "Blind",
    "CalendarEvents",
    "Changed",
    "CountdownAlert",
    "Current",
    "Done",
    "Given",
    "Known",
    "Next",
    "Object",
    "Running",
    "Saved",
    "Speaker",
    "State",
    "Unread",
    "anchor",
    "anchor_name",
    "anchor_of",
    "aside_of",
    "asked",
    "beside",
    "coming",
    "counted",
    "end_key",
    "ending",
    "for_apps",
    "going",
    "plan",
    "plan_day",
    "questions",
    "resolved",
    "row_for",
    "running",
    "same_next",
    "speaker_of",
    "stage",
    "start_key",
    "start_of",
    "told_late",
    "towards",
    "unsettled",
    "upcoming",
    "way_of",
]
