"""Messages an older hz accepted and could never answer: they hold up no later one, and are shown as not answered.

It took a pasted list of more than 24,000 bytes, refused it only when its turn began, and then every message behind it
because that one still waited. hz answers any message it accepts now. A chat that is locked already goes on by itself:
an acceptance says that this hz made it, so one without that word which is too long, and what came behind it, waits for
nothing. The person can send it again.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._left_turns",
    "heinzel.modules.heinzel._rewind",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_history",
    "heinzel.modules.heinzel._unanswered",
]

import contextlib
import json
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, Final

from pydantic import JsonValue

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._left_turns import left_messages as left_by_the_person
from heinzel.modules.heinzel._left_turns import queue_head
from heinzel.modules.heinzel._rewind import still_told
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_history import messages_before
from heinzel.modules.heinzel._unanswered import never_answered as of_an_agent

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._session_models import SessionMessage

ANY_LENGTH: Final = "any_length"
"""The word in an acceptance that says: this message is answered, however long it is."""
_MOST: Final = 24_000
"""So many bytes of JSON a turn that isn't a person's own hears of one message, and an older hz of any."""
_OVER: Final = frozenset({"interactive.started", "message.replied", "interactive.abandoned"})


def marked(data: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """What an acceptance says of its message, with the word for one that this hz made."""
    return data | {ANY_LENGTH: True}


def _too_long(item: dict[str, Any]) -> bool:
    return len(json.dumps(item, ensure_ascii=True).encode()) > _MOST


def refuse_too_long(item: dict[str, Any]) -> None:
    """Keep the bound of a turn that isn't a person's own.

    Raises:
        HeinzelError: If its message is longer.
    """
    if _too_long(item):
        msg = "This message is too large for the selected chat bridge; shorten it before sending"
        raise HeinzelError(msg)


def _refused(crud: "SessionCrud", session: str, event: SessionEvent) -> bool:
    """Whether an older hz refused this message whenever it was asked to answer it."""
    with contextlib.suppress(HeinzelError, OSError):
        message = crud.read_message(session, event)
        return message.status == "expired" or _too_long({"role": message.role, "text": message.text})
    return False


def never_answered(crud: "SessionCrud", session: str, events: Iterable[SessionEvent]) -> frozenset[str]:
    """The ids of the messages nobody will answer: the one that was refused, and those that waited behind it."""
    found, known = list[str](), list(events)
    over = {event.key for event in known if event.kind in _OVER}
    for event in known:
        message = event.data.get("message_id")
        if event.kind != "message.accepted" or ANY_LENGTH in event.data or not isinstance(message, str):
            continue
        if interactive_turn_id(message) not in over and (found or _refused(crud, session, event)):
            found.append(message)
    return frozenset(found)


def answerable(crud: "SessionCrud", session: str, events: list[SessionEvent]) -> list[SessionEvent]:
    """The `events` that count (`still_told`), without the acceptances of those messages."""
    events = still_told(crud, session, events)
    over = {event.key for event in events if event.kind in _OVER}
    asked = (each for each in events if each.kind == "message.accepted" and of_an_agent(each))
    ids = {str(each.data.get("message_id")) for each in asked}
    never = never_answered(crud, session, events) | {each for each in ids if interactive_turn_id(each) not in over}
    if not never:
        return events
    return [each for each in events if each.kind != "message.accepted" or each.data.get("message_id") not in never]


def said_before(
    crud: "SessionCrud", session: str, events: list[SessionEvent], accepted: SessionEvent
) -> list[SessionEvent]:
    """Each message before `accepted` with its reply; one that will never have any is not among them."""
    return messages_before(answerable(crud, session, events), accepted, crud.repository.principal_id)


def waiting_head(crud: "SessionCrud", session: str, events: list[SessionEvent]) -> SessionEvent | None:
    """The earliest message that still waits for its answer."""
    return queue_head(answerable(crud, session, events), crud.repository.principal_id)


def left_messages(
    crud: "SessionCrud", session: str, events: list[SessionEvent], page: Iterable["SessionMessage"]
) -> list[str]:
    """Those of a page's messages that were left without an answer, by the person or by an older hz."""
    never, shown = never_answered(crud, session, events), list(page)
    left = {*left_by_the_person(events, shown), *never}
    return [item.id for item in shown if item.role == "user" and item.id in left]


__all__ = [
    "ANY_LENGTH",
    "answerable",
    "left_messages",
    "marked",
    "never_answered",
    "refuse_too_long",
    "said_before",
    "waiting_head",
]
