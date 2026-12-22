"""The meeting countdown's state and actions around the pure planner; behind the feature `attention_countdown`.

State is kept per countdown object in the reminder profile's store, beside the calendar reminders' lock. An act
that would tell someone (`late`, `tell`, `decline`, a stay-longer) only keeps a draft and answers it; the person's
signed `approve` of that draft at the same revision is what sends it (`_attention_drafts`). Accept and Maybe answer the
invitation at once: the click is the confirmation (ADR 0059). Such an act is offered only while the write it needs is
served. On my way tells nobody and ends the countdown everywhere.

The reminders task also calls `push_due`, so an iPhone whose app did not schedule a countdown's steps still gets them
as pushes (ADR 0176).
"""

__lazy_modules__ = [
    "heinzel.modules.org._agenda",
    "heinzel.modules.org._reminder_service",
]

import contextlib
import json
import os
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Literal, Self
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, model_validator

from heinzel import Calendar, Config, Event, HeinzelError, Notifications, Settings, Window
from heinzel.kernel import KERNEL_SECTION, CapabilityView, feature_enabled
from heinzel.modules.org._agenda import CALENDAR, Chosen, effective_selection
from heinzel.modules.org._attention_answers import Answer, believe, claim, says, settle
from heinzel.modules.org._attention_drafts import (
    Draft,
    Writes,
    able,
    addressed,
    answering,
    arrival,
    compose,
    needs_draft,
)
from heinzel.modules.org._attention_store import Record, Store, opened
from heinzel.modules.org._extend_followup import Extension
from heinzel.modules.org._steady import GOOD_FOR, LastGood, read_steady
from heinzel.services.core._attention import (
    AttentionAnswer,
    AttentionRead,
    CalendarEvents,
    Done,
    Known,
    Object,
    Running,
    Speaker,
    State,
    anchor,
    anchor_name,
    anchor_of,
    asked,
    beside,
    coming,
    ending,
    for_apps,
    plan,
    resolved,
    row_for,
    running,
    start_key,
    towards,
    upcoming,
)
from heinzel.services.core._attention_alerts import alerts
from heinzel.services.core._attention_choices import Act, permitted
from heinzel.services.core._meeting_events import title_of

FEATURE = "attention_countdown"
AROUND = timedelta(hours=1)
"""How far back the calendar is read, and how far ahead a meeting counts for the countdown."""
TOUCH = timedelta(hours=1)
MOVED = 15 * 60
"""A meeting whose start moved by at most this many seconds is still the same meeting to the person."""
PUSH_POLL = timedelta(seconds=30)
PUSH_LATE = timedelta(minutes=1)
"""A step this long past is not pushed any more: its line would be wrong."""


def countdown_enabled() -> bool:
    """Whether the person's own files switch the countdown on; a project's hz.toml can't. Off when unreadable."""
    try:
        settings = Config.load(Path.home()).settings(Settings, KERNEL_SECTION)
    except (HeinzelError, OSError, ValueError):
        return False
    return feature_enabled(settings, FEATURE)


Source = Callable[[], CalendarEvents]
Via = Literal["device", "web"]
"""Who asked for an action: a paired device with its signature, or a signed-in web session (ADR 0181)."""
Deliver = Callable[[Draft], bool]
"""Carry out an approved draft; True only when the adapter confirmed it. Raises `HeinzelError` when it refused."""
Extended = Callable[[Extension], None]
"""Told once the person extended a running meeting, after the answer is settled; must return at once (ADR 0185)."""


def clock() -> datetime:
    """The wall clock; tests replace it."""
    return datetime.now(UTC)


