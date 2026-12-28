"""Take the chats of one Heinzel away when it is deleted for good (ADR 0148).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.runner.chat._models",
]

import contextlib
import json
import re
import shutil
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, cast

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.modules.system.runner.chat._models import ChatSession
from heinzel.modules.system.runner.chat._store import LOCK, SESSION, ChatStore
from heinzel.modules.system.runner.chat._store import _private_dir as private_dir  # pyright: ignore[reportPrivateUsage]
from heinzel.services.session._chat_services import DamagedChat, PersonalChatRemoval

_SET_ASIDE: Final = ".damaged-"
"""In the name of a chat that was moved away because it can't be read (`_find.move_aside`)."""
_HEINZEL: Final = re.compile(r"hz-[0-9A-HJKMNP-TV-Z]{26}")
_NOBODY: Final = ""
_BINDING: Final = "personal_session_id"
_MADE_WITHIN: Final = 60.0
"""So many seconds a chat may have no record yet; writing the first one takes milliseconds."""
_READ: Final = json.JSONDecoder()


class ChatRemoval(PersonalChatRemoval):
    """Removes the chats that are bound to one Heinzel."""

    def __init__(self, store: ChatStore) -> None:
        """Use the store of this person's chats."""
        self.store = store

    def remove_personal(self, session_id: str) -> int:
        """Remove the owner's chats bound to a personal Heinzel being deleted for good (ADR 0148).

        Each chat folder is first moved, under its lock, out of the chat root into `chat-removed/`, where no reader
        looks, then deleted; every call sweeps what a crash left there first, so nothing of it is orphaned. A damaged
        chat goes when what can be read of it says that it is one with this Heinzel; `damaged` names those that say
        nothing.

        Returns:
            How many chats were removed; 0 when none is left, so a resumed deletion finishes.

        Raises:
            HeinzelError: If a bound chat is busy; the deletion stays pending and is retried.
        """
        owner, removed = self.store.personal_owner(), 0
        with self.store.proposal_request_lock():
            _sweep(self._trash)
            for folder in self._folders():
                removed += self._take(folder, lambda each: _whose(each, owner) == session_id)
            _sweep(self._trash)
        return removed

    def damaged(self) -> list[DamagedChat]:
        """The chats that can't be read and don't say whose they are, so nobody can tell."""
        owner, found = self.store.personal_owner(), list[DamagedChat]()
        for each in self._folders():
            with contextlib.suppress(FileNotFoundError):  # it went meanwhile
                if _whose(each, owner) is None:
                    found.append(DamagedChat(each.name, _changed(each), str(each)))
        return found

    def remove_damaged(self, name: str) -> None:
        """Remove this one of `damaged`, which its person named, whoever it is with.

        Raises:
            HeinzelError: If it is not, or no longer, one of them, or it is busy; then nothing was removed.
        """
        owner = self.store.personal_owner()
        with self.store.proposal_request_lock():
            _sweep(self._trash)
            if not any(
                self._take(each, lambda one: _whose(one, owner) is None)
                for each in self._folders()
                if each.name == name
            ):
                msg = "Nothing was deleted: that chat is gone or can be read by now"
                raise HeinzelError(msg)
            _sweep(self._trash)

    def sweep(self) -> None:
        """Delete what was moved away when hz ended before it was deleted."""
        if self._trash.is_dir() and any(self._trash.iterdir()):
            with self.store.proposal_request_lock():
                _sweep(self._trash)

    @property
    def _trash(self) -> Path:
        return self.store.root.parent / "chat-removed"

    def _folders(self) -> list[Path]:
        root = self.store.root
        return (
            sorted(each for each in root.iterdir() if each.is_dir() and not each.is_symlink()) if root.is_dir() else []
        )

    def _take(self, folder: Path, goes: Callable[[Path], bool]) -> bool:
        """Move this chat away if it `goes`, which is asked again once nobody else can change it.

        Raises:
            HeinzelError: If it is busy.
        """
        if not goes(folder):
            return False
        with self.store.held(folder) as holding:
            if not holding:
                msg = "A chat with this Heinzel is busy right now; try again when it is done"
                raise HeinzelError(msg)
            if not goes(folder):  # somebody repaired it meanwhile
                return False
            private_dir(self._trash)
            folder.rename(self._trash / folder.name)
        return True


