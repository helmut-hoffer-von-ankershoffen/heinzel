"""Calendar reads for the meeting countdown that survive a glitch, an outage and a restart (ADR 0181).

Each calendar's last good read of the next day is kept, in memory and beside the countdown's state. A calendar that
fails is judged from it, however long it fails, for a day at most: its meetings are said at their start and end as they
were known, and the answer says since when it can't be read.
"""

import contextlib
import os
import secrets
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, Field, JsonValue, ValidationError

from heinzel import Calendar, Event, HeinzelError, Window
from heinzel.modules.org._agenda import CalendarSelection, SourceRead, week_sources
from heinzel.modules.org._calendar_merge import Copy, copy_key, merge_copies
from heinzel.modules.org._reminder_service import Profile
from heinzel.services.core._attention import Unread

HELD_FIELDS = frozenset(
    {
        *("id", "title", "start", "end", "all_day", "organizer", "attendees", "status", "conference_id"),
        *("conference_url", "location", "response", "organized_by_user", "rooms", "kind", "free", "private"),
        *("working_location", "ical_uid", "original_start"),
    }
)
"""What the countdown needs of an event; its notes, colours and web address are not kept."""
GOOD_FOR = timedelta(hours=24)
"""How far ahead a read reaches, and how long it is used."""
AFTER = timedelta(minutes=15)
"""A meeting is kept this long after its end."""
WRITE_EVERY = timedelta(minutes=1)
"""An unchanged calendar is written again after this long, for the time it was read."""


class _Held(BaseModel):
    at: datetime
    primary: bool = True
    events: list[dict[str, JsonValue]] = Field(default_factory=list[dict[str, JsonValue]])


class _File(BaseModel):
    calendars: dict[str, _Held] = Field(default_factory=dict[str, _Held])


def _folder() -> Path:
    return Path(Profile.selected().environment["HZ_STATE_DIR"]) / "calendar-reminders"


def _packed(event: Event) -> dict[str, JsonValue]:
    kept: dict[str, JsonValue] = event.model_dump(mode="json", include=set(HELD_FIELDS), exclude_defaults=True)
    if event.ical_uid is not None:
        kept["ical_uid"] = event.ical_uid
    if event.original_start is not None:
        kept["original_start"] = event.original_start.isoformat()
    return kept


class LastGood:
    """Each calendar's last good read, for a read that fails: a meeting never vanishes by a glitch."""

    def __init__(self, folder: Callable[[], Path] | None = _folder) -> None:
        """Start from what an hz before this one kept in `folder`; None keeps it in memory only."""
        self._folder = folder
        self._held: dict[str, _Held] | None = None
        self._written: dict[str, _Held] = {}
        self._lock = threading.Lock()

    def _all(self) -> dict[str, _Held]:
        if self._held is None:
            self._held = {}
            if self._folder is not None:
                with contextlib.suppress(OSError, ValidationError, HeinzelError):
                    self._held = _File.model_validate_json(self._path(self._folder).read_bytes()).calendars
        return self._held

    @staticmethod
    def _path(folder: Callable[[], Path]) -> Path:
        return folder() / "attention-calendars.json"

    def keep(self, adapter: str, calendar: str, copies: list[Copy], now: datetime) -> None:
        """Remember what one calendar holds for the next day."""
        name = f"{adapter}\0{calendar}"
        held = _Held(at=now, primary=any(copy[1] for copy in copies), events=[_packed(copy[2]) for copy in copies])
        with self._lock:
            found = self._all()
            found[name] = held
            before = self._written.get(name)
            if self._folder is None or (
                before is not None and before.events == held.events and now - before.at < WRITE_EVERY
            ):
                return
            self._written[name] = held
            kept = {key: one for key, one in found.items() if now - one.at < GOOD_FOR}
            with contextlib.suppress(OSError, HeinzelError):  # the next read tries again; the memory still has it
                self._write(self._path(self._folder), _File(calendars=kept))

    @staticmethod
    def _write(path: Path, held: _File) -> None:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        partial = path.with_name(f".{path.stem}.{secrets.token_hex(6)}")
        with os.fdopen(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
            handle.write(held.model_dump_json(exclude_defaults=True).encode())
        partial.replace(path)

    def of(self, adapter: str, calendar: str, now: datetime) -> tuple[datetime, list[Copy]] | None:
        """When it was read last and what it held then that is not long over; None when it was never read."""
        with self._lock:
            held = self._all().get(f"{adapter}\0{calendar}")
        if held is None:
            return None
        events = [Event.model_validate(event) for event in held.events] if now - held.at < GOOD_FOR else []
        source = calendar or None
        return held.at, [(source, held.primary, event) for event in events if event.end + AFTER > now]

    def names(self, adapter: str) -> list[str]:
        """The calendars of `adapter` that were read before."""
        with self._lock:
            return [name.partition("\0")[2] for name in self._all() if name.partition("\0")[0] == adapter]


type Steady = tuple[list[Event], list[str], bool, bool, frozenset[str], Unread | None]
"""The events, the warnings, whether any calendar is selected, whether none is missing, the ids of the kept events, and
since when a calendar can't be read."""


def read_steady(  # noqa: PLR0913, PLR0917 - what is read, from where, and what is known
    calendar: Calendar,
    window: Window,
    adapter: str,
    selection: CalendarSelection,
    last: LastGood | None,
    now: datetime,
) -> Steady:
    """`read_selected` with the last good events of a calendar that fails now, marked as kept.

    Raises:
        HeinzelError: If no calendar can be read and none was ever read; any other error of a broken adapter too.
    """
    holder = last or LastGood(None)
    ignored: set[str] = set(selection.excluded) if adapter == selection.adapter else set()
    failing: set[str | None] = set()
    since: list[datetime | None] = []

    def steady(read: list[SourceRead]) -> list[Copy]:
        fresh: list[Copy] = []
        kept: list[Copy] = []
        for source, held, warning in read:
            if warning is None:
                holder.keep(adapter, source.id, held, now)
                fresh += held
                continue
            failing.add(source.id)
            before = holder.of(adapter, source.id, now)
            since.append(None if before is None else before[0])
            kept += held if before is None else before[1]
        # The answer a calendar gives now is never overruled by what a failing one held before.
        answered = {copy_key(event) for _, _, event in fresh if event.response is not None}
        return fresh + [copy for copy in kept if copy_key(copy[2]) not in answered]

    try:
        events, sources, warnings = week_sources(calendar, window, adapter, selection, steady)
    except Exception:
        found = [holder.of(adapter, name, now) for name in holder.names(adapter) if name not in ignored]
        known = [held for held in found if held is not None]
        if not known:
            raise
        merged = [event for _, event in merge_copies(copy for _, copies in known for copy in copies)]
        oldest = int(min(at for at, _ in known).timestamp())
        return merged, [], True, True, frozenset(event.id for event in merged), Unread(since=oldest)
    plain = [Event.model_validate(event.model_dump(exclude={"calendar_id", "where"})) for event in events]
    chosen = sources is None or any(source.id not in ignored for source in sources)
    if sources is None and not warnings:
        holder.keep(adapter, "", [(None, True, event) for event in plain], now)
    ids = frozenset(event.id for event in events if event.calendar_id in failing)
    unread = None
    if since:
        times = [int(at.timestamp()) for at in since if at is not None]
        read_now = [source for source in sources or [] if source.id not in ignored and source.id not in failing]
        unread = Unread(since=min(times, default=None), every=not read_now)
    return plain, warnings, chosen, None not in since, ids, unread
