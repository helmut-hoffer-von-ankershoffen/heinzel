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
import secrets
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError, model_validator

from heinzel import Calendar, Config, Event, HeinzelError, Notifications, Settings, Window
from heinzel.kernel import KERNEL_SECTION, CapabilityView, MaintenanceLocks, feature_enabled
from heinzel.modules.org._agenda import CALENDAR, Chosen, effective_selection, read_selected
from heinzel.modules.org._attention_drafts import (
    RESPONSES,
    Draft,
    Writes,
    able,
    answering,
    arrival,
    compose,
    needs_draft,
)
from heinzel.modules.org._extend_followup import Extension
from heinzel.modules.org._reminder_service import Profile
from heinzel.services.core._attention import (
    AttentionAnswer,
    AttentionRead,
    CalendarEvents,
    Done,
    Given,
    Object,
    Speaker,
    State,
    anchor,
    asked,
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

FEATURE = "attention_countdown"
AROUND = timedelta(hours=1)
"""How far back and ahead of now the calendar is read."""
KEEP = timedelta(days=1)
"""An object's record not served this long is dropped."""
TOUCH = timedelta(hours=1)
CLAIM = timedelta(minutes=1)
"""An answer not settled after this long (the process ended) no longer holds back another."""
MOVED = 15 * 60
"""A meeting whose start moved by at most this many seconds is still the same meeting to the person."""
LOCK_WAIT = 2.0
"""Seconds a request waits for the store while another device's request holds it; each holds it for an instant."""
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
    calendar: Calendar, view: CapabilityView, choice: Chosen | None = None, home: str | None = None
) -> CalendarEvents:
    """Read the connected calendar around `now`.

    Raises:
        HeinzelError: If the connected calendar can't be read: never a free calendar.
    """
    adapter, problem = view.serves(CALENDAR)
    if adapter is None or problem is not None:
        return CalendarEvents()
    try:
        now = clock()
        window = Window(since=now - AROUND, until=now + AROUND)
        events, warnings, chosen = read_selected(calendar, window, adapter, effective_selection(adapter, None, choice))
    except HeinzelError:
        raise
    except Exception as exc:  # noqa: BLE001 - a broken adapter is a refusal, never a free calendar
        msg = f"Reading your {adapter} calendar failed: {type(exc).__name__}"
        raise HeinzelError(msg) from None
    if warnings and not events and chosen:
        raise HeinzelError(warnings[0])
    return CalendarEvents(provider=adapter, events=events, home=home)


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


class _Record(BaseModel):
    state: State
    seen: str
    """The calendar's part of the object as last served: a change there raises `rev` too."""
    touched: datetime
    draft: Draft | None = None
    """What the person was shown and may approve; taken out before it is carried out."""
    anchor: str = ""
    """A digest of the meeting without its start time, and that start: what finds the record of a moved meeting."""
    start: int = 0
    claimed: datetime | None = None
    """Since when an answer to the invitation is on its way to the calendar: no second one goes out meanwhile."""


_RECORDS = TypeAdapter(dict[str, _Record])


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


def serve_read(source: Source, writes: Writes | None = None, speaker: Speaker | None = None) -> AttentionRead:
    """The countdown now; none while the feature is off or no calendar is connected.

    Raises:
        HeinzelError: If the connected calendar or the stored state can't be read.
    """
    if not countdown_enabled():
        return AttentionRead()
    now = clock()
    found = source()
    with _records(now) as (records, folder):
        item = _current(found, records, folder, now, writes or Writes(), speaker)[0]
    if item is not None:
        item = for_apps(item)
    if found.provider is None:
        return AttentionRead(object=item)
    return AttentionRead(
        object=item,
        running=running(found.events, now, found.home),
        coming=coming(found.events, now, found.home),
        asked=asked(found.events, now, found.home),
    )