def read_events(
    calendar: Calendar,
    view: CapabilityView,
    choice: Chosen | None = None,
    home: str | None = None,
    last: LastGood | None = None,
) -> CalendarEvents:
    """Read the connected calendar around `now`; a calendar that fails this once keeps its last good events.

    Raises:
        HeinzelError: If the connected calendar can't be read: never a free calendar.
    """
    adapter, problem = view.serves(CALENDAR)
    if adapter is None or problem is not None:
        if last is not None:
            last.forget()
        return CalendarEvents()
    try:
        now = clock()
        window = Window(since=now - AROUND, until=now + GOOD_FOR)  # further than needed: what is kept lasts a day
        selection = effective_selection(adapter, None, choice)
        events, warnings, chosen, complete, kept, unread = read_steady(calendar, window, adapter, selection, last, now)
    except HeinzelError:
        raise
    except Exception as exc:  # noqa: BLE001 - a broken adapter is a refusal, never a free calendar
        msg = f"Reading your {adapter} calendar failed: {type(exc).__name__}"
        raise HeinzelError(msg) from None
    if warnings and not complete and not events and chosen:
        raise HeinzelError(warnings[0])
    near = [event for event in events if event.start < now + AROUND]
    return CalendarEvents(provider=adapter, events=near, home=home, at=now, complete=complete, kept=kept, unread=unread)


class _Request(BaseModel):
    """One signed action, exactly as the clients send it."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    id: str = Field(pattern=r"^[0-9a-f]{16}$")
    rev: int = Field(ge=0)
    act: Act | Literal["approve"]
    on: bool | None = None
    minutes: Literal[1, 2, 5, 10] | None = None
    draft: str | None = Field(default=None, pattern=r"^d-[0-9a-f]{12}$")
    accept: Literal[True] | None = None
    """Join or go and accept the invitation too, as the choice said."""
    other: Literal[True] | None = None
    """Join the other meeting at the same time, the object's `also`."""

    @model_validator(mode="after")
    def _fields_fit_the_act(self) -> Self:
        if (self.on is not None) != (self.act in {"mute", "skip"}):
            msg = "`on` belongs to mute and skip"
            raise ValueError(msg)
        if (self.minutes is not None) != (self.act in {"extend", "late"}):
            msg = "`minutes` belongs to extend and late"
            raise ValueError(msg)
        if (self.draft is not None) != (self.act == "approve"):
            msg = "`draft` belongs to approve"
            raise ValueError(msg)
        if (self.accept and self.act not in {"join", "onmyway"}) or (self.other and self.act != "join"):
            msg = "`accept` belongs to join and onmyway, `other` to join"
            raise ValueError(msg)
        return self


def _acted(state: State) -> bool:
    """Whether a person's action left something the planner must apply."""
    return state != State(id=state.id, rev=state.rev, to=state.to, to_start=state.to_start)


def _offered(item: Object, event: Event | None, writes: Writes, state: State) -> Object:
    """The object with the row that can be carried out: no act that needs a write that isn't served."""
    if item.done is not None:
        return item
    row = row_for(item.mode, event, can=able(item, event, writes), announced=state.announced)
    return item.model_copy(update={"choices": row, "can": permitted(row)})


def _seen(item: Object) -> str:
    return item.model_dump_json(include={"mode", "next_start", "current", "next", "quiet", "answer", "also"})


def _applied(item: Object, state: State, request: _Request, now: datetime) -> State:
    """The state after `request`, which `item` offers."""
    instant = int(now.timestamp())
    kept = state.target if state.told else None
    changes: dict[str, object]
    match request.act:
        case "mute":
            changes = {"muted": request.on}
        case "skip":
            changes = {"skip": request.on}
        case "onmyway" if any(choice.word == "start" for choice in item.choices):
            changes = {"done": Done(kind="joined", at=instant)}  # a block of one's own with nowhere to go: begun
        case "gonext" | "onmyway":  # nobody is told: the running meeting counts as ended, nothing presses any more
            changes = {"mode": "going", "target": kept, "since": instant}
        case "back":
            changes = {"mode": None, "since": None}
        case "ended" if item.mode == "meet-follow":
            # Ended after the next one began: on the way to it and still to join, not late for it or missed.
            began = item.next_start is not None and instant >= item.next_start
            changes = {"mode": "going" if began else "free", "target": kept, "since": instant}
        case "extend":
            changes = {"target": max(item.target, instant) + (request.minutes or 0) * 60}
        case "join" | "arrived":
            changes = {"done": Done(kind="joined", at=instant), "other": request.other is True}
        case _:  # `ended` with nothing after it; `late` and `decline` only ever keep a draft
            changes = {"done": Done(kind="ended", at=instant)}
    return state.model_copy(update=changes)


