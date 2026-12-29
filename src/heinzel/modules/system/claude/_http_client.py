"""hz's side of a streamable HTTP server: one session, and a line that stays open between two requests (ADR 0162).

The session of the handshake is kept as long as the server knows it; when it answers 404 to it, hz says hello once more
and asks again, for that request was not done. A line that was used a moment ago is used again, so a turn that asks
three times connects once. After a quiet minute it is opened anew: this computer may have slept meanwhile, and a line
that died without a word would swallow the request.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.claude._client",
    "heinzel.modules.system.claude._launch",
]

import base64
import contextlib
import http
import http.client
import ipaddress
import json
import select
import socket
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import IO, Any, Protocol, cast
from urllib.parse import SplitResult, unquote, urlsplit

from heinzel.modules.system.claude._client import (
    AGENT,
    LIST_CHANGED,
    MAX_MESSAGE_BYTES,
    PROTOCOL,
    START_TIMEOUT,
    STOP_TIMEOUT,
    McpClientError,
    NoAnswerError,
    handshake,
    message_of,
    refused_by,
)
from heinzel.modules.system.claude._launch import NOT_USABLE, Launch

CONNECT_TIMEOUT = 10.0
"""How long hz waits until somebody takes the line; a server that is gone says nothing at all."""
QUIET = 60.0
"""Seconds after which a line is not used again."""
KEPT = 4
"""Lines kept open to one server; more at once are closed after their request."""
_TAIL = 0.02
"""Seconds for the end of an event stream whose answer was read before: it is there, or the line is closed."""
_LOST = (http.client.RemoteDisconnected, BrokenPipeError, ConnectionResetError, ConnectionAbortedError)


_FRAMING = frozenset({"content-length", "transfer-encoding", "connection"})
"""What only the request itself can know; an entry that names one is not asked."""


class _RefusedTokenError(Exception):
    """The server wants a sign-in, or another one than it was shown; the request was not done."""


class SignIns(Protocol):
    """The person's sign-ins, as a client needs them."""

    def bearer(self, address: str, refused: str = "") -> str | None:
        """The token for `address`, another one than `refused`; None without a sign-in."""
        ...

    def wants(self, address: str) -> None:
        """The server at `address` asked for a sign-in."""
        ...


class _SessionOverError(Exception):
    """The server no longer knows the session; the request was not done."""


class Deadline:
    """Shuts a line when its time is over, also under a reader whose bytes only trickle in."""

    def __init__(self, seconds: float) -> None:
        self.at = time.monotonic() + seconds
        self.passed = threading.Event()
        self._line: socket.socket | None = None
        self._lock = threading.Lock()
        self._timer = threading.Timer(max(0.0, seconds), self._cut)
        self._timer.daemon = True
        self._timer.start()

    def left(self) -> float:
        return max(0.001, self.at - time.monotonic())

    def watch(self, line: socket.socket) -> None:
        with self._lock:
            self._line = line
            late = self.passed.is_set()
        if late:
            _shut(line)

    def _cut(self) -> None:
        with self._lock:
            self.passed.set()
            line = self._line
        if line is not None:
            _shut(line)

    def over(self) -> None:
        self._timer.cancel()


def _shut(line: socket.socket) -> None:
    with contextlib.suppress(OSError):
        line.shutdown(socket.SHUT_RDWR)


@dataclass(frozen=True, slots=True)
class _Out:
    """One message on its way."""

    body: bytes = field(repr=False)
    ident: int | None
    again: bool
    """Whether it may go out a second time when nobody can say that the first one arrived."""
    token: str | None = field(repr=False)


@dataclass(slots=True)
class _Line:
    """One open connection, its last answer and when that came, by the clock on the wall: that one goes on in sleep."""

    connection: http.client.HTTPConnection
    path: str
    """What stands in the first line of a request: the path, or the whole address for a proxy."""
    answer: http.client.HTTPResponse | None = None
    used: float = 0.0

    def usable(self) -> bool:
        """Whether it can carry another request: not long quiet, its last answer read to the end, and not closed."""
        line = self.connection.sock
        if line is None or not 0 <= time.time() - self.used <= QUIET:
            return False
        try:
            if self.answer is not None and not self.answer.isclosed():
                line.settimeout(_TAIL)
                self.answer.read(65536)
                if not self.answer.isclosed():
                    return False
            ready = select.poll()
            ready.register(line, select.POLLIN)
            return not ready.poll(0)  # nothing is due: what is there now is the end of the line
        except (OSError, ValueError, http.client.HTTPException):
            return False


