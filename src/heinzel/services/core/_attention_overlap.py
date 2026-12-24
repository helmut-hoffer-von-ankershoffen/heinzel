"""Several accepted meetings at once: which one the person goes to, and what that means for the others (ADR 0191).

A person can be in one meeting. hz names all that overlap, side by side, and remembers the choice; it never chooses,
never drops an accepted meeting silently, and changes no calendar answer by itself. A choice is about one start:
choosing one of those that begin together sets the others aside, staying in the running one sets aside those that begin
then. A later start is a new question, also inside the chosen meeting.

The choice is a view on the calendar's meetings: once the chosen one is cancelled, declined or moved away, the others
count again at once. Pure, like the countdown's planning.
"""

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import ConfigDict, Field

from heinzel.services.core._attention_choices import Can, Choice
from heinzel.services.core._attention_next import BREAK, is_address
from heinzel.services.core._meeting_events import has_others, link_of, meetings, people, title_of, titled
from heinzel.services.core._meeting_names import anchor_of, start_key
from heinzel.spec._calendar import Event
from heinzel.spec._model import BaseModel

MOVED_FAR = timedelta(minutes=15)
"""A meeting that moved further is another one to the person."""
ASK_NOW = timedelta(minutes=10)
"""Not chosen by then, the pop-up shows them all; and until this long after the start."""
ASK_BEFORE = timedelta(minutes=30)
"""So long before the start it is asked quietly, if the person is in no meeting."""
WORTH_IT = timedelta(minutes=5)
"""Less than this left of a meeting is no reason to join it."""
LONG_RUN = timedelta(hours=2)
"""Meetings without a break for this long are named in the morning."""

Reason = Literal["organise", "required", "smaller"]
Asking = Literal["now", "quiet"]
Role = Literal["organise", "required", "optional"]


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Picked(_Record):
    """That the person goes to one meeting, kept by its name (`anchor_of`)."""

    start: int  # its start then, in epoch seconds
    over: dict[str, int] = Field(default_factory=dict[str, int])  # the ones set aside for it, with their starts then
    settled: frozenset[str] = frozenset()  # those of them nothing more is asked about
    said: float | None = None  # since when it is said that it moved away or was cancelled


class Option(_Record):
    """One of several meetings at the same time."""

    id: str = Field(description="What an act on this meeting names.")
    rev: int = Field(default=0, description="Its revision, which an act names too.")
    title: str = Field(description="Its title.")
    private: bool = Field(
        default=False, description="Whether the calendar marks it private: a window shows no title of it."
    )
    start: int = Field(description="When it starts, in epoch seconds.")
    end: int = Field(description="When it ends, in epoch seconds.")
    where: str | None = Field(default=None, description="Where it is as one short line; null when unknown.")
    join: str | None = Field(default=None, description="Its https video link, if any.")
    role: Role | None = Field(default=None, description="You organise it, are required or optional; null if unknown.")
    people: int = Field(default=0, description="How many others take part, as far as the calendar says.")
    minutes: int = Field(default=0, description="How many minutes of it overlap with another one of these.")
    why: Reason | None = Field(
        default=None, description="Why it stands first: a hint only. Null on the others, or when nothing speaks for it."
    )
    chosen: bool = Field(default=False, description="Whether you said that you go to this one.")
    aside: bool = Field(default=False, description="Whether you do not go to it, because you chose another one.")
    leave_at: int | None = Field(
        default=None,
        description="When you leave it for the later one, in epoch seconds: what choosing that one means, or meant.",
    )
    late: int | None = Field(
        default=None, description="On one set aside: how late you could still join it after the chosen one, in minutes."
    )
    choices: list[Choice] = Field(default_factory=list[Choice], description="What you can do about it, in order.")


class Overlap(_Record):
    """Accepted meetings that overlap, as one question."""

    kind: Literal["same", "partly", "inside"] = Field(
        description="Two start together, one starts while another runs, or a short one lies inside a longer one."
    )
    start: int = Field(description="When the question matters: the first start that needs an answer, in epoch seconds.")
    end: int = Field(description="When the last of them ends, in epoch seconds.")
    ask: Literal["now", "quiet"] | None = Field(
        default=None,
        description="now: the pop-up shows them all; quiet: only a card asks (in the morning and 30 minutes before, "
        "in no meeting); null: nothing asks, every view may show it.",
    )
    decided: bool = Field(description="Whether you chose.")
    options: list[Option] = Field(description="The meetings, the likeliest first.")


