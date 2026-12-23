"""Calendar reads for the meeting countdown that survive a glitch, an outage and a restart (ADR 0181).

Each calendar's last good read of the next day is kept, in memory and beside the countdown's state. A calendar that
fails is judged from it for `GOOD_FOR`, the same for the countdown and the reminders: its meetings are said at their
start and end as they were known, and the answer says since when it can't be read.
"""

__lazy_modules__ = [
    "heinzel.modules.org._attention_store",
    "heinzel.modules.org._reminder_service",
]

import contextlib
import hashlib
import json
import os
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

from pydantic import AwareDatetime, BaseModel, ConfigDict, JsonValue

from heinzel import Calendar, Event, HeinzelError, Kernel, Window
from heinzel.kernel import CapabilityView, SignInLet
from heinzel.modules.org._agenda import CALENDAR, CalendarSelection, SourceRead, week_sources
from heinzel.modules.org._attention_store import forget
from heinzel.modules.org._calendar_merge import Copy, copy_key, merge_copies
from heinzel.modules.org._reminder_service import Profile
from heinzel.services.core._attention import Blind, CalendarEvents, Unread
from heinzel.services.core._meeting_events import has_others
from heinzel.services.core._remembered import remembered
from heinzel.services.core._reminder_look import GOOD_FOR, REACH, Source
from heinzel.spec._text import clean_text

HELD_FIELDS = frozenset(
    {
        *("id", "title", "start", "end", "all_day", "status", "conference_id", "conference_url", "location"),
        *("response", "organized_by_user", "rooms", "kind", "free", "private", "working_location"),
    }
)
"""What the countdown needs of an event, as the calendar has it; its notes, colours and web address are not kept. Of
the people only how many take part and, while the invitation is unanswered, the name of who asks: the countdown serves
it (`organizer`). No address is kept."""
FRESH = timedelta(minutes=2)
"""How old a failing calendar's last good read may be to send or move something by it."""
AFTER = timedelta(minutes=15)
"""A meeting is kept this long after its end."""
NAME_LIMIT = 40
"""Longest name of a calendar a line says."""
WRITE_EVERY = timedelta(minutes=1)
"""An unchanged calendar is written again after this long, for the time it was read."""

CLOCK_OFF = timedelta(minutes=5)
"""A read this far in the future is one that began after this one, or a clock set back a little; more is damage."""

type _Packed = dict[str, JsonValue]


class _Entry(BaseModel):
    """One calendar in the file."""

    model_config = ConfigDict(extra="forbid")
    at: AwareDatetime
    primary: bool
    events: list[_Packed]


@dataclass(frozen=True)
class _Read:
    at: datetime
    copies: list[Copy]


def _folder() -> Path:
    return Path(Profile.selected().environment["HZ_STATE_DIR"]) / "calendar-reminders"


def _packed(event: Event) -> _Packed:
    kept: _Packed = event.model_dump(mode="json", include=set(HELD_FIELDS), exclude_defaults=True)
    here = sum(guest.response != "declined" for guest in event.attendees) - (event.response is not None)
    if (others := max(here, int(has_others(event)))) > 0:
        kept["others"] = others
    if event.organizer is not None and not event.organized_by_user:
        kept["asks"] = (event.organizer.name or "") if event.response == "pending" else ""
    if event.ical_uid is not None:
        kept["uid"] = event.ical_uid
    if event.original_start is not None:
        kept["original_start"] = event.original_start.isoformat()
    return kept


def _unpacked(kept: _Packed) -> Event:
    """The event as far as it was kept; its guests are nobody in particular."""
    data = dict(kept)
    others, asks, uid = data.pop("others", 0), data.pop("asks", None), data.pop("uid", None)
    guests: list[JsonValue] = [{} for _ in range(others if isinstance(others, int) else 0)]
    if data.get("response") is not None:
        guests.append({"response": data["response"]})
    organizer: JsonValue = None if asks is None else {"name": asks or None}
    return Event.model_validate({**data, "attendees": guests, "organizer": organizer, "ical_uid": uid})


def _name(adapter: str, calendar: str) -> str:
    """A calendar by a digest: its id is often an address."""
    return hashlib.sha256(f"{adapter}\0{calendar}".encode()).hexdigest()[:16]


