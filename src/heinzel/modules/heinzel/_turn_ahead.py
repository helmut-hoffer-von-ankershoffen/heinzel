"""What the first answer needs is loaded before a person presses Send, not after.

The libraries behind an answer take a second of processor time to load and some 65 MB. hz loads them once, in the
background, and builds the chosen model without calling it: as soon as its service runs if there is a Heinzel, for
people write within seconds after an update (not at a low priority: the thread holds Python's lock, and hz would wait
for it); else when the page, or a chat in it, is opened. It does so only when the
AI can answer at all, and a job loads them when it runs. What fails is not said here: the answer meets the same thing
and says it.

The thread has no lower priority: whoever sends a message meanwhile waits for the very same imports, and Python lets
only one thread at a time go on.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._this_mac"]

import asyncio
import threading
import time
from contextvars import copy_context
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final, Protocol

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel._this_mac import UNHURRIED, look_ahead
from heinzel.services.session._first_answer import FirstAnswer

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

_IN_THE_APP: Final = frozenset({"api-bearer", "web-session", "web-device"})
"""Who asks from an app that goes on running; a command in a terminal ends before anything loaded would help it."""


class Answers(Protocol):
    """What this needs of the chat service."""

    def access_problem(self, session: str | None = None) -> str | None:
        """Why no turn can start now."""
        ...

    def build_ahead(self, session: str | None) -> None:
        """Build the model a turn would run on, without calling it."""
        ...


_guard = threading.Lock()
_loading = threading.Lock()
_begun = False
ASKED: Final = threading.Event()
"""A turn has begun in this process: from then on it does by itself what a rehearsal would do for it."""


def load_engine() -> None:
    """Import what every answer of a chat runs on; whoever comes second waits for the rest of it only."""
    with _loading:
        from heinzel.modules.heinzel import (  # noqa: F401, PLC0415 - model execution only when a person is there
            _chat_diagnostics,  # pyright: ignore[reportUnusedImport]
            _data_rights,  # pyright: ignore[reportUnusedImport]
            _direct_tools,  # pyright: ignore[reportUnusedImport]
            _engine,  # pyright: ignore[reportUnusedImport]
            _interactive_turn,  # pyright: ignore[reportUnusedImport]
            _reply_stream,  # pyright: ignore[reportUnusedImport]
        )


def turn_begins(*, look: bool = True) -> float:
    """Somebody asks something now: nothing is rehearsed any more, and what an answer runs on is there.

    `look`: False for a job's run, which waits for the facts of its Mac (`begin_turn`).

    Returns the moment it began, by the monotonic clock.
    """
    ASKED.set()
    began = time.monotonic()
    load_engine()
    if look:
        look_ahead()  # the slow facts of its Mac, in the background: the answer waits a moment at most
    return began


async def begin_turn(*, hurried: bool) -> float:
    """The same for a turn; one that nobody waits for, a job's run, first hears how its Mac is now."""
    began = turn_begins(look=hurried)
    if not hurried:
        await asyncio.to_thread(look_ahead, UNHURRIED)
    return began


def _load(chat: Answers, session: str | None) -> bool:
    try:
        if chat.access_problem(session) is not None:
            return False
        load_engine()
        chat.build_ahead(session)
    except Exception:  # noqa: BLE001 - the turn meets the same failure, and says so
        return False
    return True


def load_ahead(chat: Answers, session: str | None = None) -> threading.Thread | None:
    """Load the engine and the model for a turn of `session` in the background; None if that is done or under way.

    Without a session it is the AI chosen in Settings. An AI that can't answer is looked at again the next time.
    """
    global _begun  # noqa: PLW0603 - once in a process
    with _guard:
        if _begun:
            return None
        _begun = True
    context = copy_context()

    def load() -> None:
        global _begun  # noqa: PLW0603 - not done: the next one who looks tries again
        if not context.run(_load, chat, session):
            _begun = False

    thread = threading.Thread(target=load, name="hz-turn-ahead", daemon=True)
    thread.start()
    return thread


class FirstAnswerOfTheLastChat(FirstAnswer):
    """Prepares for the Heinzel that somebody talked to last: each may have an AI of its own."""

    def __init__(self, chat: Answers, crud: "SessionCrud", current: CurrentUser) -> None:
        """Nothing is read before `prepare`."""
        self._chat, self._crud, self._current = chat, crud, current

    def prepare(self) -> None:
        """Begin to load, as the owner of this hz; without a Heinzel there is nothing to prepare for."""
        with self._current.local_read("daemon"):
            chats = [head for head in self._crud.repository.heads() if not head.problem]
            if chats:
                last = max(chats, key=lambda head: head.updated or datetime(1, 1, 1, tzinfo=UTC))
                load_ahead(self._chat, last.session)


def is_in_the_app(current: CurrentUser) -> bool:
    """Whether this call comes from a page or an app that a person has open."""
    try:
        return current.context().authentication in _IN_THE_APP
    except HeinzelError:  # nobody in particular asks
        return False