class Chain(_Record):
    """What follows the next meeting without a break."""

    more: int = Field(description="How many more meetings.")
    until: int = Field(description="When the last of them ends, in epoch seconds.")


class LongRun(_Record):
    """Two hours or more of today's meetings without a break, said once in the morning."""

    start: int = Field(description="When the first of them starts, in epoch seconds.")
    end: int = Field(description="When the last of them ends, in epoch seconds.")
    title: str = Field(description="The meeting in the middle, which could end 5 minutes early.")


def once(events: list[Event]) -> list[Event]:
    """Each meeting once: a copied invitation is the same call at the same time. The copy I accepted stays."""
    best: dict[tuple[str, datetime, datetime], Event] = {}
    for event in events:
        call = event.conference_id or link_of(event)
        if call is None:
            continue
        key = (call, event.start, event.end)
        if key not in best or _standing(event) < _standing(best[key]):
            best[key] = event
    kept = {id(event) for event in best.values()}
    return [event for event in events if id(event) in kept or not (event.conference_id or link_of(event))]


def _standing(event: Event) -> tuple[bool, bool, bool, str]:
    return not titled(event), not event.organized_by_user, event.response is None, event.id


def meets(one: Event, other: Event) -> bool:
    return one.start < other.end and other.start < one.end


def _near(event: Event, start: int) -> bool:
    return abs(int(event.start.timestamp()) - start) <= MOVED_FAR.total_seconds()


def counts(event: Event) -> bool:
    """Whether I may have to choose about it: accepted or mine, with others, or an appointment of my own.

    A plain block of my own never competes.
    """
    return titled(event) and (has_others(event) or appointment(event))


def appointment(event: Event) -> bool:
    """An entry of my own that I have to be at: a doctor, a train, a call; it has an address or a link."""
    return not has_others(event) and (link_of(event) is not None or is_address(event))


def set_aside(
    events: Sequence[Event], picks: Mapping[str, Picked], provider: str = "", *, complete: bool = True
) -> frozenset[str]:
    """The names of the meetings the person does not go to now, because of the one they chose.

    A choice holds while the chosen meeting stands where it stood. One missing from a read that misses a calendar still
    stands: such a read proves nothing.
    """
    known = {anchor_of(event, provider): event for event in events if counts(event)}
    found: set[str] = set()
    for name, held in picks.items():
        chosen = known.get(name)
        if (chosen is None and complete) or (chosen is not None and not _near(chosen, held.start)):
            continue
        for other, start in held.over.items():
            event = known.get(other)
            if event is not None and _near(event, start) and (chosen is None or meets(chosen, event)):
                found.add(other)
    return frozenset(found)


def choose(picks: Mapping[str, Picked], events: Sequence[Event], event: Event, provider: str = "") -> dict[str, Picked]:
    """The choices once the person goes to `event`: the ones that start together with it are set aside.

    An earlier choice of one of them is gone; an earlier choice that excluded this one no longer does.
    """
    return _over(picks, events, event, event.start, provider)


def stay(
    picks: Mapping[str, Picked], events: Sequence[Event], current: Event, following: Event, provider: str = ""
) -> dict[str, Picked]:
    """The choices once the person stays in `current` instead of leaving for `following`: that start only."""
    return _over(picks, events, current, following.start, provider)


def _over(
    picks: Mapping[str, Picked], events: Sequence[Event], event: Event, start: datetime, provider: str
) -> dict[str, Picked]:
    name, before = anchor_of(event, provider), picks.get(anchor_of(event, provider))
    over = {
        anchor_of(other, provider): int(other.start.timestamp())
        for other in events
        if counts(other) and other is not event and other.start == start
    }
    over.pop(name, None)
    kept = {
        held: pick.model_copy(update={"over": {k: v for k, v in pick.over.items() if k != name}})
        for held, pick in picks.items()
        if held not in over and held != name
    }
    if before is not None and not _near(event, before.start):
        before = None  # said about it at another time
    earlier = {} if before is None else before.over
    settled = frozenset[str]() if before is None else before.settled
    return {**kept, name: Picked(start=int(event.start.timestamp()), over={**earlier, **over}, settled=settled)}


