"""hz as an MCP client: one connection to one found server, over stdio or streamable HTTP (ADR 0162).

Modules don't import the MCP SDK (it is the MCP head's toolkit), so this speaks the protocol itself, as the engine
runner's client does: JSON-RPC 2.0 with `initialize`, `tools/list` and `tools/call`, nothing else. A request from
the server (sampling, roots, elicitation) is answered "method not found": hz grants it nothing more.

Every answer is bounded in size and time. One connection serves all chats and jobs, so several calls may be under way
on it, and one that gets no answer in time does not end it: hz tells the server to stop that work and ends the server
only if it doesn't answer a ping either. Nothing the server says is logged, and a failure's message names the server and
what went wrong, never its output.
"""

__lazy_modules__ = [
    "heinzel.modules.system.claude._entry_keys",
    "heinzel.modules.system.claude._http_client",
    "heinzel.modules.system.claude._launch",
]

import contextlib
import json
import os
import queue
import select
import signal
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import IO, Any, Protocol, cast

from heinzel import HeinzelError
from heinzel.kernel import clean_text
from heinzel.modules.system.claude._entry_keys import without_keys
from heinzel.modules.system.claude._http_client import HttpClient
from heinzel.modules.system.claude._launch import Launch
from heinzel.spec._outcomes import SaidNo, UnknownOutcomeError

PROTOCOL = "2025-06-18"
START_TIMEOUT = 30.0
REQUEST_TIMEOUT = 60.0
STOP_TIMEOUT = 2.0
PING_TIMEOUT = 5.0
"""Seconds a server has to show that it is there after it let a call wait too long."""
MAX_MESSAGE_BYTES = 4 * 1024 * 1024
MAX_QUEUED_BYTES = 2 * MAX_MESSAGE_BYTES
"""What a server may say while nobody asked it anything; past it, the server is stopped."""
_PIECE, _LAST_PIECES = 4096, 4
"""How much hz keeps of what a program writes about itself."""
MAX_RESULT_CHARS = 100_000
MAX_TOOLS = 2000
MAX_PAGES = 40
LIST_CHANGED = "notifications/tools/list_changed"
CLIENT = {"name": "hz", "version": "1"}
AGENT = "hz/1"
"""The name a server reads before it reads a request; many refuse the one Python sends by itself."""


class McpClientError(HeinzelError):
    """The server failed, timed out or answered something that isn't MCP; the message is safe to show."""


class NoAnswerError(McpClientError):
    """The request was handed over, and no answer to it came back."""


class UnansweredCallError(McpClientError, UnknownOutcomeError):
    """A tool was called and nothing came back: it may have done its work all the same."""


class Client(Protocol):
    """One connection to one server."""

    name: str
    on_change: Callable[[], None] | None
    """Called when the server says that it offers other tools now; it must not wait for anything."""

    def start(self) -> None:
        """Start or reach the server and complete the handshake."""

    def request(self, method: str, params: dict[str, Any], seconds: float) -> dict[str, Any]:
        """One JSON-RPC request and its result."""
        ...

    def alive(self) -> bool:
        """Whether the connection can still be used."""
        ...

    def stop(self) -> None:
        """End the connection; nothing is left running."""

    def last_words(self) -> str:
        """The last a program wrote about itself before it ended, untrusted; empty for any other."""
        ...


def handshake(client: Client) -> None:
    """MCP's `initialize`, then its `initialized` notification.

    Raises:
        McpClientError: If the server does not answer as an MCP server.
    """
    client.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": CLIENT}, START_TIMEOUT)


def list_tools(client: Client) -> list[dict[str, Any]]:
    """The server's tools as it lists them, at most `MAX_TOOLS`, each with a string `name`.

    Raises:
        McpClientError: If the listing fails.
    """
    found: list[dict[str, Any]] = []
    cursor: str | None = None
    until = time.monotonic() + REQUEST_TIMEOUT  # for all of its pages together: a run has five minutes in all
    for _ in range(MAX_PAGES):
        try:
            result = client.request("tools/list", {"cursor": cursor} if cursor else {}, until - time.monotonic())
        except McpClientError:
            if time.monotonic() < until:
                raise
            msg = f"The MCP server {client.name} did not answer within {REQUEST_TIMEOUT:.0f} seconds; it was stopped"
            raise McpClientError(msg) from None
        listed = result.get("tools")
        if not isinstance(listed, list):
            msg = f"The MCP server {client.name} listed no tools"
            raise McpClientError(msg)
        rows = [cast("dict[str, Any]", t) for t in cast("list[object]", listed) if isinstance(t, dict)]
        found += [t for t in rows if isinstance(t.get("name"), str)]
        next_cursor = result.get("nextCursor")
        if not isinstance(next_cursor, str) or len(found) >= MAX_TOOLS:
            break
        cursor = next_cursor
    return found[:MAX_TOOLS]


