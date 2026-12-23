"""How a meeting known only from an old read of a failing calendar is served: every line says when it was read."""

__lazy_modules__ = [
    "heinzel.modules.org._attention_choosing",
]

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from heinzel.modules.org._attention_choosing import day_of, question
from heinzel.modules.org._attention_drafts import Writes
from heinzel.modules.org._attention_store import Store
from heinzel.services.core._attention import (
    CalendarEvents,
    Object,
    Running,
    ending,
    for_apps,
    start_key,
    upcoming,
)
from heinzel.services.core._attention_overlap import Overlap
from heinzel.services.core._meeting_events import title_of
from heinzel.services.core._reminder_look import GOOD_FOR


def read_since(found: CalendarEvents) -> int | None:
    """When the calendars that are known from an old read now were read, the oldest of them; None when none is.

    One that failed for longer than `GOOD_FOR` is known no more: its time is not that of the others.
    """
    now = (found.at or datetime.now(UTC)).timestamp()
    used = [one.since for one in found.blind if one.since is not None and now - one.since < GOOD_FOR.total_seconds()]
    return min(used, default=None)


def read_at(found: CalendarEvents) -> str | None:
    """`read_since` in the person's zone; with the day when that was not today."""
    since = read_since(found)
    if since is None:
        return None
    zone = ZoneInfo(found.home) if found.home else None
    at = datetime.fromtimestamp(since, UTC).astimezone(zone)
    today = (found.at or datetime.now(UTC)).astimezone(zone)
    return f"{at:%H:%M}" if at.date() == today.date() else f"{at:%a %H:%M}"


def _as_of(found: CalendarEvents) -> str | None:
    at = read_at(found)
    return None if at is None else f"as of {at}"


def dated[R: Running](found: CalendarEvents, shown: R | None) -> R | None:
    """A meeting beside the Mac's menu bar icon, whose line says when it was read, if that was a while ago."""
    kept = {(title_of(e), int(e.start.timestamp())) for e in found.events if e.id in found.kept}
    said = _as_of(found)
    if shown is None or said is None or (shown.title, shown.start) not in kept:
        return shown
    return shown.model_copy(update={"where": _joined(said, shown.where)})


def _joined(said: str, line: str | None) -> str:
    return said if line is None else f"{said} \u00b7 {line}"


def asked_about(found: CalendarEvents, store: Store, now: datetime, writes: Writes) -> Overlap | None:
    """The meetings to choose from next; one known only from an old read says so in its line."""
    asked_now = None if found.provider is None else question(day_of(found, store), store, now, writes)
    said = _as_of(found)
    if asked_now is None or said is None:
        return asked_now
    kept = {start_key(event, found.provider or "") for event in found.events if event.id in found.kept}
    options = [
        one.model_copy(update={"where": _joined(said, one.where)}) if one.id in kept else one
        for one in asked_now.options
    ]
    return asked_now.model_copy(update={"options": options})


def served(found: CalendarEvents, store: Store, item: Object, now: datetime) -> Object:
    """`item` as every app is told it. A meeting known only from an old read says so where its place is shown.

    An app without a place line for the running meeting shows it with that meeting's title. What is told to others
    never holds it: drafts are written from the object before this.
    """
    said, day = _as_of(found), day_of(found, store)
    if said is None:
        return for_apps(item)
    update: dict[str, object] = {}
    event, running = upcoming(day, now, item.id), ending(day, now, item.id)
    if item.next is not None and event is not None and event.id in found.kept:
        update["next"] = item.next.model_copy(update={"where": _joined(said, item.next.where)})
    if item.current is not None and running is not None and running.id in found.kept and item.next is None:
        update["current"] = item.current.model_copy(update={"title": f"{item.current.title} \u00b7 {said}"})
    return for_apps(item.model_copy(update=update))


def from_old(item: Object) -> str:
    """What a push adds when it speaks of a meeting known only from an old read, as its line says (`_served`)."""
    line = (item.next.where if item.next else item.current.title if item.current else None) or ""
    said = next((part for part in line.split(" \u00b7 ") if part.startswith("as of ")), None)
    return "" if said is None else f" ({said})"
