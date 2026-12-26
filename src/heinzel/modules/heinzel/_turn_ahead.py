"""What the first answer needs is loaded when a person opens hz, not after they press Send.

The libraries behind an answer take seconds to load and some 190 MB, so the app starts without them: a service nobody
looks at never pays for them, and a job loads them when it runs. A person who opens the page, or a chat in it, is the
first sign that somebody will ask. Then hz loads them once, in the background, and builds the chosen model without
calling it, if the chosen AI can answer at all. What fails is not said here: the answer meets the same thing and says
it.

The thread has no lower priority: whoever sends a message meanwhile waits for the very same imports, and Python lets
only one thread at a time go on.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import threading
from contextvars import copy_context
from typing import Final, Protocol

from heinzel import CurrentUser, HeinzelError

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


def load_engine() -> None:
    """Import what every answer of a chat runs on; whoever comes second waits for the rest of it only."""
    with _loading:
        from heinzel.modules.heinzel import (  # noqa: F401, PLC0415 - model execution only when a person is there
            _chat_diagnostics,
            _data_rights,
            _direct_tools,
            _engine,
            _interactive_turn,
            _reply_stream,
        )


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


def is_in_the_app(current: CurrentUser) -> bool:
    """Whether this call comes from a page or an app that a person has open."""
    try:
        return current.context().authentication in _IN_THE_APP
    except HeinzelError:  # nobody in particular asks
        return False
