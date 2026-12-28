"""When a person's message is no longer pending: its answer is written.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._turn_activity",
]

from collections.abc import Sequence
from typing import TYPE_CHECKING

from heinzel import SessionEvent
from heinzel.modules.heinzel._turn_activity import interactive_turn_id

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_models import SessionMessage


def answered(messages: "Sequence[SessionMessage]", events: Sequence[SessionEvent]) -> "list[SessionMessage]":
    """The messages, and a person's one as completed once its answer is written: it was recorded as pending."""
    replied = {event.key for event in events if event.kind == "message.replied"}
    return [
        message.model_copy(update={"status": "completed"})
        if message.role == "user"
        and message.status == "pending"
        and message.origin != "daemon"  # what asked for a run stands as it did: nobody waits for that in a terminal
        and interactive_turn_id(message.id) in replied
        else message
        for message in messages
    ]
