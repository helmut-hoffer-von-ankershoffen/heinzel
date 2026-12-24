"""What a turn is told of the conversation before it: the earlier messages in order, and as many as fit.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._left_turns",
    "heinzel.modules.heinzel._turn_activity",
]

import json
from typing import TYPE_CHECKING

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._left_turns import heard
from heinzel.modules.heinzel._turn_activity import interactive_turn_id

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud


def messages_before(events: list[SessionEvent], accepted: SessionEvent, owner: str) -> list[SessionEvent]:
    """Each message before `accepted` with its reply, or with the record that it was set aside.

    Raises:
        HeinzelError: If an earlier message still waits for its answer, or a record of it is invalid.
    """
    earlier = [event for event in events if event.kind == "message.accepted" and event.seq < accepted.seq]
    ordered: list[SessionEvent] = []
    for incoming in earlier:
        incoming_id = incoming.data.get("message_id")
        if not isinstance(incoming_id, str):
            msg = "An earlier accepted message has an invalid identity"
            raise HeinzelError(msg)
        prior_reply = next(
            (
                event
                for event in events
                if event.kind == "message.replied" and event.key == interactive_turn_id(incoming_id)
            ),
            None,
        )
        if prior_reply is None:
            abandoned = [
                e for e in events if e.kind == "interactive.abandoned" and e.key == interactive_turn_id(incoming_id)
            ]
            if abandoned:
                if (
                    len(abandoned) != 1
                    or abandoned[0].data.get("message_id") != incoming_id
                    or abandoned[0].data.get("owner") != owner
                    or abandoned[0].data.get("origin") not in {"cli", "api-bearer", "web-session", "web-device"}
                    or not (
                        (
                            abandoned[0].data.get("unstarted") is True
                            and (
                                incoming.data.get("origin") == "daemon"
                                or (
                                    incoming.data.get("origin") in {"cli", "api-bearer", "web-session", "web-device"}
                                    and abandoned[0].data.get("expired_input") is True
                                )
                            )
                            and abandoned[0].seq > incoming.seq
                            and not any(
                                e.kind == "interactive.started" and e.key == interactive_turn_id(incoming_id)
                                for e in events
                            )
                        )
                        or (
                            abandoned[0].data.get("unstarted") is not True
                            and any(
                                e.kind == "interactive.started"
                                and e.key == interactive_turn_id(incoming_id)
                                and e.seq < abandoned[0].seq
                                and e.data.get("message_id") == incoming_id
                                for e in events
                            )
                        )
                    )
                ):
                    msg = "An earlier turn has an invalid resolution record"
                    raise HeinzelError(msg)
                ordered.extend((incoming, abandoned[0]))
                continue
            if any(
                event.kind == "interactive.started" and event.key == interactive_turn_id(incoming_id)
                for event in events
            ):
                msg = "An earlier started turn has an uncertain outcome and must be inspected first"
            else:
                msg = "An earlier accepted message must finish or be resolved first"
            raise HeinzelError(msg)
        ordered.extend((incoming, prior_reply))
    return ordered


def newest_that_fit(
    crud: "SessionCrud", session_id: str, events: list[SessionEvent], earlier: list[SessionEvent], room: int
) -> list[dict[str, str]]:
    """The newest of the earlier messages that fit into `room` bytes of JSON, oldest first."""
    history: list[dict[str, str]] = []
    remaining = room
    omitted = False
    for previous_event in reversed(earlier):
        if previous_event.kind == "interactive.abandoned":
            entry = {"role": "system", "text": heard(previous_event, events)}
            size = len(json.dumps(entry, ensure_ascii=True).encode()) + 2
            if size > remaining:
                omitted = True
                break
            history.insert(0, entry)
            remaining -= size
            continue
        item = crud.read_message(session_id, previous_event)
        if item.status == "expired":
            omitted = True
            continue
        entry = {"role": item.role, "text": item.text}
        size = len(json.dumps(entry, ensure_ascii=True).encode()) + 2
        if size > remaining:
            omitted = True
            break
        history.insert(0, entry)
        remaining -= size
    if omitted:
        history.insert(0, {"role": "system", "text": "Some earlier conversation is omitted from this turn."})
    return history
