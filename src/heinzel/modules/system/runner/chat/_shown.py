"""A press counts for the card as its person saw it (ADR 0197).

A card may change while it is looked at: its mail got an answer from another Heinzel, a newer one took its place, or hz
looked for it meanwhile. So a card has a digest of everything it shows, a press brings back the one it saw, and where
the two differ nothing is done and the card is shown anew. A press on an answer to a mail has to bring it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.runner.chat._answered",
    "heinzel.modules.system.runner.chat._unsure",
]

import hashlib
import json
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.modules.system.runner.chat._answered import is_an_answer
from heinzel.modules.system.runner.chat._unsure import waits

if TYPE_CHECKING:
    from heinzel.modules.system.runner.chat._models import ChatAction, ChatSession

_SHOWS: Final = frozenset(
    {
        "arguments",
        "before",
        "decided",
        "does",
        "id",
        "in_sent",
        "instead",
        "letter",
        "looked",
        "more",
        "note",
        "result",
        "status",
        "values",
    }
)
_ANOTHER: Final = "This card changed since you saw it, so nothing was done. Look at it again"
PRESSES: Final = frozenset({"web-session", "web-device"})
"""Who can say yes to an answer to a mail: the signed-in app and a paired device, as for a job (ADR 0194, 6)."""
FROM_ITS_CARD: Final = "An answer to a mail is sent only by you, on its card in the app"


def shown(action: "ChatAction") -> str:
    """The digest of what its card shows."""
    seen = json.dumps(action.model_dump(mode="json", include=set(_SHOWS)), sort_keys=True)
    return hashlib.sha256(seen.encode(errors="surrogatepass")).hexdigest()[:32]


def note_shown(chat: "ChatSession") -> None:
    """Give each card its person can press the digest of what it shows."""
    for action in chat.actions:
        action.shown = shown(action) if waits(action) else ""


def let_go(chat: "ChatSession") -> None:
    """Take the digest from each card nobody can press any more, so what a press answers is what a later look finds."""
    for action in chat.actions:
        if not waits(action):
            action.shown = ""


def check_seen(action: "ChatAction", seen: str | None) -> None:
    """Refuse a press on a card that is another one now than the one its person saw.

    Raises:
        HeinzelError: If it is, or a press on an answer to a mail does not say what it saw.
    """
    if seen is None and is_an_answer(action):
        raise HeinzelError(FROM_ITS_CARD)
    if seen is not None and seen != shown(action):
        raise HeinzelError(_ANOTHER)


__all__ = ["FROM_ITS_CARD", "PRESSES", "check_seen", "let_go", "note_shown", "shown"]