def serve_read(
    source: Source, writes: Writes | None = None, speaker: Speaker | None = None, *, keep: bool = True
) -> AttentionRead:
    """The countdown now; none while the feature is off or no calendar is connected.

    With `keep` False nothing is remembered of it: for events that were read a while ago (the meeting cards).

    Raises:
        HeinzelError: If the connected calendar or the stored state can't be read.
    """
    if not countdown_enabled():
        return AttentionRead()
    now = clock()
    found = source()
    with opened(now, keep=keep) as store:
        item = _current(found, store, now, writes or Writes(), speaker)[0]
        item = None if item is None else _served(found, store, item, now)
    if found.provider is None:
        return AttentionRead(object=item)
    return AttentionRead(
        object=item,
        unread=found.unread,
        running=_dated(found, running(found.events, now, found.home)),
        coming=_dated(found, coming(found.events, now, found.home)),
        asked=_dated(found, asked(found.events, now, found.home)),
    )


def _as_of(found: CalendarEvents) -> str | None:
    """When a failing calendar was last read, in the person's zone; with the day when that was not today."""
    if found.unread is None or found.unread.since is None:
        return None
    zone = ZoneInfo(found.home) if found.home else None
    at, today = datetime.fromtimestamp(found.unread.since, UTC).astimezone(zone), clock().astimezone(zone)
    return f"as of {at:%H:%M}" if at.date() == today.date() else f"as of {at:%a %H:%M}"


def _dated[R: Running](found: CalendarEvents, shown: R | None) -> R | None:
    """A meeting beside the Mac's menu bar icon, whose line says when it was read, if that was a while ago."""
    kept = {(title_of(e), int(e.start.timestamp())) for e in found.events if e.id in found.kept}
    said = _as_of(found)
    if shown is None or said is None or (shown.title, shown.start) not in kept:
        return shown
    return shown.model_copy(update={"where": _joined(said, shown.where)})


def _joined(said: str, line: str | None) -> str:
    return said if line is None else f"{said} \u00b7 {line}"


def _served(found: CalendarEvents, store: Store, item: Object, now: datetime) -> Object:
    """`item` as every app is told it. A meeting known only from an old read says so where its place is shown.

    An app without a place line for the running meeting shows it with that meeting's title. What is told to others
    never holds it: drafts are written from the object before this.
    """
    said, day = _as_of(found), _day(found, store)
    if said is None:
        return for_apps(item)
    update: dict[str, object] = {}
    event, running = upcoming(day, now, item.id), ending(day, now, item.id)
    if item.next is not None and event is not None and event.id in found.kept:
        update["next"] = item.next.model_copy(update={"where": _joined(said, item.next.where)})
    if item.current is not None and running is not None and running.id in found.kept and item.next is None:
        update["current"] = item.current.model_copy(update={"title": f"{item.current.title} \u00b7 {said}"})
    return for_apps(item.model_copy(update=update))


def _from_old(item: Object) -> str:
    """What a push adds when it speaks of a meeting known only from an old read, as its line says (`_served`)."""
    line = (item.next.where if item.next else item.current.title if item.current else None) or ""
    said = next((part for part in line.split(" \u00b7 ") if part.startswith("as of ")), None)
    return "" if said is None else f" ({said})"


def push_due(
    source: Source, notifications: Notifications, writes: Writes | None = None, speaker: Speaker | None = None
) -> timedelta:
    """Push the countdown's step that is due now to the iPhones; how long until this should be asked again.

    Reads the calendar only while a push could go out. Never early: a phone that scheduled the step itself must have
    done so before the push arrives.

    Raises:
        HeinzelError: If the calendar or the stored state can't be read.
    """
    if not countdown_enabled() or not notifications.countdown_push_ready():
        return PUSH_POLL
    item = serve_read(source, writes, speaker).object
    if item is None:
        return PUSH_POLL
    old = _from_old(item)
    now = clock().timestamp()
    wait = PUSH_POLL
    for alert in alerts(item):
        ahead = alert.due - now
        if ahead > 0:
            wait = min(wait, timedelta(seconds=ahead))
        elif -ahead < PUSH_LATE.total_seconds():
            notifications.push_countdown(alert.model_copy(update={"body": f"{alert.body}{old}"}))
    return wait