class HttpClient:
    """A streamable HTTP server at a URL, with the fixed headers its entry names, or with the person's sign-in."""

    def __init__(self, name: str, launch: Launch, sign_ins: SignIns | None = None) -> None:
        """Describe the server `name` and where it is; an entry with a sign-in of its own needs none of `sign_ins`."""
        self.name = name
        self._sign_ins = None if any(each.lower() == "authorization" for each in launch.headers) else sign_ins
        self.on_change: Callable[[], None] | None = None
        self._launch = launch
        self._session: str | None = None
        self._token: str | None = None
        """The one the server took last, to say goodbye with."""
        self._next = 0
        self._started = False
        self._lock = threading.Lock()
        self._hello = threading.Lock()
        self._lines: list[_Line] = []

    def start(self) -> None:
        """Complete the handshake.

        Raises:
            McpClientError: If the server can't be reached, wants a sign-in, or doesn't answer as MCP.
        """
        handshake(self)
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, START_TIMEOUT)
        self._started = True

    def alive(self) -> bool:
        """Whether the handshake was completed, and the server was there the last time."""
        return self._started

    def request(self, method: str, params: dict[str, Any], seconds: float) -> dict[str, Any]:
        """One request, answered as JSON or as an event stream; several may be under way at once.

        Raises:
            NoAnswerError: If it was reached and gave no answer hz can read.
            McpClientError: If it answers an error or could not be reached.
        """
        with self._lock:
            self._next += 1
            ident, session = self._next, self._session
        message = {"jsonrpc": "2.0", "id": ident, "method": method, "params": params}
        try:
            answer = self._post(message, seconds, ident)
        except _SessionOverError:
            try:
                self._say_hello_again(session)
                answer = self._post(message, seconds, ident)
            except _SessionOverError:  # it forgets the new one as well
                self._session = None
                msg = f"The MCP server {self.name} answered HTTP 404"
                raise McpClientError(msg) from None
        if answer is None:
            msg = f"The MCP server {self.name} gave no answer"
            raise NoAnswerError(msg)
        if "error" in answer:
            raise McpClientError(refused_by(self.name, answer))
        result = answer.get("result")
        return cast("dict[str, Any]", result) if isinstance(result, dict) else {}

    def _say_hello_again(self, session: str | None) -> None:
        """A new session in place of `session`, made once also when several requests heard that it is over."""
        with self._hello:
            if self._session == session:
                self._session = None
                self.start()

    def _post(self, message: dict[str, Any], seconds: float, ident: int | None = None) -> dict[str, Any] | None:
        """Send `message` with the person's sign-in, renewed once when the server refuses it, and read the answer.

        Raises:
            McpClientError: If the server wants a sign-in hz doesn't have.
        """
        token = self._sign_ins.bearer(self._launch.url) if self._sign_ins is not None else None
        try:
            return self._posted(message, seconds, ident, token)
        except _RefusedTokenError:
            another = self._sign_ins.bearer(self._launch.url, token) if self._sign_ins is not None and token else None
        with contextlib.suppress(_RefusedTokenError):
            if another is not None:
                return self._posted(message, seconds, ident, another)
        if self._sign_ins is None:
            msg = f"The MCP server {self.name} is {NOT_USABLE}: it needs a sign-in held by another app"
        else:
            self._sign_ins.wants(self._launch.url)
            msg = f"The MCP server {self.name} needs your sign-in: press Connect next to its name"
        raise McpClientError(msg)

    def _posted(
        self, message: dict[str, Any], seconds: float, ident: int | None, token: str | None
    ) -> dict[str, Any] | None:
        """Send `message` and read the answer to `ident`, all within `seconds`.

        Raises:
            NoAnswerError: If it was sent and no answer hz can read came back.
            McpClientError: If its address is none.
        """
        # A tool that is called twice may do its work twice; anything else can go out again.
        out = _Out(json.dumps(message).encode(), ident, again=message["method"] != "tools/call", token=token)
        deadline = Deadline(seconds)
        try:
            return self._sent(out, deadline)
        except http.client.InvalidURL:  # its words repeat the address; nothing was sent
            msg = f"The MCP server {self.name} could not be reached (InvalidURL)"
            raise McpClientError(msg) from None
        except (http.client.HTTPException, OSError, ValueError, AttributeError) as exc:
            late = deadline.passed.is_set()  # then the line was closed under the reader
            how = f"did not answer within {seconds:.0f} seconds" if late else f"was lost ({type(exc).__name__})"
            msg = f"The MCP server {self.name} {how}"
            raise NoAnswerError(msg) from None
        finally:
            deadline.over()

    def _sent(self, out: _Out, deadline: Deadline) -> dict[str, Any] | None:
        """Send `out` on a line kept from before, or on a new one.

        A kept line may have been closed in this very moment. Then the message goes out once more, unless it calls a
        tool: nobody can say whether that one was read.
        """
        line = self._kept()
        if line is not None:
            with contextlib.suppress(*(_LOST if out.again else ())):
                return self._exchange(line, out, deadline)
        return self._exchange(self._connected(deadline), out, deadline)

    # --- lines

    def _kept(self) -> _Line | None:
        """A line that is open and free, the last one used first."""
        while True:
            with self._lock:
                line = self._lines.pop() if self._lines else None
            if line is None or line.usable():
                return line
            line.connection.close()

    def _connected(self, deadline: Deadline) -> _Line:
        """A new line to the server.

        Raises:
            McpClientError: If nobody is there; nothing was sent.
        """
        line = None
        try:
            line = line_to(self._launch.url, min(CONNECT_TIMEOUT, deadline.left()))
            line.connection.connect()
        except (http.client.HTTPException, OSError, ValueError) as exc:  # the last: an address that is none
            if line is not None:
                line.connection.close()
            self._started = False
            msg = f"The MCP server {self.name} could not be reached ({type(exc).__name__})"
            raise McpClientError(msg) from None
        return line

    def _keep(self, line: _Line) -> None:
        line.used = time.time()
        with self._lock:
            keep = line.connection.sock is not None and len(self._lines) < KEPT
            if keep:
                self._lines.append(line)
        if not keep:
            line.connection.close()

    def _headers(self, **more: str) -> dict[str, str]:
        """The headers of its entry, the name of hz unless it has one, and hz's own, which win."""
        own = {"MCP-Protocol-Version": PROTOCOL, **{name.replace("_", "-"): value for name, value in more.items()}}
        if self._session:
            own["Mcp-Session-Id"] = self._session
        taken = {name.lower() for name in own} | _FRAMING
        theirs = {name: value for name, value in self._launch.headers.items() if name.lower() not in taken}
        named = {} if any(name.lower() == "user-agent" for name in theirs) else {"User-Agent": AGENT}
        return {**theirs, **named, **own}

    def _exchange(self, line: _Line, out: _Out, deadline: Deadline) -> dict[str, Any] | None:
        """Send `out` and read what comes back; the line is kept if it can be, and closed after any trouble.

        Raises:
            TimeoutError: If the deadline cut the headers or the answer short.
        """
        connection, kept = line.connection, False
        try:
            deadline.watch(connection.sock)
            connection.sock.settimeout(deadline.left())
            headers = self._headers(Content_Type="application/json", Accept="application/json, text/event-stream")
            if out.token is not None:
                headers["Authorization"] = f"Bearer {out.token}"
            connection.request("POST", line.path, out.body, headers)
            line.answer = answer = connection.getresponse()
            if deadline.passed.is_set():  # the headers were cut short: what arrived is not an answer
                raise TimeoutError
            self._must_be_fine(answer.status, signed_in=out.token is not None)
            if session := answer.headers.get("Mcp-Session-Id"):
                self._session = str(session)[:256]
            self._token = out.token
            said = self._read(answer, out.ident, deadline)
            if deadline.passed.is_set():  # the stream was cut short at the deadline
                raise TimeoutError
            kept = not answer.will_close
            return said
        finally:
            if kept:
                self._keep(line)
            else:
                connection.close()
                if line.answer is not None:
                    line.answer.close()

    def _read(self, answer: http.client.HTTPResponse, ident: int | None, deadline: Deadline) -> dict[str, Any] | None:
        if ident is None:
            answer.read(65536)  # a notification has no answer; what is there is read, so the line can be used again
            return None
        raw = cast("IO[bytes]", answer)
        if str(answer.headers.get("Content-Type", "")).startswith("text/event-stream"):
            return _event_answer(raw, ident, deadline.at, self.on_change)
        return _json_answer(raw)

    def _must_be_fine(self, code: int, *, signed_in: bool) -> None:
        """Go on with an answer, and say what any other status means.

        Raises:
            _SessionOverError: If the server doesn't know the session any more.
            _RefusedTokenError: If it wants a sign-in.
            NoAnswerError: If it broke while it worked: it may have done it.
            McpClientError: If it says no.
        """
        if http.HTTPStatus.OK <= code < http.HTTPStatus.MULTIPLE_CHOICES:
            return
        if code == http.HTTPStatus.NOT_FOUND and self._session is not None:
            raise _SessionOverError
        if code == http.HTTPStatus.UNAUTHORIZED:
            raise _RefusedTokenError
        if code == http.HTTPStatus.FORBIDDEN and signed_in:
            msg = f"The MCP server {self.name} doesn't let your account do that (HTTP 403)"
        elif code == http.HTTPStatus.FORBIDDEN:
            msg = f"The MCP server {self.name} answers only the apps its maker knows (HTTP 403)"
        else:
            msg = f"The MCP server {self.name} answered HTTP {code}"
        # What answers "no" has done nothing; what broke while it worked may have done it.
        raise (NoAnswerError if code >= http.HTTPStatus.INTERNAL_SERVER_ERROR else McpClientError)(msg)

    def last_words(self) -> str:
        """Nothing: no program of this computer stands behind an address."""
        return ""

    def stop(self) -> None:
        """Forget the session and close every line; the server is told, when it gave a session."""
        headers, told = self._headers(), self._session is None
        if self._token is not None:
            headers["Authorization"] = f"Bearer {self._token}"
        self._session, self._token, self._started = None, None, False
        while (line := self._kept()) is not None:
            with contextlib.suppress(http.client.HTTPException, OSError):
                if not told:
                    told = _said_goodbye(line, headers)
            line.connection.close()
        if told:
            return
        line = line_to(self._launch.url, STOP_TIMEOUT)
        with contextlib.suppress(http.client.HTTPException, OSError):
            _said_goodbye(line, headers)
        line.connection.close()