class LastGood:
    """Each calendar's last good read, for a read that fails: a meeting never vanishes by a glitch.

    The file holds one adapter's selected calendars, none older than `GOOD_FOR`; it is gone once nothing is in it.
    """

    def __init__(self, folder: Callable[[], Path] | None = _folder) -> None:
        """Start from what an hz before this one kept in `folder`; None keeps it in memory only."""
        self._folder = folder
        self._held: dict[str, _Read] | None = None
        self._written: dict[str, tuple[datetime, _Entry]] = {}
        self._damaged = False
        self._lock = threading.Lock()

    def _path(self) -> Path | None:
        with contextlib.suppress(HeinzelError):
            return None if self._folder is None else self._folder() / "attention-calendars.json"
        return None

    def _all(self) -> dict[str, _Read]:
        if self._held is None:
            self._held = {}
            path, latest = self._path(), datetime.now(UTC) + CLOCK_OFF
            found: object = None
            if path is not None and path.exists():
                self._damaged = True  # until all of it was understood: the next write drops the rest
                with contextlib.suppress(OSError, ValueError, RecursionError):
                    found = json.loads(path.read_bytes())
            entries = cast("dict[str, object]", found) if isinstance(found, dict) else {}
            for name, raw in entries.items():
                with contextlib.suppress(Exception):  # a damaged entry is nothing kept, whatever is wrong with it
                    entry = _Entry.model_validate(raw)
                    copies: list[Copy] = [(None, entry.primary, _unpacked(event)) for event in entry.events]
                    if entry.at <= latest:
                        self._held[name] = _Read(entry.at, copies)
                        self._written[name] = entry.at, entry
            if isinstance(found, dict) and len(self._held) == len(entries):
                self._damaged = False
        return self._held

    def keep(self, adapter: str, calendar: str, copies: list[Copy], now: datetime) -> None:
        """Remember what one calendar holds for the next day, unless a read that began later already said."""
        with self._lock:
            held, name = self._all(), _name(adapter, calendar)
            before = held.get(name)
            if before is None or not now < before.at <= now + CLOCK_OFF:
                # The read may reach further ahead than what is kept of it.
                held[name] = _Read(now, [copy for copy in copies if copy[2].start < now + REACH])

    def of(self, adapter: str, calendar: str, now: datetime) -> tuple[datetime, list[Copy]] | None:
        """When it was read last and what it held then that is not long over; None when it was never read."""
        with self._lock:
            held = self._all().get(_name(adapter, calendar))
        # Read while the clock was ahead, it may lack today's meetings: then nothing is known.
        known = held is not None and remembered(held.at, now) is not None
        return (held.at, _still(held, calendar or None, now)) if held is not None and known else None

    def whole(self, adapter: str, ignored: set[str], now: datetime) -> tuple[datetime, list[Copy]] | None:
        """What all its calendars but the `ignored` ones held, when not even their list can be read."""
        left_out = {_name(adapter, calendar) for calendar in ignored}
        with self._lock:
            reads = [read for name, read in self._all().items() if name not in left_out]
        held = [read for read in reads if remembered(read.at, now) is not None]
        if not held:
            return None
        return min(read.at for read in held), [copy for read in held for copy in _still(read, None, now)]

    def sources(self) -> dict[str, Source]:
        """Each calendar as it was read well last, by its digest."""
        with self._lock:
            return {
                name: Source(read.at, {event.id: event.start for _, _, event in read.copies})
                for name, read in self._all().items()
            }

    def tidy(self, now: datetime, only: set[tuple[str, str]] | None = None) -> None:
        """Write what is kept, without calendars other than `only` and anything older than `GOOD_FOR`.

        `now` may lie before a good read: when this one began earlier and took longer.
        """
        with self._lock:
            held = self._all()
            if only is not None:
                names = {_name(*one) for one in only}
                for name in held.keys() - names:
                    del held[name]
            entries: dict[str, _Entry] = {}
            for name, read in held.items():
                if now - read.at >= GOOD_FOR:
                    held[name] = _Read(read.at, [])
                    continue
                with contextlib.suppress(Exception):  # an event that can't be written costs the file, never the read
                    packed = [_packed(copy[2]) for copy in read.copies]
                    entries[name] = _Entry(at=read.at, primary=any(copy[1] for copy in read.copies), events=packed)
            before = {name: (entry.primary, entry.events) for name, (_, entry) in self._written.items()}
            same = before == {name: (entry.primary, entry.events) for name, entry in entries.items()}
            if (
                same
                and not self._damaged
                and all(entry.at - self._written[name][0] < WRITE_EVERY for name, entry in entries.items())
            ):
                return
            self._write(entries)

    def look_after(self, now: datetime, *, needed: bool, counting: bool = True) -> None:
        """Drop what is too old, or everything once nothing needs it; the countdown's facts unless it is `counting`."""
        if not needed:
            self.forget()
            return
        self.tidy(now)
        if not counting:
            forget()

    def forget(self) -> None:
        """Nothing is kept any more: no calendar is connected, it is signed out, or the countdown is off."""
        with self._lock:
            self._held = {}
            self._write({})
        forget()

    def _write(self, entries: dict[str, _Entry]) -> None:
        path = self._path()
        self._written = {name: (entry.at, entry) for name, entry in entries.items()}
        self._damaged = False
        if path is None:
            return
        with contextlib.suppress(OSError):  # the next read tries again; the memory still has it
            if not entries:
                path.unlink(missing_ok=True)
                return
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            partial = path.with_name(f".{path.stem}.{secrets.token_hex(6)}")
            data = {name: entry.model_dump(mode="json") for name, entry in entries.items()}
            with os.fdopen(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as handle:
                json.dump(data, handle)
            partial.replace(path)


def _still(read: _Read, calendar: str | None, now: datetime) -> list[Copy]:
    if now - read.at >= GOOD_FOR:
        return []
    return [(calendar, primary, event) for _, primary, event in read.copies if event.end + AFTER > now]


@dataclass(frozen=True)
class Steady:
    """What a read of the selected calendars gave."""

    events: list[Event]
    warnings: list[str]
    chosen: bool
    """Whether any calendar is selected."""
    complete: bool
    """Whether none is missing: read now, or kept from before."""
    kept: frozenset[str] = frozenset()
    """Ids of the events kept from before."""
    old: frozenset[str] = frozenset()
    """Those of them last read longer than `FRESH` ago."""
    blind: tuple[Blind, ...] = ()
    """The calendars that can't be read now."""

    none_read: bool = False
    """Whether no calendar could be read now."""

    @property
    def unread(self) -> Unread | None:
        """Since when a calendar can't be read; None while all can."""
        times = [one.since for one in self.blind if one.since is not None]
        return Unread(since=min(times, default=None), every=self.none_read) if self.blind else None

    def found(self, *, provider: str, home: str | None, at: datetime, until: datetime) -> CalendarEvents:
        """The read as the countdown takes it."""
        return CalendarEvents(
            provider=provider,
            events=self.events,
            home=home,
            at=at,
            until=until,
            complete=self.complete,
            kept=self.kept,
            old=self.old,
            unread=self.unread,
            blind=list(self.blind),
        )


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
    failing: dict[str | None, Blind] = {}
    stale: set[str | None] = set()

    def steady(read: list[SourceRead]) -> list[Copy]:
        fresh: list[Copy] = []
        kept: list[Copy] = []
        for source, held, warning in read:
            if warning is None:
                holder.keep(adapter, source.id, held, now)
                fresh += held
                continue
            before = holder.of(adapter, source.id, now)
            since = None if before is None else int(before[0].timestamp())
            title = " ".join(clean_text(source.title).split())[:NAME_LIMIT]
            failing[source.id] = Blind(id=_name(adapter, source.id)[:8], title=title, since=since)
            if before is not None and now - before[0] > FRESH:
                stale.add(source.id)
            kept += held if before is None else before[1]
        # The answer a calendar gives now is never overruled by what a failing one held before.
        answered = {copy_key(event) for _, _, event in fresh if event.response is not None}
        return fresh + [copy for copy in kept if copy_key(copy[2]) not in answered]

    try:
        events, sources, warnings = week_sources(calendar, window, adapter, selection, steady)
    except Exception:
        whole = holder.whole(adapter, ignored, now)
        holder.tidy(now)
        if whole is None:
            raise
        merged = [event for _, event in merge_copies(whole[1])]
        kept = frozenset(event.id for event in merged)
        old = kept if now - whole[0] > FRESH else frozenset[str]()
        every = (Blind(id=_name(adapter, "")[:8], since=int(whole[0].timestamp())),)
        return Steady(merged, [], chosen=True, complete=True, kept=kept, old=old, blind=every, none_read=True)
    plain = [
        # The two that name a date of a series are never dumped; an invitation says by them what an answer is for.
        Event.model_validate(
            event.model_dump(exclude={"calendar_id", "where"})
            | {"ical_uid": event.ical_uid, "original_start": event.original_start}
        )
        for event in events
    ]
    chosen = sources is None or any(source.id not in ignored for source in sources)
    if sources is None and not warnings:
        holder.keep(adapter, "", [(None, True, event) for event in plain], now)
    named = [""] if sources is None else [source.id for source in sources if source.id not in ignored]
    holder.tidy(now, {(adapter, name) for name in named})
    ids = frozenset(event.id for event in events if event.calendar_id in failing)
    old = frozenset(event.id for event in events if event.calendar_id in stale)
    none_read = not any(source.id not in ignored and source.id not in failing for source in sources or [])
    blind = tuple(failing.values())
    whole_day = all(one.since is not None for one in blind)
    return Steady(
        plain, warnings, chosen, complete=whole_day, kept=ids, old=old, blind=blind, none_read=none_read and bool(blind)
    )


def unless_signed_out(
    kernel: Kernel, view: CapabilityView, last: LastGood, read: Callable[[], CalendarEvents]
) -> CalendarEvents:
    """What `read` gives; a calendar that fails because its owner signed out is no longer judged from what was kept.

    Raises:
        HeinzelError: If the calendar can't be read and nothing of it is kept.
    """
    try:
        found = read()
    except HeinzelError:
        if _signed_out(kernel, view):
            last.forget()
        raise
    if found.unread is None or not _signed_out(kernel, view):
        return found
    last.forget()
    return read()


def _signed_out(kernel: Kernel, view: CapabilityView) -> bool:
    """Whether the calendar's connector says, by what this computer holds, that nobody is signed in."""
    adapter = view.serves(CALENDAR)[0]
    let = next((let for record, let in kernel.lets(SignInLet) if record.qualname == adapter), None)
    if let is None:
        return False
    try:
        return kernel.call(let.factory).status(live=False).signed_in is False
    except Exception:  # noqa: BLE001 - a connector that can't say is not signed out
        return False
