"""What the meeting countdown remembers between two requests, in two files of the reminder profile's store.

`attention.json` holds what an hz from before the choices reads: it refuses a field it does not know and could then
show no countdown at all, so going back to such a version must find only what it wrote itself. Everything newer is in
`attention-more.json`: the rest of each object's state, and the answers given here that the calendar may not say yet.
The two belong together by the object's revision; where an older hz went on alone, the newer facts are dropped.

What a newer hz put into the second file and this one does not know is not used, and stays there word for word.
"""

__lazy_modules__ = [
    "heinzel.modules.org._reminder_service",
]

import contextlib
import json
import os
import secrets
import time
from collections.abc import Callable, Generator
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
from heinzel.services.core._attention import Done, Given, State
from heinzel.services.core._attention_overlap import Picked
from heinzel.services.core._durable_state import StateUnreadableError, keep_damaged, load, read_text, refused_once
from heinzel.services.core._invitations import Known as Invited

KEEP = timedelta(days=1)
"""An object's record not served this long is dropped."""
KEEP_WEEK = timedelta(days=7)
"""How a meeting ended is kept this long, for the week's line."""
LOCK_WAIT = 2.0
"""Seconds a request waits for the store while another device's request holds it; each holds it for an instant."""
SAVE_FOR, SAVE_AGAIN = 2.0, 0.1
"""Seconds an approval tries to keep what became of it, and between two tries."""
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
class _Newer:
    """What a newer hz wrote into the second file and this one does not know, as it stands there."""

    parts: dict[str, JsonValue] = field(default_factory=dict[str, JsonValue])
    """Whole parts, by name."""
    entries: dict[str, dict[str, JsonValue]] = field(default_factory=dict[str, dict[str, JsonValue]])
    """By part, the entries this version can't read."""
    fuller: dict[str, dict[str, tuple[JsonValue, JsonValue]]] = field(
        default_factory=dict[str, dict[str, tuple[JsonValue, JsonValue]]]
    )
    """By part, the entries that say more than this version reads, each with what it reads: kept while that stays."""

    def beside(self, own: dict[str, Any]) -> dict[str, Any]:
        """This version's facts with these; what was said here of the same thing wins."""
        for part, entries in self.entries.items():
            own[part] = entries | own.get(part, {})
        for part, more in self.fuller.items():
            here = own.get(part, {})
            here.update({name: full for name, (full, read) in more.items() if here.get(name) == read})
        return self.parts | own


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
    newer: _Newer = field(default_factory=_Newer)

    def forget_week(self) -> None:
        """Nothing is kept of how the meetings ended, whoever wrote it."""
        self.week.clear()
        self.newer.entries.pop("week", None)


_RECORDS = TypeAdapter(dict[str, Record])


_SECTIONS: dict[str, TypeAdapter[Any]] = {
    "records": TypeAdapter(_More),
    "answers": TypeAdapter(Given),
    "picks": TypeAdapter(Picked),
    "week": TypeAdapter(Ran),
    "invitations": TypeAdapter(Invited),
}


def _facts_of(more: Path) -> tuple[_Facts, _Newer]:
    """The newer facts, each entry judged alone, and beside them what this build does not know, for the next save.

    A file that is no table (half of one, or no JSON at all) is kept beside it once, with its date, before that save
    makes the loss final.
    """
    raw = read_text(more, "The meeting countdown's newer facts")
    if raw is None:
        return _Facts(), _Newer()
    try:
        data: object = json.loads(raw)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        keep_damaged(more, "The meeting countdown's newer facts")
        return _Facts(), _Newer()
    table = cast("dict[str, JsonValue]", data)
    newer = _Newer(parts={name: part for name, part in table.items() if name not in _Facts.model_fields})
    found: dict[str, Any] = {}
    for section, adapter in _SECTIONS.items():
        entries = table.get(section)
        if entries is None:
            continue
        if not isinstance(entries, dict):
            keep_damaged(more, "The meeting countdown's newer facts")
            continue
        found[section] = _judged(section, adapter, entries, newer)
    reviewed = table.get("reviewed")
    if isinstance(reviewed, str):
        found["reviewed"] = reviewed
    return _Facts(**found), newer