def _said_goodbye(line: _Line, headers: dict[str, str]) -> bool:
    if line.connection.sock is not None:
        line.connection.sock.settimeout(STOP_TIMEOUT)
    line.connection.request("DELETE", line.path, headers=headers)
    line.connection.getresponse().close()  # the server may refuse; its answer is closed all the same
    return True


def is_here(host: str) -> bool:
    """Whether `host` is this very computer: what goes there passes no other program."""
    with contextlib.suppress(ValueError):
        return ipaddress.ip_address(host).is_loopback
    return host.lower() == "localhost"


def _proxy_for(url: SplitResult) -> SplitResult | None:
    """The proxy this computer uses for `url`, by its environment or its network settings; none for itself."""
    host = url.hostname or ""
    found = urllib.request.getproxies().get(url.scheme)
    if not found or is_here(host) or urllib.request.proxy_bypass(host):
        return None
    return urlsplit(found if "://" in found else f"//{found}", "http")


def line_to(address: str, seconds: float) -> _Line:
    """An unopened line to `address`, through this computer's proxy if it has one."""
    url = urlsplit(address)
    host, secure = url.hostname or "", url.scheme == "https"
    port = url.port or (443 if secure else 80)
    kind = http.client.HTTPSConnection if secure else http.client.HTTPConnection
    path = (url.path or "/") + (f"?{url.query}" if url.query else "")
    proxy = _proxy_for(url)
    if proxy is None or not proxy.hostname:
        return _Line(kind(host, port, timeout=seconds), path)
    connection = kind(proxy.hostname, proxy.port or (443 if proxy.scheme == "https" else 80), timeout=seconds)
    if not secure:
        return _Line(connection, address)
    named: dict[str, str] = {}
    if proxy.username:
        both = f"{unquote(proxy.username)}:{unquote(proxy.password or '')}"
        named["Proxy-Authorization"] = f"Basic {base64.b64encode(both.encode()).decode()}"
    connection.set_tunnel(host, port, named)
    return _Line(connection, path)


