"""Which of several accepted meetings the person goes to, as the store keeps it, and what is asked about the others."""

from datetime import datetime
from typing import Protocol

from heinzel import Event
from heinzel.modules.org._attention_drafts import Writes, reach
from heinzel.modules.org._attention_store import Record, Store
from heinzel.services.core._attention import (
    CalendarEvents,
    Known,
    Object,
    Speaker,
    State,
    anchor_name,
    anchor_of,
    aside_of,
    counted,
    ending,
    questions,
    start_key,
    start_of,
    upcoming,
)
from heinzel.services.core._attention_overlap import (
    Overlap,
    choose,
    first_question,
    settle_aside,
    stay,
    undecided,
    unfinished,
)

MOVED = 15 * 60
"""A meeting whose start moved by at most this many seconds is still the same meeting to the person."""


class Request(Protocol):
    """The parts of a request that say which."""

    @property
    def id(self) -> str: ...
    @property
    def rev(self) -> int: ...
    @property
    def act(self) -> str: ...
    @property
    def about(self) -> int | None: ...


def acted_on(state: State) -> bool:
    """Whether a person's action left something the planner must apply."""
    return state != State(id=state.id, rev=state.rev, to=state.to, to_start=state.to_start)


def inherited(records: dict[str, Record], key: str) -> bool:
    """Move mute, skip and a told time to the new record `key` from the record of the same meeting before it moved.

    An object's id holds its meeting's start, so a moved meeting is a new object. Its draft and anything it finished
    stay behind: the old record is dropped, so the latest answer is the one that travels.
    """
    new = records[key]
    old = next(
        (
            name
            for name, record in records.items()
            if name != key
            and new.anchor
            and record.anchor == new.anchor
            and abs(record.start - new.start) <= MOVED
            and record.state.done is None
            and acted_on(record.state)
        ),
        None,
    )
    if old is None:
        return False
    moved = records.pop(old)
    state = moved.state
    kept = {"id": key, "rev": state.rev + 1, "target": state.target if state.told else None}
    before = {"next_anchor": moved.next_anchor, "next_start": moved.next_start}
    records[key] = new.model_copy(update={"state": state.model_copy(update=kept), **before})
    return True


def day_of(found: CalendarEvents, store: Store) -> Known:
    """What the planner is asked with: the events, and what was done and answered here."""
    held = [record.state for record in store.records.values() if acted_on(record.state)]
    parts = (found.events, found.provider or "", held, store.answers, store.picks)
    return Known(*parts, complete=found.complete, me=found.me, home=found.home)


def question(day: Known, store: Store, now: datetime, writes: Writes) -> Overlap | None:
    """The accepted meetings to choose from next, chosen or not; each with the revision an act on it names."""
    found = first_question(questions(day, now, lambda event: reach(event, writes)))
    if found is None:
        return None
    options = [
        option.model_copy(update={"rev": store.records[option.id].state.rev}) if option.id in store.records else option
        for option in found.options
    ]
    return found.model_copy(update={"options": options})


def named(day: Known, key: str) -> Event | None:
    """The accepted meeting whose start `key` names."""
    return next((event for event in counted(day) if start_key(event, day.provider) == key), None)


def go_to(day: Known, store: Store, event: Event) -> None:
    """The person goes to `event`, and not to those that start together with it."""
    store.picks = choose(store.picks, counted(day), event, day.provider)


def go_to_if_asked(day: Known, store: Store, event: Event | None) -> None:
    """Joining or setting out for one of several meetings, or for one set aside, is the choice too."""
    if event is None:
        return
    aside = aside_of(day)
    if anchor_of(event, day.provider) in aside or undecided(counted(day), event, aside, day.provider):
        go_to(day, store, event)


def back_to(day: Known, store: Store, current: Event | None) -> None:
    """Joining the meeting that still runs at the end of `current`: it counts again if it was set aside."""
    if current is not None:
        go_to_if_asked(day, store, unfinished(counted(day), current))


def settled(day: Known, store: Store, event_id: str) -> None:
    """Nothing more is asked about a meeting that was set aside: declined, told, or left as it is."""
    store.picks = settle_aside(store.picks, anchor_name(event_id, day.provider))


def late_by(day: Known, now: datetime, key: str) -> int | None:
    """How late the person could still come to the meeting set aside whose start `key` names."""
    options = (option for found in questions(day, now) for option in found.options)
    return next((option.late for option in options if option.id == key and option.aside), None)


def on_its_own(day: Known, store: Store, event: Event, now: datetime, speaker: Speaker | None) -> Object:
    """The object of one of the meetings that is not the one counted down to, with a record of its own."""
    key = start_key(event, day.provider)
    if key not in store.records:
        store.records[key] = Record(state=State(id=key), seen="", touched=now)
    return start_of(day, event, now, speaker).model_copy(update={"rev": store.records[key].state.rev})


def instead_of(day: Known, store: Store, meeting: str) -> str | None:
    """The title of the meeting that counts again because the chosen one, `meeting`, moved or was cancelled."""
    held = store.picks.get(meeting)
    if held is None:
        return None
    back = [event for event in counted(day) if anchor_of(event, day.provider) in held.over]
    return min(back, key=lambda event: (event.start, event.id)).title if back else None


def said_which(day: Known, store: Store, item: Object | None, request: Request, now: datetime) -> bool:
    """Keep which of several meetings the person goes to; whether `request` said so. It tells nobody.

    Said about a meeting, not about a moment's display, so any device may say it at any revision; the latest counts.
    """
    if request.act == "stay":
        current = None if item is None or item.id != request.id else ending(day, now, item.id)
        if item is None or current is None or "stay" not in item.can or item.rev != request.rev:
            return False
        following = upcoming(day, now, item.id)
        if following is not None:
            store.picks = stay(store.picks, counted(day), current, following, day.provider)
        return True
    event = named(day, request.id) if request.act in {"choose", "leave"} else None
    if event is None:
        return False
    if request.act == "choose":
        later = [
            other
            for other in counted(day)
            if event.start < other.start < event.end and int(other.start.timestamp()) == request.about
        ]
        if later:  # asked about that later start: stay here to the end
            store.picks = stay(store.picks, counted(day), event, later[0], day.provider)
        else:
            go_to(day, store, event)
    else:
        settled(day, store, event.id)
    return True
