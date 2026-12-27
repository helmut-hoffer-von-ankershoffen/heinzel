"""A person's new message goes past an answer that hz was cut off in (ADR 0157).

When hz ends in the middle of an answer, the turn has a start and no end. It is never run again, for it may have done
something already, and until the person decided about it, it held up every later message. A new message is that
decision: the old one counts as left, exactly as after "Leave it". It keeps its line and "Try again", and the next
answer hears that nobody knows what of it was done.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._left_turns",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._unanswered",
]

from datetime import UTC, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Final

from pydantic import JsonValue

from heinzel import HeinzelError, SessionEvent, SessionWriter
from heinzel.modules.heinzel._left_turns import leaving
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._unanswered import never_answered

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

BEGINS_WITHIN: Final = timedelta(seconds=20)
"""How long an answer may take to begin; the chat's page waits as long before it says "Not answered"."""


def set_aside(  # noqa: PLR0913 - who left which message, and what is known of it
    writer: SessionWriter, message: str, *, owner: str, origin: str, facts: dict[str, JsonValue], newer: str = ""
) -> None:
    """Record that the person left `message` without an answer; `newer` is the message that went past it."""
    turn = interactive_turn_id(message)
    writer.append(
        "interactive.abandoned",
        key=turn,
        turn=turn,
        data={
            "message_id": message,
            "owner": owner,
            "origin": origin,
            "acknowledged": True,
            **facts,
            **({"newer_message": newer} if newer else {}),
        },
    )


def go_past(crud: "SessionCrud", session: str, request: str, origin: str) -> None:
    """Set aside what hz was cut off in before `request`, and what this kept waiting; all of it, or nothing.

    The one hz was cut off in is recorded last: should hz end between two records, the next message still finds it, and
    finishes the rest. Recorded first, nothing would be cut off any more, and what waited behind it held the chat up.

    Only for a message of the person that is about to be answered, by the turn that answers it: that turn holds the
    conversation, so none before it still runs. When something else stands before the message too, it is not answered
    now, and so it decides nothing.
    """
    repo = crud.repository
    with repo.control_writer(session) as writer:
        events = repo.control_read(session).events
        left: list[tuple[str, dict[str, JsonValue]]] = []
        for accepted, starts in _cut_off(events, request):
            message = str(accepted.data["message_id"])
            try:
                facts, _ = leaving(message, accepted, starts, partial(_expired, crud, session, accepted))
            except HeinzelError:
                return  # one that can't be left says so itself
            left.append((message, facts))
        for message, facts in reversed(left):
            set_aside(writer, message, owner=repo.principal_id, origin=origin, facts=facts, newer=request)


def _expired(crud: "SessionCrud", session: str, accepted: SessionEvent) -> bool:
    return crud.read_message(session, accepted).status == "expired"


def _cut_off(events: list[SessionEvent], request: str) -> list[tuple[SessionEvent, list[SessionEvent]]]:
    """The messages before `request` that hz began to answer and never ended, and those that waited behind them.

    None at all when one before it was never begun for another reason, or was sent a moment ago: its own answer may be
    about to begin.
    """
    ended = {event.key for event in events if event.kind in {"message.replied", "interactive.abandoned"}}
    found: list[tuple[SessionEvent, list[SessionEvent]]] = []
    for accepted in (event for event in events if event.kind == "message.accepted"):
        if accepted.key == f"message-{request}":
            break
        turn = interactive_turn_id(str(accepted.data.get("message_id")))
        if turn in ended or never_answered(accepted):
            continue
        starts = [event for event in events if event.kind == "interactive.started" and event.key == turn]
        if not starts and (not found or datetime.now(UTC) - accepted.ts < BEGINS_WITHIN):
            return []
        found.append((accepted, starts))
    return found