def _json_answer(response: IO[bytes]) -> dict[str, Any]:
    """The one JSON-RPC answer of a JSON response.

    Raises:
        NoAnswerError: If it is too large or not JSON-RPC.
    """
    body = response.read(MAX_MESSAGE_BYTES + 1)
    if len(body) > MAX_MESSAGE_BYTES:
        msg = "The MCP server's answer is too large"
        raise NoAnswerError(msg)
    answer = message_of(body)
    if answer is None:
        msg = "The MCP server's answer is not JSON-RPC"
        raise NoAnswerError(msg)
    return answer


def _event_answer(
    response: IO[bytes], ident: int, until: float, on_change: Callable[[], None] | None
) -> dict[str, Any] | None:
    """The answer to `ident` from an event stream: the `data:` lines of each event, up to the size limit.

    Raises:
        NoAnswerError: If the stream is longer than the limit or outlasts the deadline.
    """
    read, data = 0, b""
    while line := response.readline(MAX_MESSAGE_BYTES + 1):
        read += len(line)
        if time.monotonic() > until:
            msg = "The MCP server did not answer in time"
            raise NoAnswerError(msg)
        if read > MAX_MESSAGE_BYTES:
            msg = "The MCP server's answer is too large"
            raise NoAnswerError(msg)
        if line.startswith(b"data:"):
            data += line[5:].strip() + b"\n"
        elif not line.strip() and data:
            answer = message_of(data)
            data = b""
            if answer is None:
                continue
            if answer.get("id") == ident and "method" not in answer:
                return answer
            if answer.get("method") == LIST_CHANGED and on_change is not None:
                on_change()
    answer = message_of(data) if data else None
    return answer if answer is not None and answer.get("id") == ident else None


__all__ = ["CONNECT_TIMEOUT", "Deadline", "HttpClient", "line_to"]
