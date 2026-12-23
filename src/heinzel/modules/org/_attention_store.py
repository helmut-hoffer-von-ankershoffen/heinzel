"""What the meeting countdown remembers between two requests, in two files of the reminder profile's store.

`attention.json` holds what an hz from before the choices reads: it refuses a field it does not know and could then
show no countdown at all, so going back to such a version must find only what it wrote itself. Everything newer is in
`attention-more.json`: the rest of each object's state, and the answers given here that the calendar may not say yet.
The two belong together by the object's revision; where an older hz went on alone, the newer facts are dropped.
"""

__lazy_modules__ = [
    "heinzel.modules.org._reminder_service",
]

import contextlib
import json
import os
import secrets
import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

from pydantic import BaseModel, Field, JsonValue, TypeAdapter, ValidationError

from heinzel import HeinzelError
from heinzel.kernel import MaintenanceLocks
from heinzel.modules.org._attention_drafts import Draft
from heinzel.modules.org._reminder_service import Profile
from heinzel.services.core._attention import Given, State
from heinzel.services.core._attention_overlap import Picked
from heinzel.services.core._durable_state import StateUnreadableError, keep_damaged, load, read_text, refused_once
from heinzel.services.core._invitations import Known as Invited

KEEP = timedelta(days=1)
"""An object's record not served this long is dropped."""
KEEP_WEEK = timedelta(days=7)
"""How a meeting ended is kept this long, for the week's line."""
LOCK_WAIT = 2.0
"""Seconds a request waits for the store while another device's request holds it; each holds it for an instant."""
OLD_STATE = frozenset({"id", "rev", "mode", "target", "muted", "skip", "told", "done"})
OLD_DRAFT = frozenset({"id", "act", "minutes", "rev", "effect", "event", "address", "to", "subject", "text"})
"""The fields `attention.json` may hold: what 0.9.99rc30 and before wrote and read."""
OLD_ACTS = frozenset({"late", "decline", "extend", "onmyway"})


class Record(BaseModel):
    """What is remembered of one countdown object."""

    state: State
    seen: str
    """The calendar's part of the object as last served: a change there raises `rev` too."""
    touched: datetime
    draft: Draft | None = None
    """What the person was shown and may approve; taken out before it is carried out."""
    anchor: str = ""
    """A digest of the meeting without its start time, and that start: what finds the record of a moved meeting."""
    start: int = 0
    next_anchor: str = ""
    next_start: int = 0
    """The same of the meeting after it, so that one that moves or is cancelled is said."""
    said: datetime | None = None
    """Since when its move or cancellation is said."""


class _More(BaseModel):
    """The newer facts of one record, for the revision `rev` of its state."""

    rev: int = 0
    state: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue])
    draft: Draft | None = None


class Ran(BaseModel):
    """A meeting that ran: its planned times and what a click said about them, all in epoch seconds."""

    start: int
    end: int
    over: int | None = None
    """When you said it ended."""
    longer: bool = False
    """You made it longer."""
    came: int | None = None
    """When you joined it through hz."""


class _Facts(BaseModel):
    records: dict[str, _More] = Field(default_factory=dict[str, _More])
    answers: dict[str, Given] = Field(default_factory=dict[str, Given])
    picks: dict[str, Picked] = Field(default_factory=dict[str, Picked])
    week: dict[str, Ran] = Field(default_factory=dict[str, Ran])
    invitations: dict[str, Invited] | None = None
    reviewed: str = ""


@dataclass
class Store:
    """The records by object id and the answers by meeting, as one request changes them."""

    records: dict[str, Record]
    folder: Path
    answers: dict[str, Given] = field(default_factory=dict[str, Given])
    picks: dict[str, Picked] = field(default_factory=dict[str, Picked])
    """Which of several meetings at once the person goes to, by that meeting."""
    week: dict[str, Ran] = field(default_factory=dict[str, Ran])
    """How this week's meetings ended, by a digest of the meeting and its start."""
    invitations: dict[str, Invited] | None = None
    """What is known of invitations, by occurrence; None before the first read ever, which makes nothing new."""
    reviewed: str = ""
    """The day whose morning review was put away or answered."""


_RECORDS = TypeAdapter(dict[str, Record])


_SECTIONS: dict[str, TypeAdapter[Any]] = {
    "records": TypeAdapter(_More),
    "answers": TypeAdapter(Given),
    "picks": TypeAdapter(Picked),
    "week": TypeAdapter(Ran),
    "invitations": TypeAdapter(Invited),
}