def call_tool(client: Client, tool: str, arguments: dict[str, Any], keys: tuple[str, ...] = ()) -> str:
    """Call `tool` and return its text; an error the tool reports comes back as `Error: ...` text, for the agent.

    `keys` are left out of it before it is cut, so no part of one is left at its end: a careless server repeats them.

    Raises:
        UnansweredCallError: If the call was handed over and no answer came: nobody knows what it did.
        McpClientError: If the server refuses the call or could not be reached.
    """
    try:
        result = client.request("tools/call", {"name": tool, "arguments": arguments}, REQUEST_TIMEOUT)
    except NoAnswerError as exc:
        raise UnansweredCallError(str(exc)) from None
    parts: list[str] = []
    for item in cast("list[object]", result.get("content") or []):
        if isinstance(item, dict):
            part = cast("dict[str, object]", item)
            kind = part.get("type")
            parts.append(str(part.get("text", "")) if kind == "text" else f"[{clean_text(str(kind))[:40]} content]")
    whole = "\n".join(parts) or json.dumps(result.get("structuredContent", ""), ensure_ascii=False)
    text = without_keys(whole, keys)
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + "\n(cut short)"
    return SaidNo(f"Error: {text}") if result.get("isError") is True else text


def refused_by(name: str, answer: dict[str, Any]) -> str:
    """Why a request failed, by the error's code if it is a number: nothing else of the server's reaches the text."""
    error = answer.get("error")
    code = cast("dict[str, Any]", error).get("code") if isinstance(error, dict) else None
    shown = str(code) if isinstance(code, int) and not isinstance(code, bool) else "?"
    return f"The MCP server {name} refused the request (code {shown})"


def _has_ended(process: subprocess.Popen[bytes]) -> bool:
    """Whether it has ended, without taking its status: until `stop` does, the system gives its number to nobody."""
    if process.returncode is not None:
        return True
    try:
        return os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
    except ChildProcessError:  # somebody else in this process took it
        return True


def _wait_for_the_end(process: subprocess.Popen[bytes]) -> None:
    """Give it `STOP_TIMEOUT` seconds."""
    until = time.monotonic() + STOP_TIMEOUT
    while not _has_ended(process) and time.monotonic() < until:
        time.sleep(0.01)


