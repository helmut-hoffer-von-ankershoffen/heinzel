"""What changed in the calendar since a meeting was shown or chosen: said once, for a minute."""

__lazy_modules__ = [
    "heinzel.modules.org._attention_choosing",
]

from datetime import datetime, timedelta

from heinzel import Event
from heinzel.modules.org._attention_choosing import day_of, instead_of
from heinzel.modules.org._attention_store import Record, Store
from heinzel.services.core._attention import MOVED_FAR, CalendarEvents, Changed, anchor_of
from heinzel.services.core._meeting_events import title_of

SAID = timedelta(minutes=1)
"""How long a move or a cancellation is said."""


def naming(record: Record, event: Event | None, provider: str) -> Record:
    """The record with the next meeting it was shown with, kept as it was first seen until its change was said."""
    if event is None or record.next_anchor == (name := anchor_of(event, provider)):
        return record
    return record.model_copy(update={"next_anchor": name, "next_start": int(event.start.timestamp())})


def notice_of(found: CalendarEvents, store: Store, now: datetime) -> Changed | None:
    """The meeting shown a moment ago that moved or was cancelled since, for `SAID`; said once.

    Only a complete read says so: one that misses a calendar proves nothing.
    """
    if not found.complete or found.provider is None:
        return None
    by_name = {anchor_of(event, found.provider): event for event in found.events if event.id not in found.kept}
    records = store.records
    for key, record in records.items():
        event, start = by_name.get(record.next_anchor), record.next_start
        if event is None or start <= now.timestamp() or record.state.done is not None:
            continue
        gone = event.status.casefold() in {"cancelled", "canceled"} or event.response == "declined"
        if not gone and int(event.start.timestamp()) == start:
            continue
        since = record.said or now
        if now - since >= SAID or event.response == "declined":
            # Said long enough, or your own doing: from here on it counts as it is now.
            as_is = {"said": None, "next_start": 0 if gone else int(event.start.timestamp())}
            records[key] = record.model_copy(update=as_is)
            continue
        records[key] = record.model_copy(update={"said": since})
        return Changed(
            kind="cancelled" if gone else "moved",
            title=title_of(event),
            start=None if gone else int(event.start.timestamp()),
            was=start,
            instead=instead_of(day_of(found, store), store, record.next_anchor),
        )
    return _unchosen(found, store, by_name, now)


def _unchosen(found: CalendarEvents, store: Store, events: dict[str, Event], now: datetime) -> Changed | None:
    """The chosen meeting was cancelled or moved away, so another one counts again: said for `SAID`, then forgotten."""
    for name, held in list(store.picks.items()):
        event = events.get(name)
        if event is None or held.start <= now.timestamp():
            continue
        gone = event.status.casefold() in {"cancelled", "canceled"} or event.response == "declined"
        start = int(event.start.timestamp())
        if not gone and abs(start - held.start) <= MOVED_FAR.total_seconds():
            continue
        instead = instead_of(day_of(found, store), store, name)
        since = held.said or now.timestamp()
        if instead is None or event.response == "declined" or now.timestamp() - since >= SAID.total_seconds():
            del store.picks[name]
            continue
        store.picks[name] = held.model_copy(update={"said": since})
        return Changed(
            kind="cancelled" if gone else "moved",
            title=title_of(event),
            start=None if gone else start,
            was=held.start,
            instead=instead,
        )
    return None
