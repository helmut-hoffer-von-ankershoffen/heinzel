"""How a meeting known only from an old read of a failing calendar is served: every line says when it was read."""

__lazy_modules__ = [
    "heinzel.modules.org._attention_choosing",
]

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from heinzel import Event
from heinzel.modules.org._attention_choosing import day_of, question
from heinzel.modules.org._attention_drafts import Writes
from heinzel.modules.org._attention_store import Store
from heinzel.services.core._attention import (
    CalendarEvents,
    Object,
    Running,
    beside,
    ending,
    for_apps,
    start_key,
    upcoming,
)
from heinzel.services.core._attention_next import After
from heinzel.services.core._attention_overlap import Overlap
from heinzel.services.core._meeting_events import title_of
from heinzel.services.core._meeting_words import AS_OF, age_in, without_age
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
    """`item` as every app is told it. Each meeting known only from an old read says so where it is shown.

    The next one says it with its place; the running one and the second at the same time have no place line in the apps
    and say it behind their title. What is told to others never holds it: drafts are written from the object before
    this.
    """
    at, day = read_at(found), day_of(found, store)
    if at is None:
        return for_apps(item)
    update: dict[str, object] = {}
    event, running, other = upcoming(day, now, item.id), ending(day, now, item.id), beside(day, now, item.id)
    if item.next is not None and event is not None and event.id in found.kept:
        update["next"] = item.next.model_copy(update={"where": _joined(f"as of {at}", item.next.where)})
    if item.current is not None and running is not None and running.id in found.kept:
        update["current"] = item.current.model_copy(update={"title": f"{item.current.title}{AS_OF}{at}"})
    if item.also is not None and other is not None and other.id in found.kept:
        update["also"] = item.also.model_copy(update={"title": f"{item.also.title}{AS_OF}{at}"})
    if item.after is not None and _later_is_old(found, item.after):
        update["after"] = item.after.model_copy(update={"as_of": at})
    return for_apps(item.model_copy(update=update))


def _later_is_old(found: CalendarEvents, after: After) -> bool:
    """Whether what follows is known only from an old read; that nothing does is as old as the oldest calendar."""
    later = after.tomorrow or after
    if later.start is None:
        return True

    def named(event: Event) -> bool:
        if later.title is None:
            return event.private
        place = event.working_location
        return later.title in {title_of(event), None if place is None else place.label}

    return any(
        event.id in found.kept and int(event.start.timestamp()) == later.start and named(event)
        for event in found.events
    )


def plain(item: Object) -> Object:
    """`item` with its titles as the calendar has them, for lines that say it once at their end (`from_old`)."""
    parts = {name: part for name in ("current", "also") if (part := getattr(item, name)) is not None}
    titles = {name: part.model_copy(update={"title": without_age(part.title)}) for name, part in parts.items()}
    return item.model_copy(update=titles)


def from_old(item: Object) -> str:
    """What a push adds when it speaks of a meeting known only from an old read, as `served` marks it."""
    lines = [item.next.where if item.next else None, item.current.title if item.current else None]
    if item.also is not None and (item.either is not None or item.also.own):  # else no push names it
        lines.append(item.also.title)
    age = next((age for line in lines if (age := age_in(line)) is not None), None)
    return "" if age is None else f" ({age})"