class StdioClient:
    """A local server process hz started, in a process group of its own; `stop` ends the whole group."""

    def __init__(self, name: str, launch: Launch, note: Callable[[int], Callable[[], None]] | None = None) -> None:
        """Describe the server `name` and how to start it; `note` hears its group, and what it answers forgets it."""
        self.name = name
        self._launch = launch
        self._note = note
        self.on_change: Callable[[], None] | None = None
        self._forget: Callable[[], None] | None = None
        self._process: subprocess.Popen[bytes] | None = None
        self._waiting: dict[int, queue.SimpleQueue[dict[str, Any] | None]] = {}
        self._unasked = 0
        self._overflow = False
        self._over = False
        self._next = 0
        self._lock = threading.Lock()
        self._writing = threading.Lock()
        self._stopping = threading.Lock()
        self._errors: deque[bytes] = deque(maxlen=_LAST_PIECES)
        self._complaints: threading.Thread | None = None

    def start(self) -> None:
        """Start the process and complete the handshake.

        Raises:
            McpClientError: If it can't start or doesn't answer the handshake.
        """
        try:
            self._process = subprocess.Popen(  # noqa: S603 - the person's own configured server, no shell
                self._launch.command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=self._launch.cwd,
                env=self._launch.env,
                start_new_session=True,  # its own process group: `stop` ends what it starts too (npx, then node)
            )
        except OSError as exc:
            msg = f"The MCP server {self.name} couldn't start: {clean_text(exc.strerror or type(exc).__name__)}"
            raise McpClientError(msg) from None
        if self._note is not None:
            self._forget = self._note(self._process.pid)
        stdin, stdout = self._process.stdin, self._process.stdout
        if stdin is None or stdout is None:  # pragma: no cover - PIPE always gives both
            msg = f"The MCP server {self.name} has no input or output"
            raise McpClientError(msg)
        os.set_blocking(stdin.fileno(), False)  # a server that reads nothing any more must not hold hz
        threading.Thread(target=self._read, args=(stdout,), name=f"mcp-{self.name}", daemon=True).start()
        self._complaints = threading.Thread(target=self._overhear, args=(self._process.stderr,), daemon=True)
        self._complaints.start()
        try:
            self._greet()
        except McpClientError:
            self.stop()
            raise
        if self._note is not None:  # once more: what the program started to do the work is there now
            self._forget = self._note(self._process.pid)

    def _overhear(self, stderr: IO[bytes]) -> None:
        """Take what the program writes about itself, and keep the end of it."""
        with contextlib.suppress(OSError, ValueError), stderr:
            while piece := os.read(stderr.fileno(), _PIECE):
                self._errors.append(piece)

    def last_words(self) -> str:
        """The last lines it wrote about itself; for the person's own eyes, never for a log or an AI."""
        if self._complaints is not None:
            self._complaints.join(STOP_TIMEOUT)
        return b"".join(self._errors)[-_PIECE:].decode("utf-8", errors="replace")

    # What another protocol over the same pipes says its own way (`_account_session`) ----------------------------------

    def _greet(self) -> None:
        """The first words of a connection.

        Raises:
            McpClientError: If the program does not answer them.
        """
        handshake(self)
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"}, time.monotonic() + STOP_TIMEOUT)

    def _asks(self, ident: int, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """One request as this protocol writes it."""
        return {"jsonrpc": "2.0", "id": ident, "method": method, "params": params}

    def _said(self, line: bytes) -> dict[str, Any] | None:
        """One line as a JSON-RPC message; None for a line that answers and asks nothing."""
        return message_of(line)

    def _refused(self, answer: dict[str, Any]) -> McpClientError:
        """What an answer that is an error means."""
        return McpClientError(refused_by(self.name, answer))

    def _read(self, stdout: IO[bytes]) -> None:
        """Hand each answer to the request that waits for it, and end the server when it says too much unasked."""
        with contextlib.suppress(OSError, ValueError):
            while line := stdout.readline(MAX_MESSAGE_BYTES + 1):
                if len(line) > MAX_MESSAGE_BYTES or not self._heard(line):
                    self._overflow = True
                    break
        if self._overflow:
            self._kill_group()
        with self._lock:
            self._over = True
            waiting = list(self._waiting.values())
        for each in waiting:
            each.put(None)

    def _heard(self, line: bytes) -> bool:
        """Take one line of the server's; False when it has said more unasked than hz takes."""
        with self._lock:
            self._unasked = 0 if self._waiting else self._unasked + len(line)
            if self._unasked > MAX_QUEUED_BYTES:
                return False
        message = self._said(line)
        if message is None:
            return True
        if "method" not in message:
            ident = message.get("id")
            with self._lock:
                waiting = self._waiting.pop(ident, None) if isinstance(ident, int) else None
            if waiting is not None:
                waiting.put(message)
        elif "id" in message:
            error = {"code": -32601, "message": "hz grants this server nothing beyond its tools"}
            with contextlib.suppress(McpClientError):
                self._send({"jsonrpc": "2.0", "id": message["id"], "error": error}, time.monotonic() + STOP_TIMEOUT)
        elif message["method"] == LIST_CHANGED and self.on_change is not None:
            self.on_change()
        return True

    def alive(self) -> bool:
        """Whether the process still runs and can be heard."""
        process = self._process
        return process is not None and not self._over and not _has_ended(process)

    def request(self, method: str, params: dict[str, Any], seconds: float) -> dict[str, Any]:
        """One request within one deadline; several may be under way at once, each gets its own answer.

        Raises:
            NoAnswerError: If the server stops, sends too much or misses the deadline.
            McpClientError: If it answers an error, or was not running.
        """
        deadline = time.monotonic() + seconds
        answers: queue.SimpleQueue[dict[str, Any] | None] = queue.SimpleQueue()
        with self._lock:
            if self._over:
                msg = f"The MCP server {self.name} is not running"
                raise McpClientError(msg)
            self._next += 1
            ident = self._next
            self._waiting[ident] = answers
        try:
            self._send(self._asks(ident, method, params), deadline)
            answer = answers.get(timeout=max(0.0, deadline - time.monotonic()))
        except queue.Empty:
            raise NoAnswerError(self._too_late(ident, method, seconds)) from None
        finally:
            with self._lock:
                self._waiting.pop(ident, None)
        if answer is None:
            self.stop()
            msg = (
                f"The MCP server {self.name} sent more than hz reads at once; it was stopped"
                if self._overflow
                else f"The MCP server {self.name} stopped"
            )
            raise NoAnswerError(msg)
        if "error" in answer:
            raise self._refused(answer)
        result = answer.get("result")
        return cast("dict[str, Any]", result) if isinstance(result, dict) else {}

    def _too_late(self, ident: int, method: str, seconds: float) -> str:
        """Tell the server to leave that work, and end it if it is not there any more; what to say of it."""
        late = f"The MCP server {self.name} did not answer within {seconds:.0f} seconds"
        there = False
        if method not in {"initialize", "ping"}:
            left = {"requestId": ident, "reason": "hz waits no longer"}
            try:
                self._send(
                    {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": left},
                    time.monotonic() + STOP_TIMEOUT,
                )
                self.request("ping", {}, PING_TIMEOUT)
                there = True
            except NoAnswerError:
                there = False
            except McpClientError:  # it does not know a ping, and says so: it is there
                there = self.alive()
        if there:
            return f"{late}; it goes on running"
        self.stop()
        return f"{late}; it was stopped"

    def _send(self, message: dict[str, Any], deadline: float) -> None:
        """Hand one line over, whole or not at all: a server that got half of one is ended.

        Raises:
            McpClientError: If it is not running, or takes nothing until the deadline.
        """
        data = memoryview(json.dumps(message, separators=(",", ":")).encode() + b"\n")
        taken = self._writing.acquire(timeout=max(0.0, deadline - time.monotonic()))
        if taken:
            try:
                process = self._process
                if process is None or process.stdin is None or _has_ended(process):
                    msg = f"The MCP server {self.name} is not running"
                    raise McpClientError(msg)
                taken = _written(process.stdin.fileno(), data, deadline)
            except (OSError, ValueError):
                msg = f"The MCP server {self.name} stopped"
                raise McpClientError(msg) from None
            finally:
                self._writing.release()
        if not taken:
            self.stop()
            msg = f"The MCP server {self.name} takes no requests any more; it was stopped"
            raise McpClientError(msg)

    def _kill_group(self, sig: int = signal.SIGKILL) -> None:
        """Signal the server's process group, which only hz's own server leads (`start_new_session`).

        Its number is still its own, also when it has ended: nobody takes its status before the last signal
        (`_has_ended`), so no other program can have the number, and its children (npx then node) don't outlive it.
        """
        process = self._process
        if process is not None and process.returncode is None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, sig)

    def stop(self) -> None:
        """Close its input, then end its whole process group: terminate, then kill. A second caller waits for it."""
        with self._stopping:
            process = self._process
            if process is None:
                return
            with contextlib.suppress(OSError, ValueError):
                if process.stdin is not None:
                    process.stdin.close()
            _wait_for_the_end(process)
            # Its children outlive it unless the group is ended (npx then node, uvx then python).
            self._kill_group(signal.SIGTERM)
            _wait_for_the_end(process)
            time.sleep(0.05)
            self._kill_group(signal.SIGKILL)
            self._process = None
            process.wait()
            if self._forget is not None:
                self._forget()
            if process.stdout is not None:
                with contextlib.suppress(OSError, ValueError):
                    process.stdout.close()


def _written(pipe: int, data: memoryview, deadline: float) -> bool:
    """Write all of `data` before the deadline; False if the other end does not take it.

    Raises:
        OSError: If the other end is gone.
    """
    ready = select.poll()
    ready.register(pipe, select.POLLOUT)
    while data:
        try:
            data = data[os.write(pipe, data) :]
        except BlockingIOError:
            if not ready.poll(max(0.0, deadline - time.monotonic()) * 1000):
                return False
    return True


def message_of(line: bytes) -> dict[str, Any] | None:
    """One JSON-RPC message, or none for a line that isn't one (a server's stray output)."""
    try:
        value = json.loads(line)
    except ValueError:
        return None
    return cast("dict[str, Any]", value) if isinstance(value, dict) else None


__all__ = [
    "Client",
    "HttpClient",
    "McpClientError",
    "NoAnswerError",
    "StdioClient",
    "UnansweredCallError",
    "call_tool",
    "handshake",
    "list_tools",
]
