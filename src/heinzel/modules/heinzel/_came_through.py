"""Whether a message was written in another workspace of its person, and what then does not hold (ADR 0243).

What was given for an hour is for the screen it was pressed at, and commands are the hands of a Heinzel on this
computer: a chat that is open from elsewhere has neither. Everything else holds as for any message of the person.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING, Final

from heinzel import CurrentUser
from heinzel.spec._between_chats import AUDIENCE

if TYPE_CHECKING:
    from heinzel import SessionEvent

THROUGH: Final = "through"
"""In the record of a message: the connection it came through."""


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


__all__ = ["THROUGH", "came_through", "said_through"]
