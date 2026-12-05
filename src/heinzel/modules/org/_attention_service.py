"""The meeting countdown's state and actions around the pure planner; behind the feature `attention_countdown`.

State is kept per countdown object in the reminder profile's store, beside the calendar reminders' lock. Nothing
here sends a message or writes the calendar, and there is no draft path for either yet: the core's one approve
path for drafts shares a release draft's link and cannot carry them. So `late`, `decline` and a stay-longer that
the next meeting would have to be told of are not offered in `can`.
"""

__lazy_modules__ = [
    "heinzel.modules.org._agenda",
    "heinzel.modules.org._reminder_service",
]

import json
import os
import secrets
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from heinzel import Calendar, Config, HeinzelError, Settings, Window
from heinzel.kernel import KERNEL_SECTION, CapabilityView, MaintenanceLocks, feature_enabled
from heinzel.modules.org._agenda import CALENDAR
from heinzel.modules.org._reminder_service import Profile
from heinzel.services.core._attention import (
    Act,
    AttentionAnswer,
    AttentionRead,
    CalendarEvents,
    Done,
    Object,
    State,
    plan,
)

FEATURE = "attention_countdown"
AROUND = timedelta(hours=1)
"""How far back and ahead of now the calendar is read."""
KEEP = timedelta(days=1)
"""An object's record not served this long is dropped."""
TOUCH = timedelta(hours=1)


def countdown_enabled() -> bool:
    """Whether the person's own files switch the countdown on; a project's hz.toml can't. Off when unreadable."""
    try:
        settings = Config.load(Path.home()).settings(Settings, KERNEL_SECTION)
    except (HeinzelError, OSError, ValueError):
        return False
    return feature_enabled(settings, FEATURE)


Source = Callable[[], CalendarEvents]


def clock() -> datetime:
    """The wall clock; tests replace it."""
    return datetime.now(UTC)


def read_events(calendar: Calendar, view: CapabilityView) -> CalendarEvents:
    """Read the connected calendar around `now`.

    Raises:
        HeinzelError: If the connected calendar can't be read: never a free calendar.
    """
    adapter, problem = view.serves(CALENDAR)
    if adapter is None or problem is not None:
        return CalendarEvents()
    try:
        now = clock()
        events = calendar.events(Window(since=now - AROUND, until=now + AROUND))
    except HeinzelError:
        raise
    except Exception as exc:  # noqa: BLE001 - a broken adapter is a refusal, never a free calendar
        msg = f"Reading your {adapter} calendar failed: {type(exc).__name__}"
        raise HeinzelError(msg) from None
    return CalendarEvents(provider=adapter, events=events)


class _Request(BaseModel):
    """One signed action, exactly as the clients send it."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    id: str = Field(pattern=r"^[0-9a-f]{16}$")
    rev: int = Field(ge=0)
    act: Act
    on: bool | None = None
    minutes: Literal[1, 2, 5, 10] | None = None

    @model_validator(mode="after")
    def _fields_fit_the_act(self) -> Self:
        if (self.on is not None) != (self.act in {"mute", "skip"}):
            msg = "`on` belongs to mute and skip"
            raise ValueError(msg)
        if (self.minutes is not None) != (self.act in {"extend", "late"}):
            msg = "`minutes` belongs to extend and late"
            raise ValueError(msg)
        return self


class _Record(BaseModel):
    state: State
    seen: str
    """The calendar's part of the object as last served: a change there raises `rev` too."""
    touched: datetime


_RECORDS = TypeAdapter(dict[str, _Record])


def _acted(state: State) -> bool:
    """Whether a person's action left something the planner must apply."""
    return state != State(id=state.id, rev=state.rev)


def _offered(item: Object) -> Object:
    """The object without the actions that would need a draft, for which there is no approve path yet."""
    # `gonext` is offered exactly while a next meeting with someone to tell follows the current one.
    unavailable = {"late", "decline"} | ({"extend"} if "gonext" in item.can else set[str]())
    return item.model_copy(update={"can": [act for act in item.can if act not in unavailable]})