def answered(source: Source, event_id: str, response: Literal["accepted", "tentative", "declined"]) -> None:
    """Know an answer given beside the countdown (in an event's details): the latest one counts here too.

    Raises:
        HeinzelError: If the calendar or the stored state can't be read or written.
    """
    if not countdown_enabled():
        return
    found, now = source(), clock()
    event = next((event for event in found.events if event.id == event_id), None)
    if event is None or found.provider is None:
        return
    about = start_key(event, found.provider)
    with _records(now) as (records, folder):
        item, following = _current(found, records, folder, now, Writes())
        names = [name for name, record in records.items() if about in record.state.given]
        if not names and item is not None and following is not None and following.id == event_id:
            names = [item.id]
        for name in names:
            record = records[name]
            said = {**_given(record.state, about, response, event.response), "rev": record.state.rev + 1}
            records[name] = record.model_copy(update={"state": record.state.model_copy(update=said), "draft": None})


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
    now = clock().timestamp()
    wait = PUSH_POLL
    for alert in alerts(item):
        ahead = alert.due - now
        if ahead > 0:
            wait = min(wait, timedelta(seconds=ahead))
        elif -ahead < PUSH_LATE.total_seconds():
            notifications.push_countdown(alert)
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
    with _records(clock()) as (records, folder):
        decided = _decide(found, records, folder, request, writes or Writes(), speaker, via, made)
    if isinstance(decided, AttentionAnswer):
        answer = decided
    else:
        item, taken = decided
        answer = _carry(found, item, taken, deliver, writes, speaker, via, made)
    for extension in made:
        _announce(extended, extension)
    return answer


def _claim(records: dict[str, _Record], name: str, now: datetime) -> None:
    """Take the right to answer: every other device holds an old revision from here on, until the calendar replied."""
    record = records[name]
    state = record.state.model_copy(update={"rev": record.state.rev + 1})
    records[name] = record.model_copy(update={"state": state, "claimed": now, "draft": None})


def _released(records: dict[str, _Record], name: str) -> _Record | None:
    """The record `name`, free for the next answer again."""
    record = records.get(name)
    if record is not None and record.claimed is not None:
        record = records[name] = record.model_copy(update={"claimed": None})
    return record


def _announce(extended: Extended | None, extension: Extension) -> None:
    """Tell `extended` of one extension; whatever it does, the answer stands."""
    if extended is None:
        return
    with contextlib.suppress(Exception):  # what follows an extend never fails it; the follow-up logs its own outcome
        extended(extension)


def _extension(found: CalendarEvents, item: Object, until: int, now: datetime) -> Extension | None:
    """The running meeting `item` ends and its new end `until`, or None when `item` is no meeting's end."""
    running = ending(found.events, now, item.id, provider=found.provider or "")
    if running is None:
        return None
    return Extension(running=running, until=datetime.fromtimestamp(until, UTC), events=list(found.events))