def settle_aside(picks: Mapping[str, Picked], name: str) -> dict[str, Picked]:
    """The choices once nothing more is to be asked about the meeting `name`, which was set aside."""
    return {
        held: pick.model_copy(update={"settled": pick.settled | {name}}) if name in pick.over else pick
        for held, pick in picks.items()
    }


def role_of(event: Event, me: str = "") -> Role | None:
    """What I am in it; null when the calendar lists optional guests and I am none of the known ones."""
    if event.organized_by_user:
        return "organise"
    mine = next((g for g in event.attendees if me and (g.email or "").casefold() == me.casefold()), None)
    if mine is not None:
        return "optional" if mine.optional else "required"
    return None if not event.attendees or any(guest.optional for guest in event.attendees) else "required"


def rank(event: Event, me: str = "") -> tuple[bool, bool, int, datetime, str]:
    """The order as a hint: I organise it, I am required, the smaller group, the earlier start."""
    role = role_of(event, me)
    return role != "organise", role == "optional", people(event), event.start, event.id


def _reason(first: Event, second: Event, me: str) -> Reason | None:
    one, other = rank(first, me), rank(second, me)
    names: tuple[Reason, ...] = ("organise", "required", "smaller")
    return next((name for name, mine, its in zip(names, one, other, strict=False) if mine != its), None)


def clusters(events: Sequence[Event]) -> list[list[Event]]:
    """The groups of two or more accepted meetings that hang together by overlapping, by start."""
    found: list[list[Event]] = []
    end: datetime | None = None
    for event in sorted((e for e in events if counts(e)), key=lambda e: (e.start, e.id)):
        if end is not None and event.start < end:
            found[-1].append(event)
            end = max(end, event.end)
        else:
            found.append([event])
            end = event.end
    return [group for group in found if len(group) > 1]


def _open(group: Sequence[Event], aside: frozenset[str], chosen: set[str], now: datetime, provider: str) -> list[Event]:
    """The meetings of the first start nobody decided about: those that begin together, else the running and the next.

    Leaving an earlier meeting for a later one is what happens without a word; it is asked about once all the same.
    """
    left = [event for event in group if anchor_of(event, provider) not in aside]
    for event in left:
        if event.start + ASK_NOW <= now:
            continue
        same = [other for other in left if other.start == event.start]
        if len(same) > 1:
            return same
        before = [other for other in left if other.start < event.start < other.end]
        if before and anchor_of(event, provider) not in chosen:
            return [max(before, key=lambda other: (other.start, other.id)), event]
    return []


def undecided(
    events: Sequence[Event], event: Event | None, aside: frozenset[str] = frozenset(), provider: str = ""
) -> bool:
    """Whether another accepted meeting starts together with `event` and nobody chose between them."""
    if event is None or not counts(event) or anchor_of(event, provider) in aside:
        return False
    return any(
        other is not event and counts(other) and other.start == event.start and anchor_of(other, provider) not in aside
        for other in events
    )