def _seen(item: Object) -> str:
    return item.model_dump_json(include={"mode", "next_start", "current", "next"})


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
        case "gonext":
            changes = {"mode": "going", "target": kept}
        case "ended" if item.mode == "meet-follow":
            changes = {"mode": "free", "target": kept}
        case "extend":
            changes = {"target": max(item.target, instant) + (request.minutes or 0) * 60}
        case "join":
            changes = {"done": Done(kind="joined", at=instant)}
        case _:  # `ended` with nothing after it; `late` and `decline` are never offered
            changes = {"done": Done(kind="ended", at=instant)}
    return state.model_copy(update=changes)


def serve_read(source: Source) -> AttentionRead:
    """The countdown now; none while the feature is off or no calendar is connected.

    Raises:
        HeinzelError: If the connected calendar or the stored state can't be read.
    """
    if not countdown_enabled():
        return AttentionRead()
    now = clock()
    found = source()
    with _records(now) as (records, folder):
        return AttentionRead(object=_current(found, records, folder, now))


def serve_act(source: Source, body: str) -> AttentionAnswer:
    """Apply one action to the object it names, at the revision it saw; nobody is told.

    Raises:
        HeinzelError: If the calendar or the stored state can't be read or written.
    """
    if not countdown_enabled():
        return AttentionAnswer(status=HTTPStatus.NOT_FOUND, body={"error": "Not found"})
    try:
        request = _Request.model_validate_json(body)
    except ValidationError:
        return AttentionAnswer(status=HTTPStatus.BAD_REQUEST, body={"error": "The action is malformed"})
    now = clock()
    found = source()
    with _records(now) as (records, folder):
        item = _current(found, records, folder, now)
        if item is None or item.id != request.id:
            return AttentionAnswer(status=HTTPStatus.NOT_FOUND, body={"error": "Not found"})
        status = HTTPStatus.CONFLICT
        if item.rev == request.rev and request.act in item.can:
            status = HTTPStatus.OK
            record = records[item.id]
            state = _applied(item, record.state, request, now)
            if state != record.state:
                records[item.id] = record.model_copy(
                    update={"state": state.model_copy(update={"rev": state.rev + 1}), "seen": ""}
                )
                if state.done is not None:
                    _history(folder, item.id, state.done)
                item = _current(found, records, folder, now)
        answer = AttentionRead(object=item).model_dump(mode="json")
        return AttentionAnswer(status=status, body=answer)


def _current(
    found: CalendarEvents,
    records: dict[str, _Record],
    folder: Path,
    now: datetime,
) -> Object | None:
    """The object to serve, with its record brought up to date in `records`."""
    if found.provider is None:
        return None
    held = [record.state for record in records.values() if _acted(record.state)]
    item = plan(found.events, now, held, provider=found.provider)
    if item is None:
        return None
    seen = _seen(item)
    record = records.get(item.id)
    if record is None:
        record = _Record(state=State(id=item.id), seen=seen, touched=now)
    elif record.seen != seen:
        # An empty `seen` follows an action, which has raised `rev` itself.
        rev = record.state.rev + bool(record.seen)
        record = _Record(state=record.state.model_copy(update={"rev": rev}), seen=seen, touched=now)
    elif now - record.touched > TOUCH:
        record = record.model_copy(update={"touched": now})
    if item.done is not None and record.state.done is None:  # missed: the planner's word, kept once
        record = record.model_copy(update={"state": record.state.model_copy(update={"done": item.done})})
        _history(folder, item.id, item.done)
    records[item.id] = record
    return _offered(item.model_copy(update={"rev": record.state.rev}))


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
        with MaintenanceLocks([folder / "attention.lock"]):
            before = path.read_bytes() if path.exists() else b"{}"
            records = {
                key: record for key, record in _RECORDS.validate_json(before).items() if now - record.touched <= KEEP
            }
            yield records, folder
            after = _RECORDS.dump_json(records)
            if after != before:
                partial = folder / f".attention.{secrets.token_hex(6)}"
                descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(after)
                partial.replace(path)
    except (OSError, ValidationError) as exc:
        msg = f"The meeting countdown's state can't be used: {type(exc).__name__}"
        raise HeinzelError(msg) from None


def _history(folder: Path, key: str, done: Done) -> None:
    """One line per finished object: its digest, how it ended and when; no titles."""
    descriptor = os.open(folder / "attention-history.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"id": key, "kind": done.kind, "at": done.at}) + "\n")