def _judged(section: str, adapter: TypeAdapter[Any], entries: dict[str, JsonValue], newer: _Newer) -> dict[str, Any]:
    """The entries this build can read; the others, and what more they say, go to `newer`."""
    kept: dict[str, Any] = {}
    for name, entry in entries.items():
        try:
            kept[name] = adapter.validate_python(entry)
        except ValidationError:  # an answer, state or word this build does not know
            newer.entries.setdefault(section, {})[name] = entry
            continue
        found: BaseModel = kept[name]
        if isinstance(entry, dict) and not entry.keys() <= type(found).model_fields.keys():
            read: JsonValue = found.model_dump(mode="json", exclude_defaults=True)
            newer.fuller.setdefault(section, {})[name] = (entry, read)
    return kept


def _loaded(path: Path, more: Path, now: datetime) -> Store:
    records: dict[str, Record] = load(  # damaged: kept beside, and the countdown starts new
        path, "The meeting countdown's state", _RECORDS.validate_json, dict
    )
    facts, newer = _facts_of(more)
    for name, record in records.items():
        held = facts.records.get(name)
        if held is not None and held.rev == record.state.rev:
            try:
                state = State.model_validate(record.state.model_dump() | held.state)
            except ValidationError:  # its state says what this build does not know
                full = newer.fuller.get("records", {}).pop(name, None)
                whole = held.model_dump(mode="json", exclude_unset=True) if full is None else full[0]
                newer.entries.setdefault("records", {})[name] = whole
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
        newer=newer,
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
    held = store.newer.entries
    if "records" in held:  # they belong to a record as it was
        held["records"] = {name: more for name, more in held["records"].items() if _of(more, store.records.get(name))}
    if store.invitations is None:
        held.pop("invitations", None)
    both = store.newer.beside(facts.model_dump(mode="json", exclude_defaults=True))
    kept = {part: entries for part, entries in both.items() if entries or part not in held}
    return json.dumps(old).encode(), json.dumps(kept, ensure_ascii=False, separators=(",", ":")).encode()


def _of(more: JsonValue, record: Record | None) -> bool:
    """Whether a newer hz's facts are about `record` as it stands."""
    return record is not None and isinstance(more, dict) and more.get("rev") == record.state.rev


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


def history(folder: Path, key: str, done: Done, via: str | None = None) -> None:
    """One line per finished object: its digest, how it ended and when, and who asked; no titles."""
    descriptor = os.open(folder / "attention-history.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(
            json.dumps({"id": key, "kind": done.kind, "at": done.at, **({} if via is None else {"via": via})}) + "\n"
        )


def within_moments[T](save: Callable[[], T]) -> T:
    """What `save` gives, tried again for `SAVE_FOR` while the store can't be read or written.

    Raises:
        HeinzelError: If it still can't.
    """
    until = time.monotonic() + SAVE_FOR
    while True:
        try:
            return save()
        except HeinzelError:
            if time.monotonic() >= until:
                raise
        time.sleep(SAVE_AGAIN)


def forget(*, week: bool = True) -> None:
    """Nothing is kept of invitations once they are off; nor of the `week` once the countdown is off or signed out."""
    path = Path(Profile.selected().environment["HZ_STATE_DIR"]) / "calendar-reminders" / "attention-more.json"
    with contextlib.suppress(HeinzelError, OSError):  # the next read tries again
        held = path.read_bytes() if path.exists() else b""
        if b'"invitations"' in held or (week and b'"week"' in held):
            with opened(datetime.now(UTC)) as store:
                store.invitations = None
                if week:
                    store.forget_week()
