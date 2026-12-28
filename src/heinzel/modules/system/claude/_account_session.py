"""One running Claude Code that hz asks for the connectors of the person's Claude account (ADR 0216).

hz starts the person's own Claude Code, unchanged, and speaks its control protocol over the pipes: which connectors
there are (`mcp_status`) and one call of one tool (`mcp_call`). No model runs for either. hz sees no token: the sign-ins
stay in the Claude account, and Claude Code carries each call there.

What a session may do is fixed before it starts, in a private file that is gone with it: which hosts it may reach and
which tools may be called. Claude Code refuses everything else, and hz asks it to check that at each call. An API key
never reaches it, for with one Claude Code has no connectors.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.system.claude._launch"]

import contextlib
import json
import re
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, cast, override

from heinzel.modules.system.claude._client import (
    PING_TIMEOUT,
    START_TIMEOUT,
    STOP_TIMEOUT,
    McpClientError,
    NoAnswerError,
    StdioClient,
    message_of,
)
from heinzel.modules.system.claude._launch import Launch
from heinzel.services.core._claude_code import subscription_environment

ACCOUNT: Final = "claude.ai "
"""How Claude Code begins the name of each connector of the account."""
SIGN_IN: Final = "Sign in to Claude on this Mac"
UPDATE: Final = "Update Claude Code; this one can't hand its connectors to hz"
NO_ANSWER: Final = "Claude did not answer. Try again"
FORBIDDEN: Final = "Your organization does not allow this tool"
FLAGS: Final = (
    *("-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"),
    *("--restricted", "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence"),
    *("--permission-mode", "dontAsk"),
)
"""`--safe-mode` and `--strict-mcp-config`, which a chat's requests have, would take the connectors away."""
_NEEDED: Final = frozenset({"mcp_call_check_permissions_v1", "mcp_call_soft_error_result_v1"})
"""Without the first an older one would run a tool nobody allowed."""
_NOT_RUN: Final = ("The tool did not run:", "MCP server not connected:", "Not a fully-qualified", "mcp_call: ")
"""How Claude Code begins to say that a call never went out; after any other error nobody knows."""
_POLICY: Final = re.compile(r"organi[sz]ation|enterprise policy|managed (?:settings|policy)", re.IGNORECASE)
_LOOK_AGAIN: Final = 0.2
_UNSAFE: Final = re.compile(r"[^a-zA-Z0-9_-]")


class NotRunError(McpClientError):
    """Claude Code says that the call never went out."""


class ChangesNowError(NotRunError):
    """The session that was started for a look says that the tool does more than that."""


class SignedOutError(McpClientError):
    """Nobody is signed in to Claude here."""


class TooOldError(McpClientError):
    """This Claude Code can't do it."""


def called(server: str, tool: str) -> str:
    """The full name of a connector's tool, made as Claude Code makes it."""
    space = _UNSAFE.sub("_", server)
    if server.startswith(ACCOUNT):
        space = re.sub(r"_+", "_", space).strip("_")
    return f"mcp__{space}__{_UNSAFE.sub('_', tool)}"


@dataclass(frozen=True, slots=True)
class Bounds:
    """What one session may do."""

    hosts: tuple[str, ...] | None = ()
    """The addresses it may reach, each as `https://host`; None for every connector, to list them."""
    tools: tuple[str, ...] = ()
    """The full names of the tools that may be called."""

    def settings(self) -> str:
        """The same as Claude Code's settings."""
        said: dict[str, Any] = {"permissions": {"allow": list(self.tools)}}
        if self.hosts is not None:
            said["allowedMcpServers"] = [{"serverUrl": f"{host}/*"} for host in self.hosts]
        return json.dumps(said)


