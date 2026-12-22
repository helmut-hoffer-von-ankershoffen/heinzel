"""Pure planning of the meeting countdown object; no provider access, storage or clock reads occur here.

hz owns one object per boundary (a meeting end or the next start) with absolute epoch seconds. Clients draw lines,
colour and sound from it with their own clock.
"""

import hashlib
import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from heinzel.services.core._attention_choices import Act, Can, Choice, Level, Mode, choices, level, permitted
from heinzel.services.core._meeting_place import meeting_place, near_places, street_address
from heinzel.spec._calendar import Event
from heinzel.spec._org import CalendarSpeaker
from heinzel.spec._text import clean_text

HORIZON = timedelta(minutes=10)  # an untouched object appears this long before its target
LINGER = timedelta(minutes=15)  # and is gone this long after it
ANSWERED = timedelta(seconds=30)  # a joined, declined or ended one is gone this soon; a missed one stays to be seen
FOLLOW_GAP = timedelta(minutes=15)  # a start this soon after an end follows it; nobody is late before that start
TAKEOVER = timedelta(minutes=5)  # an upcoming target this close replaces an overdue one
MISSED = timedelta(minutes=5)
WAY = timedelta(minutes=5)  # on the way, the object is gone this long after the start
JOIN_CLOSES = timedelta(minutes=2)  # and stays offered at least this long after it, whoever else is invited
ALONE = timedelta(minutes=1)  # a block without other people or a link is gone this long after its start: nobody waits
TEXT_LIMIT = 120
ALERT_OFFSETS = (-5, -2, -1, 0, 2)  # minutes from the target at which a step alerts, as the apps schedule them
SHORT_TITLE = 40  # a title as a line shows it

DoneKind = Literal["joined", "declined", "ended", "missed"]


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Current(_Record):
    title: str = Field(description="The running meeting's title.")


class Running(_Record):
    """A meeting and its span, for the time left in it or until it beside the Mac's menu bar icon."""

    title: str = Field(description="Its title.")
    start: int = Field(description="When it began, in epoch seconds.")
    end: int = Field(description="When it ends, in epoch seconds.")
    where: str | None = Field(
        default=None,
        description='Where it is as one short line (the room nearest you, "+N" for other rooms, or the video '
        "service when it has no room); null when the calendar says neither.",
    )


COUNTED_KINDS = frozenset({"default", "from_gmail"})
"""Event kinds that are meetings; focus time, out of office, working location, tasks and birthdays are not."""

DAY = timedelta(days=1)
"""An entry this long or longer is a day block (time off, a hackathon week), never a meeting."""


class Next(_Record):
    title: str = Field(description="The next meeting's title.")
    place: str | None = Field(default=None, description="Where it is, if the calendar says.")
    where: str | None = Field(
        default=None,
        description='`place` as one short line to show (the room nearest you, "+N" for other rooms, or the video '
        "service when it has no room); `place` stays the full text for a tooltip. Null when neither is known.",
    )
    join: str | None = Field(default=None, description="Its https video link, if any.")
    address: str | None = Field(
        default=None,
        description="`place` when it is somewhere to travel to, for directions; null for a link, a video service or "
        "booked rooms.",
    )


class Also(_Record):
    """One more meeting at the same time, or an unanswered invitation after the running one: one quiet line."""

    title: str = Field(description="Its title.")
    start: int = Field(description="When it starts, in epoch seconds.")
    where: str | None = Field(default=None, description="Where it is as one short line; null when unknown.")
    join: str | None = Field(default=None, description="Its https video link, if any.")
    unanswered: bool = Field(default=False, description="Whether you have not answered its invitation.")


class Speaker(_Record):
    name: str = Field(default="Heinzel", description="Who speaks the countdown's lines.")
    hat: str = Field(default="#0f766e", description="The speaker's hat colour.")
    session: str | None = Field(
        default=None, description="The speaking Heinzel's session id, so clients draw its own look; null if unknown."
    )


HATS = {
    "red": "#E8572A",
    "rust": "#B5532F",
    "ochre": "#B7841C",
    "green": "#43A047",
    "teal": "#1F9488",
    "blue": "#1E88E5",
    "purple": "#8E5BD8",
    "slate": "#64748B",
}
"""The hat names and their colours, as `web/src/components/heinzel.ts` draws them."""


