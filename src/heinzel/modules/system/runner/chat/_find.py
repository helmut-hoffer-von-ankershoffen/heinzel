"""Finding a person's chats without reading every chat, and moving one that can't be read out of the way."""

import os
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NoReturn

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.modules.system.runner.chat._models import ChatSession
from heinzel.services.core._durable_state import StateUnreadableError, read_text

SESSION = "session.json"
PROPOSALS = "proposals.jsonl"
SESSION_ID_LENGTH = 16
COPIES = 9
EMPTY_GRACE = timedelta(days=1)
"""How long a chat without a message is still one to be used, not one to clear first."""


def naming(root: Path, session_id: str) -> tuple[list[tuple[Path, ChatSession]], list[tuple[str, str]]]:
    """The chats whose file names `session_id`, and the ones that name it but can't be used.

    A chat that does not name it is no concern of the search, whatever its file holds or whether it can be read.
    A folder that begins with a dot (one set aside) is never looked at.

    Returns:
        The chats found with their folders, and (folder name, why) for each that names the session but can't be
        read now, or does not fit this version (a word of a newer hz).
    """
    found: list[tuple[Path, ChatSession]] = []
    unread: list[tuple[str, str]] = []
    for path in sorted(root.glob(f"[!.]*/{SESSION}")) if root.is_dir() else []:
        try:
            text = read_text(path, "A chat") or ""
            if session_id not in text:
                continue
            found.append((path, ChatSession.model_validate_json(text)))
        except StateUnreadableError as refused:
            unread.append((path.parent.name, str(refused)))
        except ValidationError:
            unread.append((path.parent.name, "it is damaged or from a newer hz"))
    return found, unread


def bound_to(root: Path, heinzel: str, owner: str) -> list[str]:
    """The folder names of the actions chats of one of `owner`'s Heinzels; one that can't be read is left out."""
    return [
        path.parent.name
        for path, raw in naming(root, heinzel)[0]
        if raw.context is not None
        and (raw.context.kind, raw.context.ref) == ("heinzel", heinzel)
        and (raw.personal_session_id, raw.personal_owner_id) == (heinzel, owner)
    ]


def with_proposals(root: Path, owner: str) -> list[tuple[str, str]]:
    """The actions chats of all of `owner`'s Heinzels in which anything was ever proposed, each with its Heinzel."""
    return [
        (path.parent.name, raw.context.ref)
        for path, raw in naming(root, "hz-")[0]
        if raw.context is not None
        and raw.context.kind == "heinzel"
        and (raw.personal_session_id, raw.personal_owner_id) == (raw.context.ref, owner)
        and (raw.actions or (path.parent / PROPOSALS).is_file())
    ]


def unread_chat(unread: list[tuple[str, str]]) -> NoReturn:
    """Refuse, naming the chat that can't be used and what to do about it.

    Raises:
        HeinzelError: Always.
    """
    name, why = unread[0]
    msg = f"Chat {name} can't be used now ({why}). `hz chat remove {name} --set-aside` moves it away."
    raise HeinzelError(msg)


def move_aside(root: Path, session: str, load: Callable[[str], object]) -> None:
    """Rename the folder of `session` to `.ID.damaged-DATE[-n]` without reading it; a chat that can be read refuses.

    Raises:
        HeinzelError: If `session` is no id or folder, it can be read, or it can't be renamed.
    """
    if len(session) != SESSION_ID_LENGTH or any(c not in "0123456789abcdef" for c in session):
        msg = f"{session!r} is not a chat session id; `hz chat list` shows them."
        raise HeinzelError(msg)
    folder = root / session
    if not folder.is_dir():
        msg = f"There is no chat session {session}."
        raise HeinzelError(msg)
    try:
        load(session)
    except HeinzelError:
        pass  # it can't be used: that is what this is for
    else:
        msg = f"Chat session {session} can be read: `hz chat remove {session}` deletes it; --set-aside is for others."
        raise HeinzelError(msg)
    day = datetime.now(UTC).strftime("%Y%m%d")
    for number in range(1, COPIES + 1):
        target = root / f".{session}.damaged-{day}{'' if number == 1 else f'-{number}'}"
        if os.path.lexists(target):
            continue
        try:
            folder.rename(target)
        except OSError as exc:
            msg = f"Chat session {session} could not be moved away: {exc.strerror or type(exc).__name__}."
            raise HeinzelError(msg) from None
        return
    msg = f"Chat session {session} could not be moved away: too many copies of it exist."
    raise HeinzelError(msg)
