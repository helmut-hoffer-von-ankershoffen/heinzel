"""What waits on a card counts like a question: a Heinzel that prepared something waits for its person (ADR 0197).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._heinzel_delete",
    "heinzel.modules.heinzel._senses",
    "heinzel.modules.heinzel._session_crud",
]

import logging
from collections.abc import Mapping
from typing import Final

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.kernel import McpChatSessions
from heinzel.modules.heinzel._heinzel_delete import HeinzelDeletion
from heinzel.modules.heinzel._senses import look_around
from heinzel.modules.heinzel._session_models import SessionList
from heinzel.services.core._logging import get_logger, log_event
from heinzel.spec._chat_tool_contracts import AUTHENTICATION

log = get_logger("cards")

_FIRST: Final = frozenset({"paused", "stuck"})
"""What a Heinzel's state says before that it waits for its person (`_activity.PRECEDENCE`)."""


def waiting_cards(kernel: Kernel) -> Mapping[str, int]:
    """How many cards of each Heinzel wait for a press, by its id; empty when hz can't read the cards."""
    if not kernel.provides(McpChatSessions):
        return {}
    try:
        with kernel.resolve(CurrentUser).local_read(AUTHENTICATION):
            return kernel.resolve(McpChatSessions).waiting()
    except (HeinzelError, OSError) as exc:  # whoever asks has more to say than this
        log_event(log, "heinzel.cards.unread", level=logging.WARNING, error_type=type(exc).__name__)
        return {}


def with_cards(heinzels: SessionList, kernel: Kernel) -> SessionList:
    """The list with every card that waits counted in."""
    if not heinzels.sessions or not (waiting := waiting_cards(kernel)):
        return heinzels
    return heinzels.model_copy(
        update={
            "sessions": [
                each.model_copy(
                    update={
                        "waiting_count": each.waiting_count + cards,
                        "activity": each.activity if each.activity in _FIRST else "waiting_for_you",
                    }
                )
                if (cards := waiting.get(each.session_id, 0)) and each.state != "retired"
                else each
                for each in heinzels.sessions
            ]
        }
    )


def register_session_list(module: Module) -> None:
    """Declare the list of a person's Heinzels."""

    @module.operation(private=True, audience="everyday")
    def sessions(service: HeinzelDeletion, kernel: Kernel) -> SessionList:
        """List your durable personal Heinzels, including new conversations without an approved contract."""
        look_around(kernel, service.crud)  # how they are depends on it a little, and the next look has it
        return with_cards(service.listing(), kernel)


__all__ = ["register_session_list", "waiting_cards", "with_cards"]