def _decide(  # noqa: PLR0913, PLR0917 - the request's parts and who speaks
    found: CalendarEvents,
    records: dict[str, _Record],
    folder: Path,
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
    item, event = _current(found, records, folder, now, writes, speaker)
    if item is None or item.id != request.id:
        return AttentionAnswer(status=HTTPStatus.NOT_FOUND, body={"error": "Not found"})
    record = records[item.id]
    conflict = AttentionAnswer(
        status=HTTPStatus.CONFLICT, body=AttentionRead(object=for_apps(item)).model_dump(mode="json")
    )
    taken = record.draft if request.act == "approve" else None
    drafted = request.act != "approve" and needs_draft(request.act, item)
    answers = request.act in {"accept", "tentative"} or request.accept is True
    approvable = taken is not None and taken.id == request.draft and taken.rev == item.rev and item.done is None
    # Who may be told can change without a new revision: the draft's act must still be offered, and still tell.
    approvable = approvable and taken is not None and taken.act in item.can and needs_draft(taken.act, item)
    # A drafting act without its meeting is never offered; checked again so it can't fall through to a silent change.
    if (
        item.rev != request.rev
        or (request.act == "approve" and not approvable)
        or (request.act != "approve" and request.act not in item.can)
        or ((drafted or answers) and event is None)
        or (request.accept is True and not any(c.act == request.act and c.accept for c in item.choices))
        or (request.other is True and item.also is None)
        or (answers and record.claimed is not None and now - record.claimed < CLAIM)
    ):
        return conflict
    if taken is not None:
        # Out of the store before it is carried out: a retry or another device can't send it twice.
        records[item.id] = record.model_copy(update={"draft": None})
        return item, taken
    if drafted and event is not None:
        draft = compose(request.act, request.minutes, item, event, now)
        records[item.id] = record.model_copy(update={"draft": draft})
        return AttentionAnswer(status=HTTPStatus.OK, body={**conflict.body, "draft": draft.shown()})
    provider = found.provider or ""
    if answers and event is not None:
        if request.accept:  # joining or going stands, whatever the calendar says to the answer
            _change(records, folder, item, towards(_applied(item, record.state, request, now), event, provider), via)
        _claim(records, item.id, now)
        return item, answering("tentative" if request.act == "tentative" else "accept", item, event)
    applied = towards(_applied(item, record.state, request, now), event, provider)
    _change(records, folder, item, applied, via)
    if request.act == "extend" and made is not None and applied.target is not None:
        extension = _extension(found, item, applied.target, now)
        if extension is not None:
            made.append(extension)
    return AttentionAnswer(status=HTTPStatus.OK, body=_body(found, records, folder, now, writes, speaker))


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
    """
    done, error = False, "Not done: this machine can't carry out the draft."
    if deliver is not None:
        try:
            done = deliver(draft)
        except HeinzelError as exc:
            error = f"Not done: {exc}"
        else:
            error = "Not confirmed: the adapter didn't confirm it was done."
    now = clock()
    provider = found.provider or ""
    outcome = {"decline": "declined", "answer": "answered", "message": "sent"}[draft.effect]
    with _records(now) as (records, folder):
        record = _released(records, item.id)
        if record is not None and done:
            event = next((event for event in found.events if event.id == draft.event), None)
            about = None if event is None else start_key(event, provider)
            was = None if event is None else event.response
            approved = towards(_approved(item, record.state, draft, now, about, was), event, provider)
            _change(records, folder, item, approved, via)
            if draft.act == "extend" and made is not None and approved.target is not None:
                extension = _extension(found, item, approved.target, now)
                if extension is not None:
                    made.append(extension)
        elif record is not None and record.draft is None and draft.effect != "answer":
            records[item.id] = record.model_copy(update={"draft": draft})
        body: dict[str, JsonValue] = {**_body(found, records, folder, now, writes, speaker), outcome: done}
    if done:
        return AttentionAnswer(status=HTTPStatus.OK, body=body)
    body["error"] = error
    if draft.effect != "answer":
        body["draft"] = draft.shown()
    return AttentionAnswer(status=HTTPStatus.BAD_GATEWAY, body=body)


def _given(
    state: State, about: str | None, answer: Literal["accepted", "tentative", "declined"], was: str | None
) -> dict[str, object]:
    """The change that keeps one more answer given here."""
    return {} if about is None else {"given": {**state.given, about: Given(answer=answer, was=was)}}


def _approved(  # noqa: PLR0913, PLR0917 - the object, its state and what the draft was about
    item: Object, state: State, draft: Draft, now: datetime, about: str | None, was: str | None
) -> State:
    """The state once a draft was carried out: someone was told, or the invitation is answered."""
    if draft.effect == "answer":
        return state.model_copy(
            update=_given(state, about, RESPONSES["accept" if draft.act == "accept" else "tentative"], was)
        )
    if draft.effect == "decline":
        if item.mode == "meet-follow":  # the running meeting goes on, with what follows it now
            return state.model_copy(update=_given(state, about, "declined", was))
        return state.model_copy(update={"done": Done(kind="declined", at=int(now.timestamp()))})
    if draft.act in {"tell", "onmyway"}:
        return state.model_copy(update={"announced": True})
    return state.model_copy(update={"target": arrival(draft.act, draft.minutes, item, now), "told": True})


def _change(records: dict[str, _Record], folder: Path, item: Object, state: State, via: Via | None = None) -> None:
    """Keep `state` for `item`, raising its revision, when it differs; a finished object leaves a history line."""
    record = records[item.id]
    if state == record.state:
        return
    records[item.id] = record.model_copy(
        update={"state": state.model_copy(update={"rev": state.rev + 1}), "seen": "", "draft": None}
    )
    if state.done is not None:
        _history(folder, item.id, state.done, via)


def _body(  # noqa: PLR0913, PLR0917 - what `_current` takes
    found: CalendarEvents,
    records: dict[str, _Record],
    folder: Path,
    now: datetime,
    writes: Writes | None,
    speaker: Speaker | None,
) -> dict[str, JsonValue]:
    current = _current(found, records, folder, now, writes or Writes(), speaker)[0]
    return AttentionRead(object=None if current is None else for_apps(current)).model_dump(mode="json")


def _current(  # noqa: PLR0913, PLR0917 - the planner's inputs and who speaks
    found: CalendarEvents,
    records: dict[str, _Record],
    folder: Path,
    now: datetime,
    writes: Writes,
    speaker: Speaker | None = None,
) -> tuple[Object | None, Event | None]:
    """The object to serve and the meeting after its boundary, with its record brought up to date in `records`."""
    if found.provider is None:
        return None, None
    held = [record.state for record in records.values() if _acted(record.state)]
    item = plan(found.events, now, held, provider=found.provider, speaker=speaker, home=found.home)
    if item is None:
        return None, None
    seen = _seen(item)
    record = records.get(item.id)
    if record is not None:  # what was said about a next meeting that is another one now is over
        now_so = resolved(found.events, now, record.state, provider=found.provider, states=held)
        if now_so != record.state:
            record = record.model_copy(update={"state": now_so})
    if record is None:
        name, start = anchor(found.events, now, item.id, provider=found.provider, states=held) or ("", 0)
        records[item.id] = _Record(state=State(id=item.id), seen=seen, touched=now, anchor=name, start=start)
        if _inherited(records, item.id):
            return _current(found, records, folder, now, writes, speaker)  # planned again, with what the person had set
        record = records[item.id]
    elif record.seen != seen:
        # An empty `seen` follows an action, which has raised `rev` itself. A draft is for one revision only.
        rev = record.state.rev + bool(record.seen)
        state = record.state.model_copy(update={"rev": rev})
        record = record.model_copy(update={"state": state, "seen": seen, "touched": now, "draft": None})
    elif now - record.touched > TOUCH:
        record = record.model_copy(update={"touched": now})
    if item.done is not None and record.state.done is None:  # missed: the planner's word, kept once
        record = record.model_copy(update={"state": record.state.model_copy(update={"done": item.done})})
        _history(folder, item.id, item.done)
    records[item.id] = record
    event = upcoming(found.events, now, item.id, provider=found.provider, states=held)
    return _offered(item.model_copy(update={"rev": record.state.rev}), event, writes, record.state), event


def _inherited(records: dict[str, _Record], key: str) -> bool:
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


@contextmanager
def _locked(path: Path) -> Generator[None]:
    """Hold the store's lock, waiting up to `LOCK_WAIT` seconds while another request holds it.

    Yields:
        While the lock is held.

    Raises:
        HeinzelError: If the lock is foreign, or still held after the wait.
    """
    deadline = time.monotonic() + LOCK_WAIT
    held = MaintenanceLocks([path])
    while True:
        try:
            held.__enter__()
            break
        except HeinzelError as exc:
            if not isinstance(exc.__cause__, BlockingIOError) or time.monotonic() >= deadline:
                raise
            time.sleep(0.02)
    try:
        yield
    finally:
        held.__exit__(None, None, None)


@contextmanager
def _records(now: datetime) -> Generator[tuple[dict[str, _Record], Path]]:
    """The stored records by object id, written back when changed.

    Yields:
        The records and the folder they are kept in.

    Raises:
        HeinzelError: If the store is damaged, busy or unwritable.
    """
    folder = Path(Profile.selected().environment["HZ_STATE_DIR"]) / "calendar-reminders"
    path = folder / "attention.json"
    try:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        with _locked(folder / "attention.lock"):
            before = path.read_bytes() if path.exists() else b"{}"
            records = {
                key: record for key, record in _RECORDS.validate_json(before).items() if now - record.touched <= KEEP
            }
            yield records, folder
            # Without what is at its default: an hz from before a new field still reads the file.
            after = _RECORDS.dump_json(records, exclude_defaults=True)
            if after != before:
                partial = folder / f".attention.{secrets.token_hex(6)}"
                descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(after)
                partial.replace(path)
    except (OSError, ValidationError) as exc:
        msg = f"The meeting countdown's state can't be used: {type(exc).__name__}"
        raise HeinzelError(msg) from None


def _history(folder: Path, key: str, done: Done, via: Via | None = None) -> None:
    """One line per finished object: its digest, how it ended and when, and who asked; no titles."""
    descriptor = os.open(folder / "attention-history.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(
            json.dumps({"id": key, "kind": done.kind, "at": done.at, **({} if via is None else {"via": via})}) + "\n"
        )
