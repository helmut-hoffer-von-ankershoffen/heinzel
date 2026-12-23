"""Whether what the person clicked may go out: it does exactly what was shown, by a calendar read just now (ADR 0191).

The calendar is read again for every approval. What a failing calendar held before is good enough to show a preview; for
an approval it counts for `FRESH` only. A stay-longer goes without such a calendar, once the person was shown that: one
that fails for good never keeps anybody from staying longer.

Whom a message goes to, its text, the times and what moves are bound by a digest
(`Draft.key`), never by the words of the preview: "a guest" can be somebody else by now. Where anything differs, the new
preview is shown instead, and where the calendar can't be read, the old one stays for another try. A stay-longer that
goes out without a preview is bound the same way to the line it was announced with (`Price.key`). Nothing here writes a
title, a name or an address anywhere.
"""

__lazy_modules__ = [
    "heinzel.modules.org._attention_old",
]

from datetime import datetime
from http import HTTPStatus
from typing import TYPE_CHECKING, Protocol

from heinzel import Event
from heinzel.modules.org._attention_drafts import Does, Draft, arrival, compose, longer, needs_draft
from heinzel.modules.org._attention_old import served
from heinzel.modules.org._attention_store import Store
from heinzel.modules.org._extend_preview import Longer, out_of, shown_again
from heinzel.services.core._attention import AttentionAnswer, AttentionRead, CalendarEvents, Object

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.services.core._attention import Blind

UNREAD = "Your calendar can't be read right now. Nothing was sent or changed. Try again."
WITHOUT = "{calendars} can't be read right now. Nothing was sent or changed yet. Send it to go on without {them}."
CHANGED = "This changed since you saw it. Nothing was sent yet. Look again."
MOVED = "It moved meanwhile. Nothing was answered."
ELSEWHERE = "It moved or is gone. Nothing was answered. Look in your calendar."
OUTCOME = {"decline": "declined", "answer": "answered", "message": "sent"}


class Asked(Protocol):
    """The parts of a click that say what was shown, at which revision."""

    @property
    def id(self) -> str: ...
    @property
    def rev(self) -> int: ...
    @property
    def draft(self) -> str | None: ...
    @property
    def minutes(self) -> int | None: ...
    @property
    def until(self) -> int | None: ...
    @property
    def key(self) -> str | None: ...


def approvable(act: str, item: Object) -> bool:
    """Whether a draft of `act` may go out, once it is known to do what was shown.

    A stay-longer may have one that tells nobody: shown because the line before the click said something else.
    """
    return item.done is None and act in item.can and (act == "extend" or needs_draft(act, item))


def _tells(act: str, item: Object) -> bool:
    """Whether `act` still concerns others, by a preview or, for a stay-longer, by the line above its button."""
    return needs_draft(act, item) or (act == "extend" and any(price.says for price in item.prices))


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


def unread(found: CalendarEvents, kept: Draft) -> str | None:
    """Why the message `kept` can't go out by what was read, in words; None when the read is good enough.

    Only the calendar of its own meeting counts. A stay-longer goes without a calendar that fails, see `_blinded`.
    """
    return UNREAD if kept.act != "extend" and kept.event in found.old else None


def _blinded(calendars: "list[Blind]") -> str | None:
    """The words for calendars that fail now and did not when the person was shown what goes out; None for none."""
    if not calendars:
        return None
    names = [f'The calendar "{one.title}"' if one.title else "Your calendar" for one in calendars]
    named = names[0] if len(names) == 1 else f"{len(names)} of your calendars"
    return WITHOUT.format(calendars=named, them="it" if len(names) == 1 else "them")


def kept_for(store: Store, asked: Asked, item: Object, event: Event | None) -> Draft | None:
    """The draft the approval names, if it is about `item`: its own, or that of the same meeting before it moved."""
    name = next((n for n, r in store.records.items() if r.draft is not None and r.draft.id == asked.draft), None)
    kept = None if name is None else store.records[name].draft
    if name is None or kept is None or name == item.id:
        return kept
    mine, theirs = store.records[item.id].anchor, store.records[name].anchor
    same = (event is not None and kept.event == event.id) or (bool(mine) and mine == theirs)
    return kept if same else None


def left_by(store: Store, draft: str | None) -> list[str]:
    """The ids of the meetings the draft of that id leaves alone."""
    drafts = (record.draft for record in store.records.values() if record.draft is not None)
    return next((one.left for one in drafts if one.id == draft), list[str]())


