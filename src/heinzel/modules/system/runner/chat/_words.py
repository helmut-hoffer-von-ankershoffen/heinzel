"""How long hz keeps the words of a text a Heinzel wrote, once its person has decided about it (ADR 0197).

A text that was sent, or of which nobody knows, keeps its words for 30 days; one that was not sent, for 7. Then the
card keeps for whom, when, about what and a digest of the text, and its person may clear the words before that. What
still waits for a press keeps them, for the press runs with them.

The words lie in two files of a chat: what a run proposed, and the chat itself, which has it with what became of it.
The chat is written first. The line of the proposal is then written over where it stands, for the number of a card is
the number of its line, and a run may add one at any moment.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.runner.chat._find",
    "heinzel.modules.system.runner.chat._letter",
    "heinzel.modules.system.runner.chat._unsure",
    "heinzel.modules.system.runner.chat._waiting",
]

import contextlib
import fcntl
import hashlib
import json
import os
from collections.abc import Collection
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Final, cast

from pydantic import Field

from heinzel import HeinzelError
from heinzel.modules.system.runner.chat._find import PROPOSALS, with_proposals
from heinzel.modules.system.runner.chat._letter import without_words
from heinzel.modules.system.runner.chat._unsure import waits
from heinzel.modules.system.runner.chat._waiting import WAITS
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.modules.system.runner.chat._models import ChatAction, ChatSession
    from heinzel.modules.system.runner.chat._store import ChatStore

SENT: Final = timedelta(days=30)
"""How long the words of a text stay that went out, or may have."""
NOT_SENT: Final = timedelta(days=7)
"""The same for one that was refused, that nobody pressed, or that surely did not go out."""
_GONE: Final = b"{}"


class Cleared(BaseModel):
    """What is left of the words of a text."""

    at: datetime = Field(description="When hz cleared them.")
    digest: str = Field(description="SHA-256 of the text, in hex: it tells whether a text you have is this one.")


def _decided(action: "ChatAction") -> bool:
    """Whether it has words that no press needs any more."""
    return action.cleared is None and action.letter is not None and not (waits(action) or action.status == "running")


def _until(action: "ChatAction") -> datetime:
    """How long its words stay by themselves."""
    at = action.decided or action.proposed
    if action.status in {"done", "uncertain"}:
        return at + SENT
    return min(at, action.proposed + WAITS) + NOT_SENT  # nothing waits longer, whenever it is read that it is gone


def _clear(chat: "ChatSession", action: "ChatAction", at: datetime) -> None:
    text = action.letter.text if action.letter is not None else ""
    for said in chat.messages:
        if said.role == "action" and f"`{action.command}`" in said.text:
            said.text = f"{said.text.partition('`')[0]}`{action.id}`."
    action.cleared = Cleared(at=at, digest=hashlib.sha256(text.encode(errors="surrogatepass")).hexdigest())
    action.arguments = without_words(action)
    action.command, action.values, action.letter = "", [], None  # made anew each time the chat is read
    action.in_sent = None
    if action.status == "done":
        action.result = ""  # a server may repeat what it was given


def _write_over(path: Path, cards: Collection[str]) -> None:
    """Write over the lines of these cards; each keeps its place and its length."""
    with contextlib.suppress(FileNotFoundError), path.open("r+b") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        start = 0
        for line in handle.read().split(b"\n"):
            with contextlib.suppress(ValueError):
                if (cast("dict[str, object]", json.loads(line)) or {}).get("id") in cards:
                    handle.seek(start)
                    handle.write(_GONE.ljust(len(line)))
            start += len(line) + 1
        handle.flush()
        os.fsync(handle.fileno())


def _in_chat(store: "ChatStore", session: str, at: datetime, *, old: bool) -> int:
    """Clear in one chat what may go: all of it, or only what is `old` enough."""
    with store.locked(session) as chat:
        gone = [each for each in chat.actions if _decided(each) and (not old or _until(each) <= at)]
        for action in gone:
            _clear(chat, action, at)
        if gone:
            store.save(chat)
        if cleared := {each.id for each in chat.actions if each.cleared is not None}:
            _write_over(store.root / session / PROPOSALS, cleared)
    return len(gone)


def clear_now(store: "ChatStore", heinzel: str, at: datetime) -> None:
    """Clear the words of every text of this Heinzel that was decided."""
    for chat in store.heinzel_actions_chats(heinzel):
        _in_chat(store, chat.id, at, old=False)


def clear_old(store: "ChatStore", at: datetime) -> int:
    """Clear the words that were kept long enough, for every Heinzel of the owner; how many texts that were."""
    count = 0
    for session, _heinzel in with_proposals(store.root, store.personal_owner()):
        with contextlib.suppress(HeinzelError):  # somebody works in it, or it can't be read: the next day comes
            count += _in_chat(store, session, at, old=True)
    return count


__all__ = ["Cleared", "clear_now", "clear_old"]