def speaker_of(found: CalendarSpeaker | None) -> Speaker | None:
    """The countdown's speaker for the Heinzel that keeps the calendar; None keeps the generic one."""
    if found is None:
        return None
    return Speaker(name=found.name, hat=HATS.get(found.hat or "", HATS["red"]), session=found.session)


class Done(_Record):
    kind: DoneKind = Field(description="How the object ended.")
    at: int = Field(description="When, in epoch seconds.")


class State(_Record):
    """What a person's actions left on the object `id`; a record for another object is ignored."""

    id: str
    rev: int = 0
    mode: Literal["free", "going"] | None = None  # set by `ended` before a next meeting, `gonext` and `onmyway`
    target: int | None = None
    muted: bool = False
    skip: bool = False
    told: bool = False
    done: Done | None = None
    since: int | None = None  # when you set out, in epoch seconds
    announced: bool = False  # the next meeting was told that you are coming
    answer: Literal["accepted", "tentative", "declined"] | None = None  # answered here; the calendar says so later
    about: str | None = None  # the meeting that answer is for: the key of its start
    other: bool = False  # joined the other meeting at the same time, the object's `also`


class Object(_Record):
    """The countdown object exactly as the read route serves it."""

    id: str = Field(description="A digest naming this boundary, never the provider's event id.")
    rev: int = Field(description="Raised by every action and calendar change.")
    mode: Mode = Field(
        description="The situation: free, in a meeting with or without a next one, or going to the next."
    )
    target: int = Field(description="What the clock counts to, in epoch seconds.")
    next_start: int | None = Field(description="When the next meeting starts, in epoch seconds.")
    current: Current | None = Field(description="The running meeting, if any.")
    next: Next | None = Field(description="The next meeting, if any.")
    speaker: Speaker = Field(description="Who speaks the lines.")
    told: bool = Field(description="Whether others were told of a new time.")
    muted: bool = Field(description="Whether sounds are off for this object.")
    skip: bool = Field(description="Whether this object shows no window and makes no sound.")
    quiet: bool = Field(
        description="Whether nobody waits: an unanswered invitation or a block of one's own. Small, without sound."
    )
    done: Done | None = Field(description="How it ended; null while it counts.")
    can: list[Act] = Field(
        description="The actions a request may name now. An app that knows `choices` draws those instead."
    )
    level: Level | None = Field(
        default=None,
        description="How loud the display is: full, soft (you said maybe: never the middle, one soft step at the "
        "start) or silent (not answered, or your own block).",
    )
    answer: Literal["accepted", "tentative", "pending"] | None = Field(
        default=None, description="Your answer to the next meeting; null for your own or when unknown."
    )
    organizer: str | None = Field(default=None, description="Who asks, while the invitation is unanswered.")
    choices: list[Choice] = Field(
        default_factory=list[Choice],
        description="The row to draw, in order: hz decides which acts, their order and the one filled button.",
    )
    also: Also | None = Field(
        default=None,
        description="Another meeting at the same time, or an unanswered invitation after the running meeting.",
    )


class AttentionRead(BaseModel):
    """What the countdown's read route serves."""

    v: Literal[1] = Field(default=1, description="The body's version.")
    object: Object | None = Field(default=None, description="The countdown now; null if there is none.")
    running: Running | None = Field(
        default=None, description="The meeting running now, the one that ends first; null between meetings."
    )
    coming: Running | None = Field(
        default=None, description="The meeting that starts next within the read window; null if none does."
    )


class CountdownAlert(_Record):
    """One step's alert as a push: the line and sound the iPhone's own scheduled notification has."""

    object: str = Field(description="The countdown object it belongs to.")
    offset: int = Field(description="Minutes from the target.")
    due: int = Field(description="When it alerts, in epoch seconds.")
    title: str = Field(description="Who speaks the line.")
    body: str = Field(description="The line.")
    sound: Literal["standard", "tap"] = Field(description="A sound, or `tap`: the phone only vibrates.")


class AttentionAnswer(BaseModel):
    """The HTTP status and body that answer one action."""

    status: int = Field(description="The HTTP status.")
    body: dict[str, JsonValue] = Field(description="The JSON body.")


