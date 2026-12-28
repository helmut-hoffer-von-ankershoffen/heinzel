"""One set of running MCP servers for every process of this person's hz (ADR 0162).

The web service runs for days and answers the chats; each run of a job is a process of its own that lives for a minute.
So the service holds the servers, and a run asks it: over the owner-only socket that also carries the browser's calls,
in a folder of its own (`heinzel.services.core._browser_relay`). Without the service a process runs its own servers.

What goes over the line only looks. A change runs where the person's press arrives, never here: the service refuses a
tool that its server does not mark as one that only looks, whoever asks. The program or address the person said yes to
is compared by the service, with the very entry it runs the server from.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from pydantic import JsonValue

from heinzel import HeinzelError
from heinzel.services.core._browser_relay import REQUEST_LIMIT, BrowserRelay, relay
from heinzel.spec._outcomes import SaidNo
from heinzel.spec._run_changes import Seal

LIST = "list"
CALL = "call"
LOOK_SECONDS = 5.0
"""How often the line looks whether it was closed; a call is answered at once, whatever this says."""


class NotHereError(HeinzelError):
    """The service can't start or reach this server as this process could; nothing was called."""


class SharedLine(BrowserRelay):
    """The end of the line in the process that holds the servers."""

    def _run(self) -> None:
        self._socket.settimeout(LOOK_SECONDS)  # a line that is open for days wakes nobody five times a second
        super()._run()


def open_line(
    folder: Path, handle: Callable[[str, str, str, dict[str, JsonValue]], dict[str, JsonValue]]
) -> SharedLine:
    """Serve the servers of this process to the others.

    Raises:
        HeinzelError: If the socket's folder is unsafe.
        OSError: If the socket can't be bound.
    """
    return SharedLine(folder, handle)


def ask_for_list(folder: Path, server: str, *, anew: bool = False) -> bool:
    """Have the service read the list of `server` and remember it; False when no service is there.

    With `anew` it asks the server now and waits for it, also when it knows a list.

    Raises:
        NotHereError: If it can't use the server as this process might.
        HeinzelError: If the server fails.
    """
    return _asked(folder, LIST, server, "", {"anew": anew}) is not None


def ask_for_call(folder: Path, server: str, tool: str, arguments: dict[str, Any], same: Seal | None) -> str | None:
    """Have the service call `tool`, which only looks; None when no service is there or the call is too large for it.

    Raises:
        NotHereError: If it can't use the server as this process might.
        HeinzelError: If the call fails.
    """
    sealed: list[JsonValue] = [same.key.hex(), same.stamp, same.offer] if same is not None else []
    given: dict[str, JsonValue] = {"arguments": arguments, "same": sealed}
    if len(str(given)) * 2 > REQUEST_LIMIT:
        return None
    answer = _asked(folder, CALL, server, tool, given)
    if answer is None:
        return None
    text = str(answer.get("text", ""))
    return SaidNo(text) if answer.get("no") is True else text


def _asked(
    folder: Path, kind: str, server: str, tool: str, arguments: dict[str, JsonValue]
) -> dict[str, JsonValue] | None:
    answer = relay(folder, kind, server, tool, arguments)
    if answer is None or answer.get("done") is True:
        return answer
    if isinstance(answer.get("not_here"), str):
        raise NotHereError(str(answer["not_here"]))
    failed = answer.get("failed")
    msg = failed if isinstance(failed, str) else "The MCP server gave hz no answer; try again"
    raise HeinzelError(msg)


def seal_of(arguments: dict[str, JsonValue]) -> Seal | None:
    """The program or address the caller has a yes for, and the tool as it was offered, as it came over the line.

    Raises:
        HeinzelError: If it is damaged: then nothing may be called.
    """
    same = arguments.get("same")
    if same == []:
        return None
    with contextlib.suppress(ValueError, TypeError):
        key, stamp, offer = cast("list[object]", same)
        if isinstance(key, str) and isinstance(stamp, str) and stamp and isinstance(offer, str):
            return Seal(bytes.fromhex(key), stamp, offer)
    msg = "The request for an MCP server is damaged; nothing was called"
    raise HeinzelError(msg)


__all__ = ["CALL", "LIST", "NotHereError", "SharedLine", "ask_for_call", "ask_for_list", "open_line", "seal_of"]