def _changed(folder: Path) -> datetime:
    """When something in it was written last."""
    at = folder.stat().st_mtime
    with contextlib.suppress(OSError):
        at = max((each.lstat().st_mtime for each in folder.iterdir()), default=at)
    return datetime.fromtimestamp(at, UTC)


def _whose(folder: Path, owner: str) -> str | None:
    """The Heinzel this chat is with, or nobody; None when it is damaged and doesn't say."""
    try:
        if not (folder / SESSION).exists():
            return _whose_without_record(folder)
        content = (folder / SESSION).read_bytes()
    except OSError:
        return None
    try:
        chat = ChatSession.model_validate_json(content)
    except ValidationError:
        return _says(content)
    if chat.personal_session_id is None:  # an old chat names the Heinzel only as its context; ids are owner-unique
        return chat.context.ref if chat.context is not None else _NOBODY
    return chat.personal_session_id if chat.personal_owner_id == owner else _NOBODY


def _whose_without_record(folder: Path) -> str | None:
    """The same for a chat whose record is gone, or was never whole because hz ended while it wrote the first one.

    A chat that is being made right now looks like this for an instant, and is no damaged one.
    """
    halves = [each.read_bytes() for each in folder.glob(f".{SESSION}.*")]
    speaking = [each for each in halves if any(key == _BINDING for key, _ in _fields(each))]
    said = {_says(each) for each in speaking}
    if named := said - {_NOBODY}:  # one that contradicts itself is among them, as None
        return named.pop() if len(named) == 1 else None
    if _SET_ASIDE in folder.name:
        return None
    if said and len(speaking) == len(halves):
        return _NOBODY
    long_ago = time.time() - _MADE_WITHIN
    states = [each.lstat() for each in folder.iterdir() if each.name != LOCK]
    return None if any(each.st_size and each.st_mtime < long_ago for each in states) else _NOBODY


def _says(content: bytes) -> str | None:
    """What a damaged chat still says of whose it is; None when it doesn't, or says two things.

    Only its own field counts. An id in its title or in a message proves nothing: a chat with another Heinzel may
    speak of this one.
    """
    fields = _fields(content)
    bound = [value for key, value in fields if key == _BINDING]
    if not bound or any(each != bound[0] for each in bound):
        return None
    if isinstance(bound[0], str):
        return bound[0] if _HEINZEL.fullmatch(bound[0]) else None  # damaged itself
    contexts = [value for key, value in fields if key == "context"]
    if bound[0] is not None or len(contexts) != 1:
        return None
    if contexts[0] is None:
        return _NOBODY
    ref = cast("dict[str, object]", contexts[0]).get("ref", "") if isinstance(contexts[0], dict) else None
    return ref if isinstance(ref, str) and "\ufffd" not in ref else None


def _fields(content: bytes) -> list[tuple[str, object]]:
    """The fields of the record itself, from its start to where it breaks; those inside a field are none of them."""
    text, found = content.decode("utf-8", "replace"), list[tuple[str, object]]()
    at, mark = _next(text, 0), "{"
    with contextlib.suppress(ValueError, RecursionError):
        while text[at : at + 1] == mark:
            key, at = _READ.raw_decode(text, _next(text, at + 1))
            at = _next(text, at)
            if not isinstance(key, str) or text[at : at + 1] != ":":
                break
            value, at = _READ.raw_decode(text, _next(text, at + 1))
            found.append((key, value))
            at, mark = _next(text, at), ","
    return found


def _next(text: str, at: int) -> int:
    """The place of the next character that is no space."""
    while text[at : at + 1].isspace():
        at += 1
    return at


def _sweep(trash: Path) -> None:
    """Delete every chat folder moved aside for removal; an absent trash folder is already clean."""
    if not trash.is_dir() or trash.is_symlink():
        return
    for folder in trash.iterdir():
        if folder.is_dir() and not folder.is_symlink():
            shutil.rmtree(folder)
        else:
            folder.unlink()
