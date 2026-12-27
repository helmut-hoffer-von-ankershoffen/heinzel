"""Whether Claude Code is signed out, asked before anybody writes: then the chat says so, and not each message.

Only a plain "no" counts. A Claude Code that doesn't answer in time, or in words hz can't read, may well work: the
turn finds out, as before.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Final

from heinzel.kernel import ProcessOutcome as Outcome
from heinzel.kernel import run_bounded_process as run_bounded
from heinzel.kernel._claude_code import Denial, SubscriptionDeniedError, subscription_signed_out

if TYPE_CHECKING:
    from heinzel.modules.heinzel._user_chat import UserChatService

_FRESH: Final = 10.0
"""Seconds an answer holds: a page that waits for the sign-in asks every 15."""

WAITS: Final = 1.0
"""Seconds a page waits for a new answer; then the last one counts."""
FIRST: Final = 6.0
"""Seconds it waits when there is no answer yet, a little longer than the question may take: only a page that was told
"signed out" asks again by itself."""

_lock = threading.Lock()
_asked: dict[str, tuple[float, bool]] = {}
_asking: dict[str, threading.Event] = {}


def signed_out_of_claude(executable: str, execute: Callable[..., Outcome]) -> bool:
    """Whether this Claude Code says that nobody is signed in; asked anew every ten seconds at most.

    One question is under way at a time, and once there was an answer nobody waits longer than a moment for the next: a
    slow Claude Code would hold up every chat that opens.
    """
    if execute is not run_bounded:  # a test double always runs
        return subscription_signed_out(Path(executable), execute)
    with _lock:
        known = _asked.get(executable)
        if known is not None and time.monotonic() - known[0] < _FRESH:
            return known[1]
        there = _asking.get(executable)
        if there is None:
            there = threading.Event()
            thread = threading.Thread(target=_ask, args=(executable, execute, there), name="hz-sign-in", daemon=True)
            try:
                thread.start()
                _asking[executable] = there
            except RuntimeError:  # no room for another thread: the next page asks
                there.set()
    there.wait(FIRST if known is None else WAITS)
    with _lock:
        known = _asked.get(executable)
        return known is not None and known[1]


def _ask(executable: str, execute: Callable[..., Outcome], there: threading.Event) -> None:
    try:
        out = subscription_signed_out(Path(executable), execute)
        with _lock:
            _asked[executable] = (time.monotonic(), out)
    finally:
        with _lock:
            _asking.pop(executable, None)
        there.set()


def claude_problem(chat: "UserChatService", session: str) -> str | None:
    """Why a chat that runs on Claude Code can't be answered now: nobody is signed in there. None otherwise.

    Raises:
        HeinzelError: If the chat doesn't run on Claude Code, or its settings don't hold for a subscription.
    """
    _limits, runner = chat.selected(session)
    found = chat.which(runner.claude_executable)
    execute = chat._execute  # noqa: SLF001 # pyright: ignore[reportPrivateUsage]
    if found is None or not signed_out_of_claude(found, execute):
        return None
    return str(SubscriptionDeniedError(Denial.LOGIN_UNCONFIRMED))