def asked_again(  # noqa: PLR0913, PLR0917 - what was read, what it is about and who asked
    found: CalendarEvents,
    store: Store,
    item: Object,
    event: Event | None,
    asked: Asked,
    now: datetime,
    does: Longer,
) -> AttentionAnswer | None:
    """The answer that keeps the message on screen instead of sending it; None when nothing speaks against it.

    None too where nothing can be shown again, so that the approval is refused as for any act no longer offered. An app
    knows this answer already: not sent, with the reason and the message to approve (the status of a refused write).
    """
    kept = kept_for(store, asked, item, event)
    # A message is for the meeting it was shown for. Offered again for the one that took its place, the second click
    # would answer that one; staying longer is about the running meeting, whichever comes next.
    if kept is None or (kept.act != "extend" and (event is None or kept.event != event.id)):
        return None
    if (error := unread(found, kept)) is None:
        mine = store.records[item.id].draft is kept
        # A calendar read a moment ago may fail now; one that has failed for longer must be on the card.
        stale = out_of(found) if kept.act == "extend" else frozenset[str]()
        failed = _blinded([one for one in found.blind if one.id in stale and one.id not in kept.without])
        if mine and kept.rev == item.rev == asked.rev and failed is None and as_shown(kept, item, event, now, does):
            return None
        does = shown_again(does, found, failed=failed is not None)
        offered = approvable(kept.act, item) and (failed is not None or _tells(kept.act, item))
        draft = drafted(kept.act, kept.minutes, item, event, now, does) if offered else None
        if draft is None:
            return None
        kept, error = draft, failed or CHANGED
        store.records[item.id] = store.records[item.id].model_copy(update={"draft": kept})
    return _shown(found, store, item, kept, error, now)


def _shown(  # noqa: PLR0913, PLR0917 - the message, why it is shown and what it is about
    found: CalendarEvents, store: Store, item: Object, draft: Draft, error: str, now: datetime
) -> AttentionAnswer:
    body: dict[str, JsonValue] = AttentionRead(object=served(found, store, item, now)).model_dump(mode="json")
    body |= {"draft": draft.shown(), "error": error, OUTCOME[draft.effect]: False}
    return AttentionAnswer(status=HTTPStatus.BAD_GATEWAY, body=body)


def at_once(  # noqa: PLR0913, PLR0917 - what was read, what it is about and who asked
    found: CalendarEvents,
    store: Store,
    item: Object,
    event: Event | None,
    asked: Asked,
    now: datetime,
    does: Longer,
) -> AttentionAnswer | None:
    """The preview a stay-longer without one shows instead of being made; None when it does just what it said.

    It said so in the line above its button: `asked` brings that line's end and digest back. None too where it can't be
    made at all, so that it is refused as any act no longer offered.
    """
    mine, theirs = store.records[item.id], store.records.get(asked.id)
    moved = item.id != asked.id
    if moved and (theirs is None or not mine.anchor or mine.anchor != theirs.anchor):
        return None
    until, (digest, *shown) = asked.until or 0, (asked.key or "").split(":")
    failed = _blinded([one for one in found.blind if one.id not in shown])
    if not moved and max(item.target, now.timestamp()) < until <= arrival("extend", asked.minutes, item, now):
        same = longer(asked.minutes or 0, item, event, now, does, until).key == digest
        if same and (failed is None or not does.tells(now)) and not needs_draft("extend", item):
            return None
    if not approvable("extend", item):
        return None
    draft = longer(asked.minutes or 0, item, event, now, shown_again(does, found, failed=failed is not None))
    store.records[item.id] = mine.model_copy(update={"draft": draft})
    return _shown(found, store, item, draft, failed or CHANGED, now)


def no_calendar() -> AttentionAnswer:
    """No calendar could be read at all, not even an old one: the app keeps what it shows, the message included."""
    return AttentionAnswer(status=HTTPStatus.SERVICE_UNAVAILABLE, body={"v": 1, "error": UNREAD})


def _covers(found: CalendarEvents | None, seen: tuple[int, int]) -> bool:
    """Whether a meeting at that time would be in `found`: every calendar was read just now, and that far."""
    if found is None or found.at is None or found.until is None or found.blind:
        return False
    return seen[0] < found.until.timestamp() and seen[1] > found.at.timestamp()


def unanswerable(
    found: CalendarEvents | None, event_id: str, response: str, seen: tuple[int, int] | None
) -> str | None:
    """Why an invitation is not answered beside the countdown, in words; None when it may be.

    `seen` are its times as the person saw them; one that isn't there any more is not answered. A Decline needs a
    calendar read just now, as an approval does; an Accept or Maybe goes to the calendar all the same (ADR 0181).
    """
    event = None if found is None else next((event for event in found.events if event.id == event_id), None)
    # Not found is not read either: a calendar that failed, or can't be asked for one event, leaves its own out.
    blind = found is None or (bool(found.blind) if event is None else event.id in found.old)
    if response == "declined" and blind:
        return UNREAD
    if event is None and seen is not None and _covers(found, seen):
        return ELSEWHERE
    if event is None or event.all_day or seen is None:
        return None
    return None if seen == (int(event.start.timestamp()), int(event.end.timestamp())) else MOVED
