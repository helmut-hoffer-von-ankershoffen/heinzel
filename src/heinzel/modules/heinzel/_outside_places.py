"""The changes a task of an outside agent prepared at connected places (ADR 0197, 0247).

Each stands on a card among the actions of the Heinzel's chat, not among the questions of its own record. So a run
keeps the ids of the cards it left, and what became of them is asked where they stand.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from types import MappingProxyType
from typing import Final

from heinzel import CurrentUser, Kernel
from heinzel.kernel import McpChatSessions
from heinzel.spec._chat_tool_contracts import AUTHENTICATION
from heinzel.spec._run_changes import Card, CardState

ASKED: Final = "“{agent}”, a program outside, asked for this."
"""What such a card says before the press."""
_ENDS: Final[Mapping[CardState, str]] = MappingProxyType(
    {
        "gone": "A change of this task went without a press, so it was not made",
        "failed": "A change of this task was pressed, and it failed",
        "unknown": "A change of this task was pressed, and nobody knows whether it was made",
    }
)


def _cards(kernel: Kernel, session: str) -> list[Card]:
    if not kernel.provides(McpChatSessions):
        return []
    with kernel.resolve(CurrentUser).local_read(AUTHENTICATION):
        return kernel.resolve(McpChatSessions).cards(session)


def left_by(kernel: Kernel, session: str, run_id: str) -> list[str]:
    """The cards this run left, by their ids."""
    return [card.card for card in _cards(kernel, session) if card.run.endswith(f"/{run_id}")]


def placed(kernel: Kernel, session: str, cards: Collection[str]) -> list[Card]:
    """How those of `cards` stand that are about a place; the id of a question in the record has no `/`."""
    mine = {each for each in cards if "/" in each}
    return [card for card in _cards(kernel, session) if card.card in mine] if mine else []


def pressed_at(cards: Sequence[Card]) -> dict[str, tuple[bool, datetime]]:
    """What the person said to these and when, by the card."""
    return {
        card.card: (card.state != "refused", card.decided)
        for card in cards
        if card.decided is not None and card.state not in {"waits", "gone"}
    }


def not_made(cards: Sequence[Card], since: datetime | None = None) -> dict[CardState, str]:
    """How the changes ended that were not surely made, in hz's words; only those that ended after `since`.

    One that a later card of the same task took the place of is no news.
    """
    newer = {card.proposed for card in cards}
    return {
        card.state: _ENDS[card.state]
        for card in cards
        if card.state in _ENDS
        and card.decided is not None
        and (since is None or card.decided > since)
        and not (card.state == "gone" and card.decided in newer)
    }


__all__ = ["ASKED", "left_by", "not_made", "placed", "pressed_at"]