class Day(BaseModel):
    """What the overlaps are worked out from."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)
    events: list[Event]
    picks: dict[str, Picked] = Field(default_factory=dict[str, Picked])
    provider: str = ""
    home: str | None = None
    me: str = ""
    complete: bool = True


def overlaps(
    day: Day,
    now: datetime,
    *,
    where: Callable[[Event], str | None] = lambda _: None,
    can: Callable[[Event], Can] = lambda _: Can(),
) -> list[Overlap]:
    """Every group of accepted meetings that overlap and is not over, as the question it is now."""
    events = once(meetings(day.events))
    aside = set_aside(events, day.picks, day.provider, complete=day.complete)
    going = [event for event in events if anchor_of(event, day.provider) not in aside]
    busy = any(counts(event) and event.start <= now < event.end for event in going)
    zone = ZoneInfo(day.home) if day.home else now.tzinfo
    today = now.astimezone(zone).date()
    begun = any(counts(e) and e.start <= now and e.start.astimezone(zone).date() == today for e in going)
    found: list[Overlap] = []
    for group in clusters(events):
        end = max(event.end for event in group)
        if end <= now:
            continue
        names = {anchor_of(event, day.provider) for event in group}
        chosen = {name for name in names & day.picks.keys() if name not in aside and _stands(day, events, name)}
        open_ = _open(group, aside, chosen, now, day.provider)
        decided = not open_ and bool(chosen)
        start = max(event.start for event in open_) if open_ else group[1].start
        first = min((event.start for event in open_), default=start)
        ask: Asking | None = None
        if open_ and first == start and start - ASK_NOW <= now < start + ASK_NOW:
            ask = "now"
        elif open_ and now < first and not busy and first.astimezone(zone).date() == today:
            # One that starts later, while another runs, is asked about before that one begins; then at its own start.
            ask = "quiet" if not begun or now >= first - ASK_BEFORE else None
        together = frozenset(anchor_of(event, day.provider) for event in open_)
        state = _State(aside=aside, picked=frozenset(chosen), together=together, ask=ask, decided=decided)
        found.append(
            Overlap(
                kind=_kind(group),
                start=int(start.timestamp()),
                end=int(end.timestamp()),
                ask=ask,
                decided=decided,
                options=_options(day, group, state, where, can),
            )
        )
    return found


def first_question(found: Sequence[Overlap]) -> Overlap | None:
    """The one to show: what asks now, then what asks quietly, then the next."""
    loud = {"now": 0, "quiet": 1, None: 2}
    return min(found, key=lambda one: (loud[one.ask], one.start), default=None)


class _State(BaseModel):
    model_config = ConfigDict(frozen=True)
    aside: frozenset[str]
    picked: frozenset[str]
    together: frozenset[str]
    ask: Asking | None
    decided: bool


def _stands(day: Day, events: Sequence[Event], name: str) -> bool:
    event = next((e for e in events if anchor_of(e, day.provider) == name), None)
    return event is not None and _near(event, day.picks[name].start)


def _kind(group: Sequence[Event]) -> Literal["same", "partly", "inside"]:
    if len({event.start for event in group}) < len(group):
        return "same"
    pairs = [(one, other) for one in group for other in group if one.start < other.start < one.end]
    return "inside" if pairs and all(other.end < one.end for one, other in pairs) else "partly"


def _options(
    day: Day,
    group: Sequence[Event],
    state: _State,
    where: Callable[[Event], str | None],
    can: Callable[[Event], Can],
) -> list[Option]:
    ordered = sorted(group, key=lambda e: (anchor_of(e, day.provider) not in state.picked, *rank(e, day.me)))
    why = _reason(ordered[0], ordered[1], day.me)
    found: list[Option] = []
    for event in ordered:
        name = anchor_of(event, day.provider)
        aside = name in state.aside
        over = [p for p in day.picks.items() if name in p[1].over]
        chosen = next((e for e in group for p in over if anchor_of(e, day.provider) == p[0]), None)
        first = why if event is ordered[0] and name in state.together else None
        late = _late(chosen, event) if aside else None
        found.append(
            Option(
                id=start_key(event, day.provider),
                title=title_of(event),
                private=event.private,
                start=int(event.start.timestamp()),
                end=int(event.end.timestamp()),
                where=where(event),
                join=link_of(event),
                role=role_of(event, day.me),
                people=people(event),
                minutes=max((_shared(event, other) for other in group if other is not event), default=0),
                why=first,
                chosen=name in state.picked,
                aside=aside,
                leave_at=None if aside else _left_at(day, group, state, event),
                late=late,
                choices=_acts(
                    event,
                    state,
                    aside=aside,
                    asked=name in state.together,
                    chosen=name in state.picked,
                    settled=any(name in pick.settled for _, pick in over),
                    first=first is not None,
                    late=late,
                    can=can(event),
                ),
            )
        )
    return found


def _left_at(day: Day, group: Sequence[Event], state: _State, event: Event) -> int | None:
    """When `event` is left for a later one that is chosen, or asked about now."""
    later = [
        other.start
        for other in group
        if event.start < other.start < event.end
        and anchor_of(other, day.provider) in state.picked | state.together
        and anchor_of(other, day.provider) not in state.aside
    ]
    return int(min(later).timestamp()) if later else None


def _acts(  # noqa: PLR0913 - what the person said and what can be carried out
    event: Event,
    state: _State,
    *,
    aside: bool,
    asked: bool,
    chosen: bool,
    settled: bool,
    first: bool,
    late: int | None,
    can: Can,
) -> list[Choice]:
    """Choose, or what to do about one set aside: decline, say how late, or leave it as it is.

    One that nothing asks about yet can only be declined.
    """
    if aside:
        asks = [
            *([Choice(act="decline", word="decline", tells=True, more=settled)] if can.answer else []),
            *([Choice(act="late", word="join_late", tells=True, more=settled)] if can.tell and late else []),
            *([] if settled else [Choice(act="leave", word="leave")]),
        ]
        return [*asks, Choice(act="choose", word="choose_instead", more=not settled)]
    if chosen and not asked:
        return []
    if not asked:
        return [Choice(act="decline", word="decline", tells=True, more=True)] if can.answer else []
    joins = state.ask == "now" and link_of(event) is not None
    return [
        *([Choice(act="join", word="join", primary=first)] if joins else []),
        Choice(act="choose", word="choose", primary=first and not joins and not state.decided),
    ]


def _late(chosen: Event | None, event: Event) -> int | None:
    """How late one could still come after the chosen one; None when nothing worth it is left."""
    if chosen is None or event.end - chosen.end < WORTH_IT or chosen.end <= event.start:
        return None
    return int((chosen.end - event.start).total_seconds() // 60)


def _shared(one: Event, other: Event) -> int:
    return max(0, int((min(one.end, other.end) - max(one.start, other.start)).total_seconds() // 60))


def unfinished(events: Sequence[Event], current: Event) -> Event | None:
    """An accepted meeting that still runs when `current` ends, long enough to be worth joining; the longest one."""
    found = [
        event
        for event in events
        if event is not current and counts(event) and event.start < current.end <= event.end - WORTH_IT
    ]
    return max(found, key=lambda event: (event.end, event.id), default=None)


def chain(events: Sequence[Event], following: Event) -> Chain | None:
    """The meetings after `following` that leave no break; None when there is one."""
    end, more = following.end, 0
    for event in sorted(events, key=lambda event: (event.start, event.id)):
        if event is following or not counts(event) or event.start < following.start:
            continue
        if event.start - end >= BREAK:
            break
        end, more = max(end, event.end), more + 1
    return Chain(more=more, until=int(end.timestamp())) if more else None


def out_of_office(events: Sequence[Event], event: Event | None) -> bool:
    """Whether I am away while `event` is on, by the calendar's own entry, an all-day one too."""
    return event is not None and any(
        other.kind == "out_of_office"
        and other.status.casefold() not in {"cancelled", "canceled"}
        and other.response != "declined"
        and meets(other, event)
        for other in events
    )