def serve_act(  # noqa: PLR0913, PLR0917 - the request's parts, who speaks and who asked
    source: Source,
    body: str,
    writes: Writes | None = None,
    deliver: Deliver | None = None,
    speaker: Speaker | None = None,
    via: Via = "device",
    extended: Extended | None = None,
) -> AttentionAnswer:
    """Apply one action to the object it names, at the revision it saw; tell someone only on an approved draft.

    `via` says who asked and is kept in the history line of an object the action finished: a paired device's signed
    request, or a signed-in web session (ADR 0181). Everything else behaves the same either way. `extended` hears of
    each running meeting the action lengthened, directly or by an approved stay-longer draft, outside the store's lock.

    Raises:
        HeinzelError: If the calendar or the stored state can't be read or written.
    """
    if not countdown_enabled():
        return AttentionAnswer(status=HTTPStatus.NOT_FOUND, body={"error": "Not found"})
    try:
        request = _Request.model_validate_json(body)
    except ValidationError:
        return AttentionAnswer(status=HTTPStatus.BAD_REQUEST, body={"error": "The action is malformed"})
    found = source()
    made: list[Extension] = []
    with opened(clock()) as store:
        decided = _decide(found, store, request, writes or Writes(), speaker, via, made)
    if isinstance(decided, AttentionAnswer):
        answer = decided
    else:
        item, taken = decided
        answer = _carry(found, item, taken, deliver, writes, speaker, via, made)
    for extension in made:
        _announce(extended, extension)
    return answer


def _answer_of(request: _Request, taken: Draft | None) -> Answer | None:
    """The answer to the invitation this request gives, if any: a click on one, or an approved decline."""
    if taken is not None:
        return "declined" if taken.effect == "decline" else None
    if request.act == "tentative":
        return "tentative"
    return "accepted" if request.act == "accept" or request.accept else None


def _raise(store: Store, name: str) -> None:
    """Every other device holds an old revision from here on."""
    record = store.records[name]
    state = record.state.model_copy(update={"rev": record.state.rev + 1})
    store.records[name] = record.model_copy(update={"state": state})


def _day(found: CalendarEvents, store: Store) -> Known:
    """What the planner is asked with: the events, and what was done and answered here."""
    held = [record.state for record in store.records.values() if _acted(record.state)]
    return Known(found.events, found.provider or "", held, store.answers)


def answer_invitation(
    source: Source, provider: str, event_id: str, response: Answer, respond: Callable[[], str | None]
) -> bool:
    """Answer an invitation beside the countdown (a card, an event's details); whether the calendar was written.

    Once the calendar took the answer nothing after it can fail: the organiser has it. The same answer again writes
    nothing, and while another one is on its way a second is refused.

    Raises:
        HeinzelError: If another answer is on its way, or the calendar refused or didn't confirm this one.
    """
    meeting, now = anchor_name(event_id, provider), clock()
    found: CalendarEvents | None = None
    with contextlib.suppress(HeinzelError):  # an unreadable calendar can still take an answer
        found = source()
    with opened(now) as store:
        if found is not None:
            believe(store, found, now)
        held = claim(store, meeting, response, says(found, event_id), now)
    if held == "busy":
        msg = "Another answer to this invitation is on its way. Look again in a moment."
        raise HeinzelError(msg)
    if held == "same":
        return False
    done = False
    try:
        done = respond() == response
    finally:
        with contextlib.suppress(HeinzelError), opened(clock()) as store:
            settle(store, meeting, done=done, now=clock())
            if done:
                _undecline(store, meeting, response)
    if not done:
        msg = "The calendar didn't confirm the answer. Look in the calendar before you try again."
        raise HeinzelError(msg)
    return True


def _undecline(store: Store, meeting: str, response: Answer) -> None:
    """The object of a meeting declined here counts again once it is accepted; every device reads it anew."""
    for name, record in list(store.records.items()):
        if record.state.to != meeting:
            continue
        done = record.state.done
        again = response != "declined" and done is not None and done.kind == "declined"
        state = record.state.model_copy(update={"rev": record.state.rev + 1, "done": None if again else done})
        store.records[name] = record.model_copy(update={"state": state, "draft": None})


