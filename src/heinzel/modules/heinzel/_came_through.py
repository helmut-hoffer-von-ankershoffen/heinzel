"""Whether a message was written in another workspace of its person, and what then does not hold (ADR 0243).

What was given for an hour is for the screen it was pressed at, and commands are the hands of a Heinzel on this
computer: a chat that is open from elsewhere has neither. Everything else holds as for any message of the person.

That one answer is not all. The message stands in the talk for good, and so does the answer to it: every later answer
hears them. What they want for later is no wish that was written here. As after a stranger's words, what would stay
waits on a card then, unless the message typed here names the wish itself (`_named_wish.py`). hz keeps that as one more
word of its own in the record of such a turn, `ELSEWHERE`. It is told apart from a stranger's words: nobody else's are
in it, so a note that is written then has no mark. This file is the one place that says whose words count. Whoever
carries out what the person typed, also a plain “yes”, asks `heard_from_elsewhere` first.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._turn_activity",
]

from collections.abc import Collection, Iterable
from typing import TYPE_CHECKING, Final

from heinzel import CurrentUser
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.spec._between_chats import AUDIENCE

if TYPE_CHECKING:
    from heinzel import SessionEvent

THROUGH: Final = "through"
"""In the record of a message: the connection it came through."""
ELSEWHERE: Final = "elsewhere"
"""In the record of a turn that heard words from outside: what its person wrote at another computer."""
_OUTSIDE: Final = "outside.heard"
"""`_data_journal.STRANGER`, which needs this file."""


def said_through(repository: object) -> dict[str, str]:
    """What the record of a message says of the workspace it is written in; nothing for one that is written here."""
    current = getattr(repository, "current", None)
    if not isinstance(current, CurrentUser):
        return {}
    context = current.context()
    return {THROUGH: context.credential_id} if context.audience == AUDIENCE else {}


def came_through(accepted: "SessionEvent") -> str:
    """The connection a message came through; empty for one that was written here."""
    return str(accepted.data.get(THROUGH) or "")


def is_from_elsewhere(event: "SessionEvent") -> bool:
    """Whether this record says that its turn heard what was written at another computer, and nothing of a stranger."""
    return event.kind == _OUTSIDE and event.data.get("where") == ELSEWHERE


def turns_from_elsewhere(events: "Iterable[SessionEvent]") -> frozenset[str]:
    """The turns that answer a message from another computer, or whose talk held one."""
    found = set[str]()
    for event in events:
        if event.kind == "message.accepted" and came_through(event):
            found.add(interactive_turn_id(str(event.data.get("message_id"))))
        elif event.turn and is_from_elsewhere(event):
            found.add(event.turn)
    return frozenset(found)


def heard_from_elsewhere(events: "Iterable[SessionEvent]", turn: str | None) -> bool:
    """Whether such words are in this turn: then nothing it does for its person counts as typed here."""
    return turn is not None and turn in turns_from_elsewhere(events)


def told_from_elsewhere(
    events: "Iterable[SessionEvent]", before: "Iterable[SessionEvent]", turns: Collection[str]
) -> bool:
    """Whether a turn hears such words with its talk: the messages `before` it, and the answers of these `turns`."""
    if any(event.kind == "message.accepted" and came_through(event) for event in before):
        return True
    return not turns_from_elsewhere(events).isdisjoint(turns)


__all__ = [
    "ELSEWHERE",
    "THROUGH",
    "came_through",
    "heard_from_elsewhere",
    "is_from_elsewhere",
    "said_through",
    "told_from_elsewhere",
    "turns_from_elsewhere",
]
