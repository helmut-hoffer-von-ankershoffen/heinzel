"""A chat that a person opens has the MCP servers running that its Heinzel used last (ADR 0197).

Which ones, its own record says: those it got an answer from in the last days, the newest first, without those that
are off in this chat. Whether one can be started at all is for hz's MCP client to say (`McpPlaces.wake`). Nothing is
asked of a server for it, and nothing is said when it fails: the question meets the same thing, and says it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_places",
    "heinzel.modules.heinzel._turn_words",
]

import threading
import time
from collections.abc import Iterable
from contextvars import copy_context
from datetime import UTC, datetime, timedelta
from typing import Final

from heinzel import HeinzelError, SessionEvent
from heinzel.kernel import Kernel
from heinzel.modules.heinzel._chat_places import off_here, servers_of
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired
from heinzel.modules.heinzel._turn_words import activity_name
from heinzel.services.session._tool_places import McpPlaces

MOST: Final = 3
"""How many servers are started for one chat."""
RECENT: Final = timedelta(days=7)
"""How long ago a server was used at most, to be started for a chat that is opened."""
AGAIN: Final = 300.0
"""Seconds until the same chat is looked at once more: the page asks anew each time its window comes to the front."""

_guard = threading.Lock()
_looked: dict[str, float] = {}


def used_last(events: Iterable[SessionEvent], now: datetime) -> list[str]:
    """The servers this Heinzel got an answer from lately, by their names among its tools, the newest first."""
    names: dict[str, None] = {}
    for event in reversed(list(events)):
        if event.ts < now - RECENT or len(names) == MOST:
            break
        tool, about = event.data.get("tool"), event.data.get("about")
        if event.kind != "interactive.tool" or event.data.get("status") != "completed" or not isinstance(about, str):
            continue
        server, _, name = about.partition(" ")
        if server != "hz" and activity_name(f"mcp__{server}__{name}") == tool:  # else it says what was searched for
            names[server] = None
    return list(names)


def _wake(kernel: Kernel, crud: SessionCrud, session: str) -> None:
    try:
        events = crud.repository.control_read(session).events
        if is_retired(events):
            return
        off = servers_of(kernel, off_here(events))
        if names := frozenset(used_last(events, datetime.now(UTC))) - off:
            kernel.resolve(McpPlaces).wake(names)
    except (HeinzelError, OSError):
        return  # the question meets the same thing, and says it


def wake_servers(kernel: Kernel, crud: SessionCrud, session: str) -> threading.Thread | None:
    """Start in the background what the Heinzel of `session` used last; None if that was looked at a moment ago."""
    if not kernel.provides(McpPlaces):
        return None
    now = time.monotonic()
    with _guard:
        if now - _looked.get(session, -AGAIN) < AGAIN:
            return None
        _looked[session] = now
    context = copy_context()
    thread = threading.Thread(target=context.run, args=(_wake, kernel, crud, session), name="hz-servers", daemon=True)
    thread.start()
    return thread


__all__ = ["AGAIN", "MOST", "RECENT", "used_last", "wake_servers"]
