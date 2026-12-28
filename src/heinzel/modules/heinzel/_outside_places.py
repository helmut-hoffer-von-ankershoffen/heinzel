"""The changes a task of an outside agent prepared at connected places (ADR 0197, 0247).

Each stands on a card among the actions of the Heinzel's chat, not among the questions of its own record. So a run
keeps the ids of the cards it left, and what became of them is asked where they stand.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, NamedTuple, cast

from heinzel import CurrentUser, Kernel
from heinzel.kernel import McpChatSessions
from heinzel.spec._chat_tool_contracts import AUTHENTICATION
from heinzel.spec._run_changes import Card, CardState

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._outside_journal import Known

ASKED: Final = "“{agent}”, a program outside, asked for this."
"""What such a card says before the press."""
LOST: Final = "A change of this task can't be read any more, so nobody knows whether it was made"
NOT_DONE: Final = frozenset[CardState]({"failed", "unknown"})
"""How a change can end after a yes so that nobody may call its task done."""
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


def not_heard(known: "Known", lost: Collection[str]) -> list[str]:
    """Those of the `lost` cards that no run has begun with: until one has, the loss counts as a failure.

    When a chat was damaged nobody knows. So each run writes down which cards it could not read any more.
    """
    heard = {
        str(each)
        for run in known.runs
        if run.ended is not None
        for each in cast("list[JsonValue]", run.ended.data.get("lost") or [])
    }
    return [each for each in lost if each not in heard]


class Placed(NamedTuple):
    """How the changes of one task stand that are about a place."""

    cards: list[Card]
    lost: list[str]
    """Those nobody can read any more, by their ids: the chat they stand in is damaged, or was put away."""


def placed(kernel: Kernel, session: str, cards: Collection[str]) -> Placed:
    """How those of `cards` stand that are about a place; the id of a question in the record has no `/`.

    When a later card took the place of one, for the very same was asked for again, also by somebody else, that one
    says how the change stands. When a later run of the task wrote a letter again, only the newer text counts: the
    older one may still wait for somebody else.
    """
    mine = [each for each in cards if "/" in each]
    every = _cards(kernel, session) if mine else []
    known = {card.card: card for card in every}
    own = [known[each] for each in mine if each in known]
    found = [stands for card in own if not _written_again(card, stands := _newest(card, every), own)]
    return Placed(list({card.card: card for card in found}.values()), [each for each in mine if each not in known])


def _written_again(card: Card, stands: Card, own: Sequence[Card]) -> bool:
    """Whether a later run of the same task wrote this letter again before anybody had decided about it.

    `stands`: the card that stands for it now; `own`: those the runs of the task left.
    """
    letter = getattr(card, "letter", "")  # an older hz in memory has none
    return bool(letter) and any(
        each.proposed > card.proposed
        and each.run != card.run
        and getattr(each, "letter", "") == letter
        and (stands.decided is None or stands.decided >= each.proposed)
        for each in own
    )


def _newest(card: Card, every: Sequence[Card]) -> Card:
    """The card that stands for this one now: one that was replaced ended in the moment the newer one was made."""
    while card.state == "gone":
        later = (each for each in every if each.proposed == card.decided and each.proposed > card.proposed)
        if (newer := next(later, None)) is None:
            break
        card = newer
    return card


def pressed_at(cards: Sequence[Card]) -> dict[str, tuple[bool, datetime]]:
    """What the person said to these and when, by the card."""
    return {
        card.card: (card.state != "refused", card.decided)
        for card in cards
        if card.decided is not None and card.state not in {"waits", "gone"}
    }


def not_made(cards: Sequence[Card], since: datetime | None = None) -> dict[CardState, str]:
    """How the changes ended that were not surely made, in hz's words; only those that ended after `since`."""
    return {
        card.state: _ENDS[card.state]
        for card in cards
        if card.state in _ENDS and card.decided is not None and (since is None or card.decided > since)
    }


__all__ = [
    "ASKED",
    "LOST",
    "NOT_DONE",
    "Placed",
    "left_by",
    "not_heard",
    "not_made",
    "placed",
    "pressed_at",
]