class CalendarEvents(BaseModel):
    """The events around now from the connected calendar; `provider` is None while none is connected."""

    provider: str | None = Field(default=None, description="The calendar adapter read; null while none is connected.")
    events: list[Event] = Field(default_factory=list[Event], description="The events around now.")
    home: str | None = Field(
        default=None,
        description="Your IANA time zone, whose city places a meeting's room on a day without a working "
        "location; null when not set.",
    )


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
    for boundary in _open(_all_boundaries(events, instant, provider, records), known):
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


@dataclass(frozen=True)
class _Where:
    """What places a meeting's location line: the events (for the day's working location) and the home zone."""

    events: list[Event]
    home: str | None

    def of(self, event: Event) -> str | None:
        return meeting_place(event, near_places(self.events, event.start, self.home))


def _running(event: Event, where: _Where) -> Running:
    return Running(
        title=_title(event),
        start=int(event.start.timestamp()),
        end=int(event.end.timestamp()),
        where=where.of(event),
    )


def _aware(now: datetime) -> None:
    if now.tzinfo is None or now.utcoffset() is None:
        msg = "now must have a timezone"
        raise ValueError(msg)


def upcoming(
    events: list[Event], now: datetime, key: str, *, provider: str = "", states: Iterable[State] = ()
) -> Event | None:
    """The meeting that follows the boundary `key` at an aware instant: the one late, decline and extend concern.

    Raises:
        ValueError: If now is not timezone-aware.
    """
    found = _boundary(events, now, key, provider, states)
    return None if found is None else found.upcoming


def ending(events: list[Event], now: datetime, key: str, *, provider: str = "") -> Event | None:
    """The running meeting whose end is the boundary `key`, the one `extend` lengthens; none for a start.

    Raises:
        ValueError: If now is not timezone-aware.
    """
    found = _boundary(events, now, key, provider)
    return None if found is None else found.current


def meetings(events: list[Event]) -> list[Event]:
    """The events that count as meetings, by start: no all-day, declined or cancelled ones, no focus time or tasks."""
    return _meetings(events)


def anchor(
    events: list[Event], now: datetime, key: str, *, provider: str = "", states: Iterable[State] = ()
) -> tuple[str, int] | None:
    """A name for the boundary `key` that a new start time doesn't change, and its meeting's start in epoch seconds.

    Raises:
        ValueError: If now is not timezone-aware.
    """
    found = _boundary(events, now, key, provider, states)
    own = found and (found.current or found.upcoming)
    if not found or not own:
        return None
    identity = f"{provider}\0{own.id}\0{'end' if found.current else 'start'}"
    return hashlib.sha256(identity.encode()).hexdigest()[:16], int(own.start.timestamp())


def _boundary(
    events: list[Event], now: datetime, key: str, provider: str, states: Iterable[State] = ()
) -> _Boundary | None:
    if now.tzinfo is None or now.utcoffset() is None:
        msg = "now must have a timezone"
        raise ValueError(msg)
    found = (b for b in _all_boundaries(events, now.astimezone(UTC), provider, list(states)) if b.key == key)
    return next(found, None)


def stage(item: Object, now: datetime) -> int:
    """0 to 5 for more than 5, 2, 1 and 0 minutes left, then zero and overdue; minutes round up."""
    minutes = math.ceil((item.target - now.timestamp()) / 60)
    if minutes < 0:
        return 5
    return sum(minutes <= limit for limit in (5, 2, 1, 0))


def alerts(item: Object) -> list[CountdownAlert]:
    """The alerting steps of `item`, as `AttentionNotifications.plan` and `AttentionPresentation` of the apps have them.

    None for a muted, skipped, quiet or finished object, or once you are going.
    With nothing after the meeting only its end alerts; before a meeting you said maybe to, only its start, softly.
    A meeting that ends before the next one starts has no late step: nobody is late yet.
    """
    if (
        item.done is not None
        or item.skip
        or item.muted
        or item.quiet
        or item.mode not in {"free", "meet-none", "meet-follow"}
    ):
        return []
    # Nothing after the meeting: only its end is worth a push.
    offsets: tuple[int, ...] = (0,) if item.mode == "meet-none" or item.level == "soft" else ALERT_OFFSETS
    if _gap(item):
        offsets = tuple(offset for offset in offsets if offset <= 0)
    return [
        CountdownAlert(
            object=item.id,
            offset=offset,
            due=item.target + offset * 60,
            title=item.speaker.name,
            body=_spoken(item, offset),
            sound=_sound(item, offset),
        )
        for offset in offsets
    ]


