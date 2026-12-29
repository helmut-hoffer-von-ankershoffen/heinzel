"""The cards of a Heinzel that can be read, and whether there may be others that can't (ADR 0242).

Whoever tells a person what their yes has done must not pass over a chat whose file is damaged, can't be read now or
is from a newer hz: what was done in it stays done.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.runner.chat._find",
    "heinzel.modules.system.runner.chat._models",
    "heinzel.modules.system.runner.chat._waiting",
]

import re
from pathlib import Path
from typing import TYPE_CHECKING, Final

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.modules.system.runner.chat._find import PROPOSALS, SESSION, bound_to, naming
from heinzel.modules.system.runner.chat._models import ChatSession
from heinzel.modules.system.runner.chat._waiting import card_of
from heinzel.services.core._durable_state import StateUnreadableError, read_text
from heinzel.spec._run_changes import Card

if TYPE_CHECKING:
    from heinzel.modules.system.runner.chat._store import ChatStore

_A_HEINZEL: Final = re.compile(r"hz-[0-9A-HJKMNP-TV-Z]{26}")


def _of_nobody_known(folder: Path) -> bool:
    """Whether something was proposed there and its file is too damaged to say for whom, as an empty one is."""
    try:
        text = read_text(folder / SESSION, "A chat")
    except StateUnreadableError:
        return True
    if text is None or _A_HEINZEL.search(text):
        return False
    try:
        ChatSession.model_validate_json(text)
    except ValidationError:
        return True
    return False


def readable(store: "ChatStore", heinzel: str) -> tuple[list[Card], bool]:
    """The cards of one of the owner's Heinzels that can be read, oldest first, and whether others may be left out."""
    chats: list[ChatSession] = []
    left_out = bool(naming(store.root, heinzel)[1]) or any(
        _of_nobody_known(path.parent) for path in store.root.glob(f"[!.]*/{PROPOSALS}")
    )
    for name in bound_to(store.root, heinzel, store.personal_owner()):
        try:
            chats.append(store.load(name))
        except HeinzelError:  # it was found, and can't be used all the same
            left_out = True
    return [card_of(c, action) for c in sorted(chats, key=lambda c: c.created) for action in c.actions], left_out


__all__ = ["readable"]
