"""Whether what the person approved may go out: it does exactly what was shown, by a calendar read just now (ADR 0191).

The calendar is read again for every approval. What a failing calendar held before is good enough to show a preview; for
an approval it counts for `FRESH` only. Whom a message goes to, its text, the times and what moves are bound by a digest
(`Draft.key`), never by the words of the preview: "a guest" can be somebody else by now. Where anything differs, the new
preview is shown instead, and where the calendar can't be read, the old one stays for another try. Nothing here writes a
title, a name or an address anywhere.
"""

__lazy_modules__ = [
    "heinzel.modules.org._attention_old",
]

from datetime import datetime, timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING, Protocol

from heinzel import Event
from heinzel.modules.org._attention_drafts import Does, Draft, compose, longer, needs_draft
from heinzel.modules.org._attention_old import served
from heinzel.modules.org._attention_store import Store
from heinzel.services.core._attention import AttentionAnswer, AttentionRead, CalendarEvents, Object

if TYPE_CHECKING:
    from pydantic import JsonValue

FRESH = timedelta(minutes=2)
"""How old the last good read of a calendar may be for an approval while that calendar can't be read."""
UNREAD = "Your calendar can't be read right now. Nothing was sent or changed. Try again."
ONE_UNREAD = (
    "One of your calendars can't be read right now. Nothing was sent or changed. "
    "Try again, or switch that calendar off."
)
CHANGED = "This changed since you saw it. Nothing was sent yet. Look again."
MOVED = "It moved meanwhile. Nothing was answered."
OUTCOME = {"decline": "declined", "answer": "answered", "message": "sent"}


class Asked(Protocol):
    """The parts of an approval that say which draft, at which revision."""

    @property
    def rev(self) -> int: ...
    @property
    def draft(self) -> str | None: ...


def drafted(  # noqa: PLR0913, PLR0917 - the act and what it is about
    act: str, minutes: int | None, item: Object, event: Event | None, now: datetime, does: Does, until: int = 0
) -> Draft | None:
    """The draft of `act` as it reads now; `until` is the time an earlier one promised. None without its meeting."""
    if act == "extend":
        return longer(minutes or 0, item, event, now, does, until)
    return None if event is None else compose(act, minutes, item, event, now, until)


def as_shown(kept: Draft, item: Object, event: Event | None, now: datetime, does: Does) -> bool:
    """Whether `kept` would still do exactly what the person was shown: the same people, text, times and moves."""
    if kept.until and kept.until <= now.timestamp():
        return False
    fresh = drafted(kept.act, kept.minutes, item, event, now, does, kept.until)
    return fresh is not None and bool(kept.key) and fresh.key == kept.key


def unread(found: CalendarEvents, kept: Draft, now: datetime) -> str | None:
    """Why `kept` can't go out by what was read, in words; None when the read is good enough.

    A stay-longer runs into time any of the calendars may have taken since; the rest is about one meeting.
    """
    if found.unread is None:
        return None
    old = found.unread.since is None or now.timestamp() - found.unread.since > FRESH.total_seconds()
    if kept.act == "extend":
        blind = old or not found.complete
        return None if not blind else UNREAD if found.unread.every else ONE_UNREAD
    return UNREAD if old and kept.event in found.kept else None


def kept_for(store: Store, asked: Asked, item: Object, event: Event | None) -> Draft | None:
    """The draft the approval names, if it is about `item`: its own, or that of the same meeting before it moved."""
    name = next((n for n, r in store.records.items() if r.draft is not None and r.draft.id == asked.draft), None)
    kept = None if name is None else store.records[name].draft
    if name is None or kept is None or name == item.id:
        return kept
    mine, theirs = store.records[item.id].anchor, store.records[name].anchor
    same = (event is not None and kept.event == event.id) or (bool(mine) and mine == theirs)
    return kept if same else None


def asked_again(  # noqa: PLR0913, PLR0917 - what was read, what it is about and who asked
    found: CalendarEvents,
    store: Store,
    item: Object,
    event: Event | None,
    asked: Asked,
    now: datetime,
    does: Does,
) -> AttentionAnswer | None:
    """The answer that keeps the message on screen instead of sending it; None when nothing speaks against it.

    None too where nothing can be shown again, so that the approval is refused as for any act no longer offered. An app
    knows this answer already: not sent, with the reason and the message to approve (the status of a refused write).
    """
    kept = kept_for(store, asked, item, event)
    if kept is None:
        return None
    if (error := unread(found, kept, now)) is None:
        mine = store.records[item.id].draft is kept
        if mine and kept.rev == item.rev == asked.rev and as_shown(kept, item, event, now, does):
            return None
        offered = item.done is None and kept.act in item.can and needs_draft(kept.act, item)
        draft = drafted(kept.act, kept.minutes, item, event, now, does) if offered else None
        if draft is None:
            return None
        kept, error = draft, CHANGED
        store.records[item.id] = store.records[item.id].model_copy(update={"draft": kept})
    body: dict[str, JsonValue] = AttentionRead(object=served(found, store, item, now)).model_dump(mode="json")
    body |= {"draft": kept.shown(), "error": error, OUTCOME[kept.effect]: False}
    return AttentionAnswer(status=HTTPStatus.BAD_GATEWAY, body=body)


def no_calendar() -> AttentionAnswer:
    """No calendar could be read at all, not even an old one: the app keeps what it shows, the message included."""
    return AttentionAnswer(status=HTTPStatus.SERVICE_UNAVAILABLE, body={"v": 1, "error": UNREAD})


def unanswerable(
    found: CalendarEvents | None, event_id: str, response: str, seen: tuple[int, int] | None, now: datetime
) -> str | None:
    """Why an invitation is not answered beside the countdown, in words; None when it may be.

    `seen` are its times as the person saw them. A Decline needs a calendar read just now, as an approval does; an
    Accept or Maybe goes to the calendar all the same (ADR 0181).
    """
    event = None if found is None else next((event for event in found.events if event.id == event_id), None)
    since = None if found is None or found.unread is None else found.unread.since
    old = since is None or now.timestamp() - since > FRESH.total_seconds()
    blind = found is None or (event is not None and event.id in found.kept and old)
    if response == "declined" and blind:
        return UNREAD
    if event is None or event.all_day or seen is None:
        return None
    return None if seen == (int(event.start.timestamp()), int(event.end.timestamp())) else MOVED