def _sound(item: Object, offset: int) -> Literal["standard", "tap"]:
    """00:00 of a meeting that ends rings; the free 00:00 and the other follow-up steps tap as before."""
    if item.level == "soft":
        return "tap"
    if item.mode == "free":
        return "tap" if offset == 0 else "standard"
    return "standard" if offset == 0 else "tap"


def _gap(item: Object) -> int:
    """Whole minutes between the running meeting's end and the next start, rounded up; 0 when they touch."""
    if item.mode != "meet-follow" or item.next_start is None:
        return 0
    return max(0, math.ceil((item.next_start - item.target) / 60))


def _short(title: str | None) -> str:
    text = "(no title)" if title is None else title
    return text if len(text) <= SHORT_TITLE else text[: SHORT_TITLE - 1].strip() + "…"


def _spoken(item: Object, offset: int) -> str:
    """The line of the free or follow-up countdown at an alerting step (`-offset` minutes left)."""
    if item.mode == "meet-none":
        return "Time is up."
    if item.mode == "meet-follow" and item.level == "soft":
        return f"Time is up. {_short(item.next.title if item.next else None)} is next, you said maybe."
    current = _short(item.current.title if item.current else None)
    following_title = _short(item.next.title if item.next else None)
    if item.mode == "free":
        if item.level == "soft":
            return f"{following_title} starts now. You said maybe."
        return {
            -5: f"{following_title} in 5 minutes.",
            -2: "2 minutes. Time to get up.",
            -1: "One minute. They are waiting.",
            0: "Now.",
            2: "2 min late.",
        }[offset]
    gap = _gap(item)
    up = "Time is up. They expect you now." if item.told else f"{following_title} now. {current} is over time."
    if gap:
        up = f"Time is up. {following_title} in {gap} minute{'' if gap == 1 else 's'}."
    return {
        -5: f"5 minutes left here. {following_title} is next.",
        -2: f"2 minutes, then {following_title}.",
        -1: f"One minute, then {following_title}.",
        0: up,
        2: f"2 min late for {following_title}.",
    }[offset]


def is_meeting(event: Event) -> bool:
    """Whether an event is a meeting the countdown, the agenda and the meeting cards count.

    Not an all-day entry or one that lasts a whole day or longer (a 00:00 to 00:00 block), not a kind that is no
    meeting, not cancelled or declined, not shown as free, and not someone else's entry the user isn't invited to (an
    organizer who is not the user, and no answer of the user's: a colleague's shared calendar or a synced block).
    """
    span = event.end - event.start
    foreign = event.response is None and not event.organized_by_user and event.organizer is not None
    return (
        not event.all_day
        and event.kind in COUNTED_KINDS
        and event.status.casefold() not in {"cancelled", "canceled"}
        and event.response != "declined"
        and not event.free
        and not foreign
        and timedelta(0) < span < DAY
    )


def titled(event: Event) -> bool:
    """Whether an event may be the Mac menu bar title's meeting: a meeting the user said yes to or holds himself.

    `is_meeting`, and neither tentative nor still unanswered.
    """
    return is_meeting(event) and event.response not in {"tentative", "pending"}


def _meetings(events: list[Event]) -> list[Event]:
    return sorted((event for event in events if is_meeting(event)), key=lambda event: (event.start, event.id))


def _known_answers(events: list[Event], records: list[State], provider: str) -> list[Event]:
    """The meetings, with the answers given here that the calendar may not say yet; one declined here is gone."""
    given = {record.about: record.answer for record in records if record.answer is not None and record.about}
    if not given:
        return _meetings(events)
    known = [
        event if answer is None else event.model_copy(update={"response": answer})
        for event in events
        for answer in (given.get(_key(provider, event, "start")),)
    ]
    return _meetings(known)


def _follows(first: Event, second: Event) -> bool:
    return first.start < second.start <= first.end + FOLLOW_GAP


def _firm(event: Event) -> int:
    """Which of several meetings at one time comes first: accepted or one's own, then maybe, then with others."""
    return {"tentative": 2, "pending": 4}.get(event.response or "", 0) + (not _has_others(event))