_OUTCOME: dict[Answer, str] = {"accepted": "answered", "tentative": "answered", "declined": "declined"}


def _announce(extended: Extended | None, extension: Extension) -> None:
    """Tell `extended` of one extension; whatever it does, the answer stands."""
    if extended is None:
        return
    with contextlib.suppress(Exception):  # what follows an extend never fails it; the follow-up logs its own outcome
        extended(extension)


def _extension(found: CalendarEvents, item: Object, until: int, now: datetime) -> Extension | None:
    """The running meeting `item` ends and its new end `until`, or None when `item` is no meeting's end."""
    running = ending(Known(found.events, found.provider or ""), now, item.id)
    if running is None:
        return None
    return Extension(running=running, until=datetime.fromtimestamp(until, UTC), events=list(found.events))


def _decide(  # noqa: PLR0913, PLR0917 - the request's parts and who speaks
    found: CalendarEvents,
    store: Store,
    request: _Request,
    writes: Writes,
    speaker: Speaker | None,
    via: Via = "device",
    made: list[Extension] | None = None,
) -> AttentionAnswer | tuple[Object, Draft]:
    """Answer `request` under the store's lock, or take out the approved draft it names to be carried out.

    A direct extend adds the meeting it lengthened to `made`.
    """
    now = clock()
    item, event = _current(found, store, now, writes, speaker)
    if item is None or item.id != request.id:
        return AttentionAnswer(status=HTTPStatus.NOT_FOUND, body={"error": "Not found"})
    kept = store.records[item.id].draft if request.act == "approve" else None
    taken = None if kept is None else addressed(kept, event)
    answer = _answer_of(request, taken)
    allowed = _allowed(item, event, request, taken)
    held = "go"
    if allowed and answer is not None and event is not None:
        held = claim(store, anchor_of(event, found.provider or ""), answer, says(found, event.id), now)
    if not allowed or held == "busy":
        body = AttentionRead(object=_served(found, store, item, now)).model_dump(mode="json")
        return AttentionAnswer(status=HTTPStatus.CONFLICT, body=body)
    if answer is not None:
        _raise(store, item.id)
    if taken is not None:
        # Out of the store before it is carried out: a retry or another device can't send it twice.
        store.records[item.id] = store.records[item.id].model_copy(update={"draft": None})
    elif event is not None and needs_draft(request.act, item):
        draft = compose(request.act, request.minutes, item, event, now)
        store.records[item.id] = store.records[item.id].model_copy(update={"draft": draft})
        body = AttentionRead(object=_served(found, store, item, now)).model_dump(mode="json")
        return AttentionAnswer(status=HTTPStatus.OK, body={**body, "draft": draft.shown()})
    elif request.act not in {"accept", "tentative"}:
        # Joining or going stands, whatever the calendar says to an answer that goes with it.
        _apply(found, store, item, event, request, now, via, made)
    if held == "go" and taken is not None:
        return item, taken
    if held == "go" and answer is not None and event is not None:
        return item, answering("tentative" if answer == "tentative" else "accept", item, event)
    said: dict[str, JsonValue] = {} if answer is None else {_OUTCOME[answer]: True}
    return AttentionAnswer(status=HTTPStatus.OK, body={**_body(found, store, now, writes, speaker), **said})


def _allowed(item: Object, event: Event | None, request: _Request, taken: Draft | None) -> bool:
    """Whether hz offered this at the revision the request saw."""
    if item.rev != request.rev:
        return False
    if request.act == "approve":
        # Who may be told can change without a new revision: the draft's act must still be offered, and still tell.
        current = taken is not None and taken.id == request.draft and taken.rev == item.rev and item.done is None
        return current and taken is not None and taken.act in item.can and needs_draft(taken.act, item)
    if request.act not in item.can or (request.other is True and item.also is None):
        return False
    # A drafting or answering act without its meeting is never offered; it can't fall through to a silent change.
    concerns = needs_draft(request.act, item) or request.act in {"accept", "tentative"} or request.accept is True
    if concerns and event is None:
        return False
    return request.accept is not True or any(c.act == request.act and c.accept for c in item.choices)