def shortened(events: Sequence[Event], block: Event) -> int:
    """How many minutes of my own block or focus time the meetings of `events` take."""
    taken, reached = timedelta(0), block.start
    for event in sorted((e for e in events if counts(e) and meets(e, block)), key=lambda e: (e.start, e.id)):
        start, end = max(event.start, reached), min(event.end, block.end)
        if end > start:
            taken, reached = taken + (end - start), end
    return int(taken.total_seconds() // 60)


def long_run(events: Sequence[Event], now: datetime, home: str | None = None) -> LongRun | None:
    """Today's first two hours or more of meetings without a break, before the day's first meeting starts."""
    zone = ZoneInfo(home) if home else now.tzinfo
    today = now.astimezone(zone).date()
    mine = sorted(
        (e for e in events if counts(e) and e.start.astimezone(zone).date() == today), key=lambda e: (e.start, e.id)
    )
    if not mine or mine[0].start <= now:
        return None
    runs: list[list[Event]] = []
    for event in mine:
        if runs and event.start - max(e.end for e in runs[-1]) < BREAK:
            runs[-1].append(event)
        else:
            runs.append([event])
    for run in runs:
        start, end = run[0].start, max(event.end for event in run)
        inner = [event for event in run if event.end < end]
        if end - start >= LONG_RUN and inner:
            middle = start + (end - start) / 2
            best = min(inner, key=lambda event: (abs(event.end - middle), event.id))
            return LongRun(start=int(start.timestamp()), end=int(end.timestamp()), title=title_of(best))
    return None