class AccountSession(StdioClient):
    """Claude Code, started for the connectors alone."""

    def __init__(
        self,
        program: Path,
        home: Path,
        bounds: Bounds,
        *,
        more: tuple[str, ...] = ("--tools", ""),
        note: Callable[[int], Callable[[], None]] | None = None,
    ) -> None:
        """Describe the session; `more` are its flags about models and Claude Code's own tools, of which it has none."""
        self.bounds = bounds
        self._turn: int | None = None
        """The number hz gave the one turn a session may have."""
        self._folder = tempfile.TemporaryDirectory(prefix="hz-claude-", ignore_cleanup_errors=True)
        settings = Path(self._folder.name) / "settings.json"
        settings.touch(mode=0o600)
        settings.write_text(bounds.settings())
        command = [str(program), *FLAGS, "--settings", str(settings), *more]
        environment = {**subscription_environment(), "HOME": str(home)}
        spec = Launch(transport="stdio", command=command, env=environment, cwd=Path(self._folder.name))
        super().__init__("Claude Code", spec, note)

    # The control protocol ---------------------------------------------------------------------------------------------

    @override
    def _greet(self) -> None:
        """Ask who is there.

        Raises:
            TooOldError: If this Claude Code lacks what hz needs.
            SignedOutError: If nobody is signed in.
        """
        said = self.request("initialize", {}, START_TIMEOUT)
        capabilities = said.get("capabilities")
        if not isinstance(capabilities, list) or not _NEEDED.issubset(map(str, cast("list[object]", capabilities))):
            raise TooOldError(UPDATE)
        account = said.get("account")
        if not isinstance(account, dict) or cast("dict[str, object]", account).get("tokenSource") == "none":
            raise SignedOutError(SIGN_IN)

    @override
    def _asks(self, ident: int, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "turn":
            return {"type": "user", "message": {"role": "user", "content": params["text"]}}
        return {"type": "control_request", "request_id": str(ident), "request": {**params, "subtype": method}}

    @override
    def _said(self, line: bytes) -> dict[str, Any] | None:
        message = message_of(line)
        if message is None:
            return None
        if message.get("type") == "result":
            return {"id": self._turn, "result": message}  # a turn has no number of its own on this wire
        response = message.get("response")
        if message.get("type") != "control_response" or not isinstance(response, dict):
            return None
        answer = cast("dict[str, Any]", response)
        ident = str(answer.get("request_id", ""))
        if not ident.isdecimal():
            return None
        if answer.get("subtype") != "success":
            return {"id": int(ident), "error": {"said": str(answer.get("error", ""))}}
        return {"id": int(ident), "result": answer.get("response")}

    @override
    def _refused(self, answer: dict[str, Any]) -> McpClientError:
        """What an error means, in hz's words; Claude Code's own may repeat what a connector said."""
        said = str(cast("dict[str, Any]", answer["error"]).get("said", ""))
        if not said.startswith(_NOT_RUN):  # it may have gone out, whatever else the words are about
            return NoAnswerError("Claude could not finish it")
        if _POLICY.search(said):
            return NotRunError(FORBIDDEN)
        return NotRunError("Claude did not run it: it is not connected there, or not allowed")

    @override
    def _too_late(self, ident: int, method: str, seconds: float) -> str:
        """Take the request back, and end the session if it is not there any more."""
        if method in {"initialize", "mcp_status"}:
            self.stop()
            return NO_ANSWER
        try:
            back = {"type": "control_cancel_request", "request_id": str(ident)}
            self._send(back, time.monotonic() + STOP_TIMEOUT)
            self.request("mcp_status", {}, PING_TIMEOUT)
        except McpClientError:
            self.stop()
        return f"Claude did not answer within {seconds:.0f} seconds"

    @override
    def stop(self) -> None:
        super().stop()
        with contextlib.suppress(OSError):
            self._folder.cleanup()

    # What hz asks -----------------------------------------------------------------------------------------------------

    def connectors(self) -> list[dict[str, Any]]:
        """The connectors of the account as they stand now.

        Raises:
            McpClientError: If Claude Code does not say it.
        """
        rows = self.request("mcp_status", {}, START_TIMEOUT).get("mcpServers")
        found = [cast("dict[str, Any]", row) for row in cast("list[object]", rows or []) if isinstance(row, dict)]
        return [row for row in found if str(row.get("name", "")).startswith(ACCOUNT)]

    def settled(self, seconds: float, only: str | None = None) -> list[dict[str, Any]]:
        """The connectors once none is on its way any more, or `only` that one, `seconds` at most.

        No connector at all is believed only after a while, for a session begins without any.

        Raises:
            McpClientError: If Claude Code does not say it.
        """
        until = time.monotonic() + seconds
        nothing = time.monotonic() + seconds / 3
        while True:
            rows = self.connectors()
            asked = [row for row in rows if only is None or row.get("name") == only]
            waits = any(row.get("status") == "pending" for row in asked)
            if (asked and not waits) or time.monotonic() > (until if asked else nothing):
                return rows
            time.sleep(_LOOK_AGAIN)

    def call(self, tool: str, arguments: dict[str, Any], seconds: float) -> dict[str, Any]:
        """Call the tool with this full name, if the session's bounds allow it; its result as MCP has it.

        Raises:
            NotRunError: If the call never went out.
            NoAnswerError: If it may have gone out, and nobody knows what became of it.
        """
        asked = {"tool": tool, "arguments": arguments, "check_permissions": True, "soft_error_result": True}
        return self.request("mcp_call", asked, seconds)

    def turn(self, text: str, seconds: float) -> dict[str, Any]:
        """Let the session's model answer `text` once; the whole result message.

        Raises:
            McpClientError: If no answer comes.
        """
        with self._lock:
            self._turn = self._next + 1
        return self.request("turn", {"text": text}, seconds)


__all__ = [
    "ACCOUNT",
    "FORBIDDEN",
    "NO_ANSWER",
    "SIGN_IN",
    "UPDATE",
    "AccountSession",
    "Bounds",
    "ChangesNowError",
    "NotRunError",
    "SignedOutError",
    "TooOldError",
    "called",
]