def _apply(  # noqa: PLR0913, PLR0917 - the request, what it concerns and who asked
    found: CalendarEvents,
    store: Store,
    item: Object,
    event: Event | None,
    request: _Request,
    now: datetime,
    via: Via,
    made: list[Extension] | None,
) -> None:
    """Carry out an act that tells nobody."""
    day = _day(found, store)
    about = beside(day, now, item.id) if request.other is True else event
    applied = _applied(item, resolved(day, now, store.records[item.id].state), request, now)
    _change(store, item, towards(applied, about, day.provider), via)
    if request.other is True and about is not None:
        # The one joined has an object of its own once the first is gone: joined there too.
        name = start_key(about, day.provider)
        joined = towards(State(id=name, rev=1, done=applied.done), about, day.provider)
        store.records[name] = Record(state=joined, seen="", touched=now)
    if request.act == "extend" and made is not None and applied.target is not None:
        extension = _extension(found, item, applied.target, now)
        if extension is not None:
            made.append(extension)


def _carry(  # noqa: PLR0913, PLR0917 - the approved draft's parts and who speaks
    found: CalendarEvents,
    item: Object,
    draft: Draft,
    deliver: Deliver | None,
    writes: Writes | None,
    speaker: Speaker | None,
    via: Via = "device",
    made: list[Extension] | None = None,
) -> AttentionAnswer:
    """Carry out an approved draft, then record what became of it; claim it done only when the adapter said so.

    An approved stay-longer that was carried out adds the meeting it lengthened to `made`.

    Raises:
        HeinzelError: If the stored state can't be read or written, and nothing went out.
    """
    done, error = False, "Not done: this machine can't carry out the draft."
    if deliver is not None:
        try:
            done = deliver(draft)
        except HeinzelError as exc:
            error = f"Not done: {exc}"
        except Exception as exc:  # noqa: BLE001 - a write that broke off holds back no second one
            error = f"Not confirmed: {type(exc).__name__}. Look whether it went out before you try again."
        else:
            error = "Not confirmed: the adapter didn't confirm it was done."
    outcome = {"decline": "declined", "answer": "answered", "message": "sent"}[draft.effect]
    body: dict[str, JsonValue] = AttentionRead().model_dump(mode="json")
    try:
        with opened(clock()) as store:
            _settled(found, store, item, draft, done, via, made)
            body = _body(found, store, clock(), writes, speaker)
    except HeinzelError:
        if not done:
            raise
        # It went out: nothing after it makes that an error, or it would be sent a second time.
    body[outcome] = done
    if done:
        return AttentionAnswer(status=HTTPStatus.OK, body=body)
    body["error"] = error
    if draft.effect != "answer":
        body["draft"] = draft.shown()
    return AttentionAnswer(status=HTTPStatus.BAD_GATEWAY, body=body)


def _settled(  # noqa: PLR0913, PLR0917 - the draft, what it was about and what became of it
    found: CalendarEvents,
    store: Store,
    item: Object,
    draft: Draft,
    done: bool,
    via: Via,
    made: list[Extension] | None,
) -> None:
    """Record what became of a draft: its answer bridges until the calendar speaks, a failed one can go out again."""
    now, day = clock(), _day(found, store)
    event = next((event for event in found.events if event.id == draft.event), None)
    if draft.effect != "message":
        settle(store, anchor_name(draft.event, day.provider), done=done, now=now)
    record = store.records.get(item.id)
    if record is None:
        return
    if not done:
        if record.draft is None and draft.effect != "answer":
            # For the revision it is shown with now, so that sending it again works.
            again = draft.model_copy(update={"rev": record.state.rev})
            store.records[item.id] = record.model_copy(update={"draft": again})
        return
    state = resolved(_day(found, store), now, record.state)
    approved = towards(_approved(item, state, draft, now), event, day.provider)
    _change(store, item, approved, via)
    if draft.act == "extend" and made is not None and approved.target is not None:
        extension = _extension(found, item, approved.target, now)
        if extension is not None:
            made.append(extension)