def _all_boundaries(events: list[Event], now: datetime, provider: str, states: list[State]) -> list[_Boundary]:
    """The boundaries with what the person already did to them: answers given here, meetings gone to or joined."""
    acted = frozenset(state.id for state in states if state.mode is not None or state.done is not None)
    return _boundaries(_known_answers(events, states, provider), now, provider, acted)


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
    # An unanswered invitation is nobody's next and has no end: you may not be in it.
    attended = [event for event in meetings if not _unanswered(event)]
    # Each meeting hands over to the first that follows it. A later one, at the end of a meeting that had another
    # inside it, is nobody's next: it counts from its own start.
    leading = [
        event for event in attended if first[event.start] is event and _key(provider, event, "start") not in acted
    ]
    handed = [next((other for other in leading if _follows(event, other)), None) for event in attended]
    for event, after in zip(attended, handed, strict=True):
        if event.start <= now:
            end = event.end if after is None else min(event.end, after.start)
            asked = next((other for other in meetings if _unanswered(other) and _follows(event, other)), None)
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
    if _has_others(upcoming):
        return LINGER
    return JOIN_CLOSES if upcoming is not None and _link(upcoming) is not None else ALONE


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
    loud = level(upcoming, others=_has_others(upcoming), running=current is not None)
    if done is None and mode == "free" and now >= target + MISSED and answer not in {"tentative", "pending"}:
        done = Done(kind="missed", at=int((target + MISSED).timestamp()))
    row = [] if done else row_for(mode, upcoming, announced=held.announced)
    return Object(
        id=boundary.key,
        rev=held.rev,
        mode=mode,
        target=int(target.timestamp()),
        next_start=None if upcoming is None else int(upcoming.start.timestamp()),
        current=None if current is None else Current(title=_title(current)),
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
    )


def row_for(mode: Mode, upcoming: Event | None, *, can: Can | None = None, announced: bool = False) -> list[Choice]:
    """The row of acts for `mode` and the next meeting; see `_attention_choices`."""
    return choices(
        mode,
        upcoming,
        link=upcoming is not None and _link(upcoming) is not None,
        others=_has_others(upcoming),
        can=can,
        announced=announced,
    )


def start_key(event: Event, provider: str = "") -> str:
    """The name of one meeting's start, by which an answer given here finds it again."""
    return _key(provider, event, "start")


def _asks(event: Event | None) -> str | None:
    """Who sent the invitation, by display name; never an address."""
    name = _line((event.organizer.name if event and event.organizer else None) or "")
    return name if name and "@" not in name else None


def _also(event: Event, where: _Where) -> Also:
    return Also(
        title=_title(event),
        start=int(event.start.timestamp()),
        where=where.of(event),
        join=_link(event),
        unanswered=_unanswered(event),
    )


def _unanswered(event: Event | None) -> bool:
    return event is not None and event.response == "pending"


def _has_others(event: Event | None) -> bool:
    """Whether someone besides the user takes part: an organizer who is not the user, or another attendee.

    A connector may list the organizer apart from the attendees (Google does when the organizer is no guest), so an
    invitation whose only listed guest is the user still has its organizer waiting. `response` is set exactly when
    the user is one of the attendees.
    """
    if event is None:
        return False
    if event.organizer is not None and not event.organized_by_user:
        return True
    return len(event.attendees) > (event.response is not None)


def _line(text: str) -> str:
    return " ".join(clean_text(text).split())[:TEXT_LIMIT]


def _title(event: Event) -> str:
    return _line(event.title) or "(no title)"


def _link(event: Event) -> str | None:
    url = event.conference_url
    return url if url and url.startswith("https://") else None


def _next(event: Event, where: _Where) -> Next:
    return Next(
        title=_title(event),
        place=_line(event.location or "") or None,
        where=where.of(event),
        join=_link(event),
        address=street_address(event.location),
    )


def _select(objects: list[Object], now: datetime) -> Object | None:
    """Live before done; then an open Join, a target within `TAKEOVER`, the latest overdue one, or the earliest ahead.

    A live object whose target lies before a finished one's is over: an old end never returns after a later start. An
    overdue start that offers Join keeps it for `JOIN_CLOSES` even when a nearby target would replace it. A silent one
    (an unanswered invitation, a block of one's own) never takes the place of one that counts.
    """
    closed = max((item.target for item in objects if item.done is not None), default=None)
    live = [item for item in objects if item.done is None and (closed is None or item.target >= closed)]
    if not live:
        return max(objects, key=lambda item: (item.target, item.id), default=None)
    instant = now.timestamp()
    live = [item for item in live if not item.quiet] or live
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
