"""What waits on a card counts like a question: a Heinzel that prepared something waits for its person (ADR 0197).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import logging
from collections.abc import Mapping
from typing import Final

from heinzel import CurrentUser, HeinzelError, Kernel
from heinzel.kernel import McpChatSessions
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


__all__ = ["waiting_cards", "with_cards"]