def _facts_of(more: Path) -> _Facts:
    """The newer facts, each entry judged alone: one this build does not know drops that entry and no other.

    A file that does not fit (an entry dropped, or no JSON at all) is kept beside it once, with its date, before the
    next save makes the loss final.
    """
    raw = read_text(more, "The meeting countdown's newer facts")
    if raw is None:
        return _Facts()
    try:
        return _Facts.model_validate_json(raw)
    except ValidationError:
        pass  # written by a newer hz, or half a file: judge each entry
    keep_damaged(more, "The meeting countdown's newer facts")
    try:
        data: object = json.loads(raw)
    except ValueError:
        return _Facts()
    if not isinstance(data, dict):
        return _Facts()
    table = cast("dict[str, object]", data)
    found: dict[str, Any] = {}
    for section, adapter in _SECTIONS.items():
        entries = table.get(section)
        if not isinstance(entries, dict):
            continue
        kept: dict[str, Any] = {}
        for name, entry in cast("dict[str, object]", entries).items():
            try:
                kept[name] = adapter.validate_python(entry)
            except ValidationError:
                continue  # one answer, state or word this build does not know
        found[section] = kept
    reviewed = table.get("reviewed")
    if isinstance(reviewed, str):
        found["reviewed"] = reviewed
    return _Facts(**found)


def _loaded(path: Path, more: Path, now: datetime) -> Store:
    records: dict[str, Record] = load(  # damaged: kept beside, and the countdown starts new
        path, "The meeting countdown's state", _RECORDS.validate_json, dict
    )
    facts = _facts_of(more)
    for name, record in records.items():
        held = facts.records.get(name)
        if held is not None and held.rev == record.state.rev:
            try:
                state = State.model_validate(record.state.model_dump() | held.state)
            except ValidationError:
                continue
            records[name] = record.model_copy(update={"state": state, "draft": held.draft or record.draft})
    fresh = {name: record for name, record in records.items() if now - record.touched <= KEEP}
    picks = {name: held for name, held in facts.picks.items() if held.start > (now - KEEP).timestamp()}
    week = {name: held for name, held in facts.week.items() if held.end > (now - KEEP_WEEK).timestamp()}
    return Store(
        records=fresh,
        folder=path.parent,
        answers=facts.answers,
        picks=picks,
        week=week,
        invitations=facts.invitations,
        reviewed=facts.reviewed,
    )


def _split(store: Store) -> tuple[bytes, bytes]:
    """The two files' bytes: what every hz reads, and the newer facts."""
    old: dict[str, dict[str, JsonValue]] = {}
    facts = _Facts(
        answers=store.answers,
        picks=store.picks,
        week=store.week,
        invitations=store.invitations,
        reviewed=store.reviewed,
    )
    for name, record in store.records.items():
        shown: dict[str, JsonValue] = record.model_dump(mode="json", exclude_defaults=True, exclude={"state", "draft"})
        state: dict[str, JsonValue] = record.state.model_dump(mode="json", exclude_defaults=True)
        newer = {key: value for key, value in state.items() if key not in OLD_STATE}
        draft = record.draft
        known = draft is None or (
            draft.act in OLD_ACTS and draft.effect != "answer" and not (draft.who or draft.until or draft.key)
        )
        shown["state"] = {key: value for key, value in state.items() if key in OLD_STATE}
        if draft is not None and known:
            shown["draft"] = draft.model_dump(mode="json", include=set(OLD_DRAFT))
        old[name] = shown
        if newer or not known:
            facts.records[name] = _More(rev=record.state.rev, state=newer, draft=None if known else draft)
    return json.dumps(old).encode(), facts.model_dump_json(exclude_defaults=True).encode()


def _write(path: Path, data: bytes) -> None:
    if path.exists() and path.read_bytes() == data:
        return
    partial = path.with_name(f".{path.stem}.{secrets.token_hex(6)}")
    descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(data)
    partial.replace(path)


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
def opened(now: datetime, *, keep: bool = True, act: bool = False) -> Generator[Store]:
    """The store under its lock, written back when changed; with `keep` False, only looked at.

    Yields:
        The records, the answers and the folder they are kept in.

    Raises:
        HeinzelError: If the store is damaged, busy or unwritable.
        StateUnreadableError: If a click (`act`) finds the file unreadable now.
    """
    folder = Path(Profile.selected().environment["HZ_STATE_DIR"]) / "calendar-reminders"
    path, more = folder / "attention.json", folder / "attention-more.json"
    try:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        with _locked(folder / "attention.lock"):
            readable = True
            try:
                store = _loaded(path, more, now)
            except (
                StateUnreadableError
            ) as refused:  # go on with nothing in memory; the unread file is never written over
                if act:  # a click is refused: confirmed and not kept, it would be made, and told others, again
                    raise
                refused_once(refused, path)
                store, readable = Store(records={}, folder=folder), False
            yield store
            if keep and readable:
                old, facts = _split(store)
                # The newer facts first: without their record they are dropped, never the other way round.
                _write(more, facts)
                _write(path, old)
    except (OSError, ValidationError) as exc:
        msg = f"The meeting countdown's state can't be used: {type(exc).__name__}"
        raise HeinzelError(msg) from None


def forget(*, week: bool = True) -> None:
    """Nothing is kept of invitations once they are off; nor of the `week` once the countdown is off or signed out."""
    path = Path(Profile.selected().environment["HZ_STATE_DIR"]) / "calendar-reminders" / "attention-more.json"
    with contextlib.suppress(HeinzelError, OSError):  # the next read tries again
        held = path.read_bytes() if path.exists() else b""
        if b'"invitations"' in held or (week and b'"week"' in held):
            with opened(datetime.now(UTC)) as store:
                store.invitations = None
                if week:
                    store.week.clear()