def _approved(item: Object, state: State, draft: Draft, now: datetime) -> State:
    """The state once a draft was carried out: someone was told of a new time or that you come, or it is declined.

    An answer to the invitation is kept by meeting (`_attention_answers`), not with the object.
    """
    if draft.effect == "answer" or (draft.effect == "decline" and item.mode == "meet-follow"):
        return state  # the running meeting goes on, with what follows it now
    if draft.effect == "decline":
        return state.model_copy(update={"done": Done(kind="declined", at=int(now.timestamp()))})
    if draft.act in {"tell", "onmyway"}:
        return state.model_copy(update={"announced": True})
    return state.model_copy(update={"target": arrival(draft.act, draft.minutes, item, now), "told": True})


def _change(store: Store, item: Object, state: State, via: Via | None = None) -> None:
    """Keep `state` for `item`, raising its revision, when it differs; a finished object leaves a history line."""
    record = store.records[item.id]
    if state == record.state:
        return
    store.records[item.id] = record.model_copy(
        update={"state": state.model_copy(update={"rev": state.rev + 1}), "seen": "", "draft": None}
    )
    if state.done is not None:
        _history(store.folder, item.id, state.done, via)


def _body(
    found: CalendarEvents,
    store: Store,
    now: datetime,
    writes: Writes | None,
    speaker: Speaker | None,
) -> dict[str, JsonValue]:
    current = _current(found, store, now, writes or Writes(), speaker)[0]
    return AttentionRead(object=None if current is None else _served(found, store, current, now)).model_dump(
        mode="json"
    )


def _current(
    found: CalendarEvents,
    store: Store,
    now: datetime,
    writes: Writes,
    speaker: Speaker | None = None,
) -> tuple[Object | None, Event | None]:
    """The object to serve and the meeting after its boundary, with its record brought up to date in `records`."""
    if found.provider is None:
        return None, None
    believe(store, found, now)
    day = _day(found, store)
    item = plan(
        day.events,
        now,
        day.states,
        provider=day.provider,
        speaker=speaker,
        home=found.home,
        answers=day.answers,
    )
    if item is None:
        return None, None
    seen = _seen(item)
    record = store.records.get(item.id)
    if record is None:
        name, start = anchor(day, now, item.id) or (
            "",
            0,
        )
        store.records[item.id] = Record(state=State(id=item.id), seen=seen, touched=now, anchor=name, start=start)
        if _inherited(store.records, item.id):
            return _current(found, store, now, writes, speaker)  # planned again, with what the person had set
        record = store.records[item.id]
    elif record.seen != seen:
        # An empty `seen` follows an action, which has raised `rev` itself. A draft is for one revision only.
        rev = record.state.rev + bool(record.seen)
        state = record.state.model_copy(update={"rev": rev})
        record = record.model_copy(update={"state": state, "seen": seen, "touched": now, "draft": None})
    elif now - record.touched > TOUCH:
        record = record.model_copy(update={"touched": now})
    if item.done is not None and item.done.kind == "missed" and record.state.done is None:  # said once, so kept
        record = record.model_copy(update={"state": record.state.model_copy(update={"done": item.done})})
        _history(store.folder, item.id, item.done)
    store.records[item.id] = record
    event = upcoming(day, now, item.id)
    state = resolved(_day(found, store), now, record.state)
    return _offered(item.model_copy(update={"rev": record.state.rev}), event, writes, state), event


def _inherited(records: dict[str, Record], key: str) -> bool:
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
            and _acted(record.state)
        ),
        None,
    )
    if old is None:
        return False
    state = records.pop(old).state
    kept = {"id": key, "rev": state.rev + 1, "target": state.target if state.told else None}
    records[key] = new.model_copy(update={"state": state.model_copy(update=kept)})
    return True


def _history(folder: Path, key: str, done: Done, via: Via | None = None) -> None:
    """One line per finished object: its digest, how it ended and when, and who asked; no titles."""
    descriptor = os.open(folder / "attention-history.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(
            json.dumps({"id": key, "kind": done.kind, "at": done.at, **({} if via is None else {"via": via})}) + "\n"
        )
