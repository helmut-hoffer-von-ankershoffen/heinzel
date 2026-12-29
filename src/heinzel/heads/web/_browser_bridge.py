"""The web head's end of the browser bridge: the desktop app's socket at `/api/browser-bridge` (ADR 0162).

The desktop app's main process dials this socket once it started the local service. hz then sends it the commands of
the browser operations and waits for its answers; the web page is not on this path. While a desktop is connected, it
is the link of the kernel's `BrowserBridge`; without one every browser operation says it needs the desktop app.

Who may connect: whoever holds the one registered bridge token, which is meant to be the desktop app that started or
attached to this service. The handshake passes the same checks as every API
request (a loopback Host on our port, our own Origin, no cross-site `Sec-Fetch-Site`), and an origin shared for the
web app (ADR 0084) is not enough here. The first frame must be exactly
`{"hello": "hz-browser-bridge", "version": 1, "place": "tabs", "nonce": <a random value>}`, and then both sides prove
that they know the bridge token, which neither sends (`_proven`). The Mac app does the same: for the tabs of agents when
no desktop app has that place, and without `place` for the cookie import, which has one of its own (`BridgeSlots`,
ADR 0189). A desktop app from before that sends
`"token": <the bridge token>` instead; `PROVEN` says how long that goes on.

The bridge token is not the session token. The desktop app's main process makes it and registers it over the owner-only
control socket (`hz ui attach --bridge-token-stdin`); a service that restarts itself passes it on through a pipe
(`_resume`). It is in no argument, no environment, no page, no URL, no file and no API answer, so a script in the web
app, which holds the session token, cannot pose as the browser; neither can a paired device (ADR 0046). A service that
no desktop app attached to has no bridge token, and this route then refuses everyone. hz answers
`{"ready": true, "version": 1}`. A newer socket with the same token (the same desktop reconnecting) replaces the
older one, whose socket is closed.

What this does not guarantee: the token is registered over the owner-only control socket (`hz ui attach`), so any
program running as the same macOS user can register a token of its own while no desktop is connected, and it can
cause that moment (a service restart, ending the app), and then connect as the browser. While a desktop is
connected, `BridgeSlot` refuses to replace its token, and every replacement and refusal is logged (never the token).
The taker itself is not authenticated beyond its token.

Frames after that, bridge protocol v1 (`desktop/src/browser-bridge.js`), exact keys both ways:

- hz sends `{"id", "command", "agent": {"id", "name", "kind"}, "args"}`.
- The desktop answers `{"id", "ok": true, "result": {...}}` or `{"id", "ok": false, "error": {"code", "message"}}`.
- The desktop reports `{"event", "agent", "tab"}` when the person takes over, hands back, stops an agent or a tab
  closes. Nothing consumes them yet; they are checked and dropped.

Any other frame ends the connection. An operation waits for its answer in its own thread; the socket lives on the
server's event loop.
"""

import asyncio
import concurrent.futures
import contextlib
import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, cast

from fastapi import FastAPI, WebSocket
from fastapi.websockets import WebSocketDisconnect
from pydantic import JsonValue

from heinzel.heads import _kit
from heinzel.heads.web._shutdown import Stopping
from heinzel.kernel import HeinzelError
from heinzel.kernel._browser import NEEDS_DESKTOP, BrowserBridge, BrowserCommand, BrowserError
from heinzel.kernel._logging import get_logger, log_event
from heinzel.services.core._cookie_bridge import CookieBridge

if TYPE_CHECKING:
    from heinzel.kernel import _head_view


audit = get_logger("browser.bridge")
"""Who registered, replaced or was refused the bridge token; never a token."""

PATH: Final = "/api/browser-bridge"
VERSION: Final = 1
HELLO: Final = "hz-browser-bridge"
POLICY_VIOLATION: Final = 1008
PROTOCOL_ERROR: Final = 1002
GOING_AWAY: Final = 1001
COOKIES: Final = "cookies:"
"""Before the token that `hz ui attach` registers for the Mac app's end of the cookie import (`BridgeSlots`)."""
COMES_BACK: Final = 5.0
"""How long after a restart nobody takes the Mac app's place: it tries again every second (`ChromeCookieSocket`)."""
PROVEN: Final = "proven:"
"""Before the token of a desktop app that proves it instead of sending it (`_proven`); hz takes nothing else for it.

An app from before this registers its token without the mark and sends it over the port, so whoever listened there while
hz was down can use it. It goes on working until it is quit once after hz's update: it then fetches the app of this hz
(`hz app refresh`). Remove the old way in the first version after 0.9.99: let `BridgeSlots.register` refuse a token
without the mark, and `hz ui attach` say that the app must be quit once for the built-in browser."""
APP_TABS: Final = "app-tabs:"
"""Before the Mac app's token for the tabs of agents (`hz ui attach --tabs-bridge-token-stdin`), proven like the desktop
app's. A desktop app that holds the place keeps it (`DESKTOP_RETURNS`)."""
DESKTOP_RETURNS: Final = 60.0
"""How long the Mac app leaves the place of a desktop app whose socket ended: that one dials again within 30 seconds."""
HELLO_SECONDS: Final = 5.0
ANSWER_SECONDS: Final = 60.0
"""How long one command may take in the desktop; a navigation waits for its page for 15 seconds at most."""
WAITS_FOR_PERSON: Final = frozenset({"confirm", "cookies_consent"})
"""Commands whose `seconds` argument is how long the desktop waits for the person."""
CONFIRM_SLACK_SECONDS: Final = 10.0
"""Added to the seconds a commit card may wait for the person, so the desktop's own answer arrives first."""
PENDING: Final = 64
"""Commands waiting for the desktop at once at most, as many as the desktop runs."""
EVENTS: Final = frozenset({"take-over", "hand-back", "stop", "closed"})
CODES: Final = frozenset(
    {
        "invalid",
        "unknown_tab",
        "limit",
        "refused_url",
        "paused",
        "stopped",
        "stale_ref",
        "changed",
        "never",
        "rate",
        "timeout",
        "failed",
    }
)
_AGENT_ID: Final = re.compile(r"[A-Za-z0-9_.:-]{1,80}")
_TOKEN: Final = re.compile(r"[A-Za-z0-9_-]{32,256}")
_PROOF: Final = re.compile(r"[0-9a-f]{64}")
_CONTROL: Final = re.compile(r"[\x00-\x1f\x7f]")
_NAME_LENGTH: Final = 60
_MESSAGE_LENGTH: Final = 500


def kernel_bridge(kernel: "_head_view.HeadKernel") -> BrowserBridge | None:
    """The bridge the browser operations use, or None while their module is not loaded."""
    try:
        return kernel.resolve(BrowserBridge)
    except HeinzelError:
        return None


def cookie_bridge(kernel: "_head_view.HeadKernel") -> BrowserBridge | None:
    """The Mac app's bridge for the cookie import, or None while the browser module is not loaded."""
    try:
        return kernel.resolve(CookieBridge)
    except HeinzelError:
        return None


def bridge_token(given: str | None, session_token: str) -> str | None:
    """The bridge token the desktop app handed over, or None: absent, malformed, or the session token itself."""
    if given is None or not _TOKEN.fullmatch(given) or hmac.compare_digest(given.encode(), session_token.encode()):
        return None
    return given


class BridgeSlot:
    """The one bridge token a server accepts: the starting desktop app's, or the one `hz ui attach` registered last.

    While a desktop holds a connection made with the token, another token is refused, so no other local program can
    take the browser over from a connected desktop. The same token is always taken again, so the connected desktop
    re-attaching (a lost service, a restart) is never refused. Without a connected desktop a new token replaces the
    old one: the desktop app restarted with a new token. Every replacement and refusal is logged, never a token.
    """

    def __init__(self, session_token: str, given: str | None, *, waits: float = 0.0) -> None:
        """Start with the token handed over at the start, if valid; its app has `waits` seconds to come back first."""
        self._session = session_token
        self._token = bridge_token(given, session_token)
        self._connected = 0
        self._lock = threading.Lock()
        self._until = time.monotonic() + waits if self._token is not None else 0.0
        self._seen = time.monotonic()
        """When its app was last there; a token handed over at the start counts as there now."""

    def current(self) -> str | None:
        """The token a bridge socket must present now; None refuses every one."""
        return self._token

    def register(self, given: str, *, leaves: float = 0.0) -> bool:
        """Take a valid token from an attaching desktop app; False for a malformed one or another while connected.

        With `leaves` another app's place is left alone for that many seconds after its socket ended.
        """
        valid = bridge_token(given, self._session)
        if valid is None:
            log_event(audit, "browser.bridge.refused", level=logging.WARNING, reason="malformed")
            return False
        with self._lock:
            if self._token is not None and hmac.compare_digest(valid.encode(), self._token.encode()):
                return True
            replaced = self._token is not None
            until = max(self._until, self._seen + leaves) if replaced else 0.0
            refused = self._connected > 0 or time.monotonic() < until
            if not refused:
                self._token = valid
                self._seen = time.monotonic()
        if refused:
            log_event(audit, "browser.bridge.refused", level=logging.WARNING, reason="desktop-connected")
            return False
        if replaced:
            log_event(audit, "browser.bridge.replaced", level=logging.WARNING, connected=False)
        else:
            log_event(audit, "browser.bridge.registered")
        return True

    @property
    def connected(self) -> bool:
        """Whether a desktop holds a bridge socket made with the current token."""
        return self._connected > 0

    def admit(self, given: str) -> bool:
        """Count one more connected desktop if `given` is the current token, checked when its hello arrived.

        The check and the count are one step under the lock, so a socket opened under an older token can't take
        over a desktop that connected with the current one meanwhile. Each True needs one `leave()`.
        """
        with self._lock:
            if self._token is None or not hmac.compare_digest(given.encode(), self._token.encode()):
                return False
            self._connected += 1
            return True

    def leave(self) -> None:
        """Count one admitted desktop as gone."""
        with self._lock:
            self._connected -= 1
            self._seen = time.monotonic()


class BridgeSlots:
    """Two slots under one address: one for the tabs of agents, and the Mac app's for the cookie import alone.

    The place for tabs is the desktop app's or the Mac app's, whoever has it first (`APP_TABS`): neither takes it from
    the other while that one is there, so agents keep the browser their tabs are in. The import has a place of its own
    whoever serves the tabs (ADR 0189). A socket's token says which of the two it is.
    """

    def __init__(self, session_token: str, given: str | None, *, same_port: bool = True) -> None:
        """Start with what `current` of the process before handed on, if anything.

        A token that is proven stays with the socket it was made for. On a port that was free for a moment (not
        `same_port`), another program may have listened and held the app's call back; an hz that still knew the token
        would then prove itself to the app through that program. The app's next attach brings a new one.
        """
        tabs, _, cookies = (given or "").partition(" ")
        self.app = tabs.startswith(APP_TABS)
        """Whether the Mac app has the place for tabs."""
        self.proven = self.app or tabs.startswith(PROVEN)
        """Whether the app that has the place for tabs proves its token."""
        if not same_port:
            tabs, cookies = "" if self.proven else tabs, ""
        tabs = tabs.removeprefix(APP_TABS).removeprefix(PROVEN)
        self.tabs = BridgeSlot(session_token, tabs or None)
        self.cookies = BridgeSlot(session_token, cookies or None, waits=COMES_BACK)

    def current(self) -> str | None:
        """What a restart hands on; an hz from before the second slot takes neither token when there are two."""
        tabs, cookies = self.tabs.current(), self.cookies.current()
        mark = APP_TABS if self.app else PROVEN if self.proven else ""
        tabs = f"{mark}{tabs}" if tabs else tabs
        return f"{tabs or ''} {cookies}" if cookies else tabs

    def register(self, given: str) -> bool:
        """Take a token for the slot it names: the Mac app's begin with `COOKIES` and `APP_TABS`."""
        if given.startswith(COOKIES):
            return self.cookies.register(given.removeprefix(COOKIES))
        app = given.startswith(APP_TABS)
        leaves = DESKTOP_RETURNS if app and not self.app else 0.0
        taken = self.tabs.register(given.removeprefix(APP_TABS).removeprefix(PROVEN), leaves=leaves)
        if taken:
            self.app, self.proven = app, app or given.startswith(PROVEN)
        return taken


def wire_agent(actor: str, kind: str) -> dict[str, JsonValue]:
    """The agent as the desktop takes it: an id in its alphabet and the name its tabs show.

    The id starts with the kind, so a Heinzel's session and an outside agent never share tabs whatever they are
    called. An actor name outside the id's alphabet or too long for it gets a stable id made from it, so no two
    actors share tabs and none is refused for its name.
    """
    name = _CONTROL.sub(" ", actor).strip()[:_NAME_LENGTH] or kind
    identifier = f"{kind}:{actor}"
    if not _AGENT_ID.fullmatch(identifier):
        identifier = f"{kind}:x-{hashlib.sha256(actor.encode()).hexdigest()[:32]}"
    return {"id": identifier, "name": name, "kind": kind}


def wire_command(identifier: str, command: BrowserCommand) -> dict[str, JsonValue]:
    """One `BrowserCommand` as a frame of bridge protocol v1."""
    args: dict[str, JsonValue] = dict(command.arguments)
    if command.tab is not None:
        args["tab"] = command.tab
    return {
        "id": identifier,
        "command": command.action,
        "agent": wire_agent(command.actor, command.kind),
        "args": args,
    }


class _Desktop:
    """One connected desktop app: the `BrowserLink` the operations call, and the answers its socket brings."""

    def __init__(self, websocket: WebSocket) -> None:
        self.websocket = websocket
        self.loop = asyncio.get_running_loop()
        self.replaced = asyncio.Event()
        self._pending: dict[str, concurrent.futures.Future[dict[str, JsonValue]]] = {}
        self._lock = threading.Lock()
        self._closed = False

    def __call__(self, command: BrowserCommand) -> dict[str, JsonValue]:
        """Send one command and wait for its answer.

        Raises:
            BrowserError: If the desktop refuses, is gone, is busy, or does not answer in time.
        """
        with contextlib.suppress(RuntimeError):
            if asyncio.get_running_loop() is self.loop:
                # Waiting here would stop the very loop that brings the answer.
                msg = "The browser cannot be used from this place in hz."
                raise BrowserError(msg, code="failed")
        identifier = secrets.token_hex(8)
        answer: concurrent.futures.Future[dict[str, JsonValue]] = concurrent.futures.Future()
        with self._lock:
            if self._closed:
                raise BrowserError(NEEDS_DESKTOP, code="unavailable")
            if len(self._pending) >= PENDING:
                msg = "Too many browser calls at once. Try again in a moment."
                raise BrowserError(msg, code="rate")
            self._pending[identifier] = answer
        # A commit card and the cookie import's consent dialog (ADR 0173) wait for the person.
        seconds = command.arguments.get("seconds") if command.action in WAITS_FOR_PERSON else None
        wait = ANSWER_SECONDS + (float(seconds) + CONFIRM_SLACK_SECONDS if isinstance(seconds, int | float) else 0.0)
        try:
            frame = json.dumps(wire_command(identifier, command))
            asyncio.run_coroutine_threadsafe(self.websocket.send_text(frame), self.loop)
            return answer.result(wait)
        except concurrent.futures.TimeoutError:
            msg = "The Heinzel app did not answer in time."
            raise BrowserError(msg, code="timeout") from None
        except RuntimeError:  # the loop is closed: the server stopped
            raise BrowserError(NEEDS_DESKTOP, code="unavailable") from None
        finally:
            with self._lock:
                self._pending.pop(identifier, None)

    def close(self) -> None:
        """Fail every command still waiting; later ones are refused at once."""
        with self._lock:
            self._closed = True
            waiting = list(self._pending.values())
            self._pending.clear()
        for answer in waiting:
            if not answer.done():
                answer.set_exception(BrowserError(NEEDS_DESKTOP, code="unavailable"))

    def take(self, frame: object) -> bool:
        """Handle one frame of the desktop; False when it is none the protocol knows."""
        if not isinstance(frame, dict):
            return False
        message = cast("dict[str, object]", frame)
        if set(message) == {"event", "agent", "tab"}:
            tab = message["tab"]
            return message["event"] in EVENTS and isinstance(message["agent"], str) and isinstance(tab, str | None)
        identifier = message.get("id")
        if not isinstance(identifier, str):
            return False
        outcome = _outcome(message)
        if outcome is None:
            return False
        with self._lock:
            answer = self._pending.get(identifier)
        # An answer nobody waits for any more (its call timed out) is dropped.
        if answer is not None and not answer.done():
            if isinstance(outcome, BrowserError):
                answer.set_exception(outcome)
            else:
                answer.set_result(outcome)
        return True


def _outcome(message: dict[str, object]) -> dict[str, JsonValue] | BrowserError | None:
    """The result or the refusal an answer frame carries; None when it is no answer frame."""
    if set(message) == {"id", "ok", "result"} and message["ok"] is True and isinstance(message["result"], dict):
        return cast("dict[str, JsonValue]", message["result"])
    error = message.get("error")
    if set(message) != {"id", "ok", "error"} or message["ok"] is not False or not isinstance(error, dict):
        return None
    detail = cast("dict[str, object]", error)
    code, text = detail.get("code"), detail.get("message")
    if set(detail) != {"code", "message"} or not isinstance(code, str) or not isinstance(text, str):
        return None
    # The desktop wrote the message for the agent; a code it does not have is its plain failure.
    return BrowserError(_CONTROL.sub(" ", text)[:_MESSAGE_LENGTH], code=code if code in CODES else "failed")


def add_route(  # noqa: PLR0913 - the address, who may connect, and the two bridges
    app: FastAPI,
    *,
    token: "BridgeSlots | BridgeSlot | str | Callable[[], str | None] | None",
    port: int | None,
    bridge: Callable[[], BrowserBridge | None],
    cookies: Callable[[], BrowserBridge | None] = lambda: None,
    stopping: Stopping | None = None,
) -> None:
    """Add `/api/browser-bridge` to `app`.

    `token` is the bridge token, or None when no desktop app started or attached to this service; a callable reads
    the token a desktop app registered later through `hz ui attach`, and a `BridgeSlot` also learns while a desktop
    is connected, so it refuses another token meanwhile. `BridgeSlots` adds the Mac app's slot for the cookie import.
    `bridge()` is the kernel's bridge, `cookies()` its bridge for that import, or None while the module is not loaded.
    """
    tabs = token.tabs if isinstance(token, BridgeSlots) else token
    slot = tabs if isinstance(tabs, BridgeSlot) else None
    read = tabs.current if isinstance(tabs, BridgeSlot) else tabs
    current: list[_Desktop] = []
    importing: list[_Desktop] = []

    @app.websocket(PATH)
    async def browser_bridge(websocket: WebSocket) -> None:
        given = read() if callable(read) else read
        places: dict[str, _Place] = {}
        if given is not None and (link := bridge()) is not None:
            proven = isinstance(token, BridgeSlots) and token.proven
            places["tabs"] = _Place(link, current, slot, given, proven=proven)
        if isinstance(token, BridgeSlots) and token.cookies.current() is not None and (link := cookies()) is not None:
            places["cookies"] = _Place(link, importing, token.cookies, proven=True)
        await session(websocket, places, port=port, stopping=stopping)


@dataclass(frozen=True)
class _Place:
    """What a socket may be the end of: a kernel's bridge, and the one connected to it now."""

    bridge: BrowserBridge
    holder: list["_Desktop"]
    slot: BridgeSlot | None = None
    token: str | None = None
    proven: bool = False
    """Whether the app proves that it knows the token instead of sending it; then hz takes it in no other way."""

    def admits(self, given: str) -> bool:
        """Whether `given` is this place's token; a slot's may have changed since the socket opened."""
        if self.slot is not None:
            return self.slot.admit(given)
        return self.token is not None and hmac.compare_digest(given.encode(), self.token.encode())


async def session(
    websocket: WebSocket, places: "dict[str, _Place]", *, port: int | None, stopping: Stopping | None = None
) -> None:
    """Serve one desktop app on `websocket` until either side closes it, a newer one connects or the server stops.

    Its token names which of `places` it is the end of. A place's holder is the app connected there, so a newer one
    can end it; its slot learns that one is connected, from its hello until its socket is gone.
    """
    headers = websocket.headers
    problem = _kit.request_refusal(headers, _kit.LOOPBACK, port, host_help=_kit.WEB_HOST_HELP)
    if not places or problem or headers.get("origin") is None:
        await websocket.close(code=POLICY_VIOLATION, reason="Refused: only the desktop app on this computer connects.")
        return
    await websocket.accept()
    where = f"127.0.0.1:{port}" if port is not None else headers.get("host", "")
    place = await _place_of(websocket, places, where)
    if place is None:
        # An app that hung up first is no error: closing then raises, and would fill the log at each of its calls.
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):
            await websocket.close(code=POLICY_VIOLATION, reason="Refused: the hello frame or the token is wrong.")
        return
    desktop = _Desktop(websocket)
    holder = place.holder
    if holder:
        log_event(audit, "browser.bridge.reconnected")
    for older in holder:
        older.replaced.set()
    holder[:] = [desktop]
    try:
        if not await _said(websocket, {"ready": True, "version": VERSION}):
            return
        place.bridge.connect(desktop)
        with (stopping or Stopping()).watch() as stopped:
            await _serve(desktop, stopped)
    finally:
        if place.slot is not None:
            place.slot.leave()
        place.bridge.disconnect(desktop)
        desktop.close()
        if desktop in holder:
            holder.remove(desktop)


async def _said(websocket: WebSocket, frame: dict[str, JsonValue]) -> bool:
    """Whether `frame` went out; False when the other side hung up."""
    try:
        await websocket.send_text(json.dumps(frame))
    except (RuntimeError, WebSocketDisconnect):
        return False
    return True


async def _first(websocket: WebSocket) -> dict[str, object]:
    """The next frame within `HELLO_SECONDS`; empty for none and for anything that is no object."""
    try:
        frame: object = json.loads(await asyncio.wait_for(websocket.receive_text(), HELLO_SECONDS))
    except (TimeoutError, WebSocketDisconnect, ValueError, KeyError, RuntimeError):
        return {}
    return cast("dict[str, object]", frame) if isinstance(frame, dict) else {}


async def _place_of(websocket: WebSocket, places: "dict[str, _Place]", where: str) -> "_Place | None":
    """Which of `places` the socket is the end of, by an exact hello; None for any other first frame.

    It holds a random value (`_proven`), and `place` for the desktop app's; an older desktop app's holds its token.
    """
    hello = await _first(websocket)
    if hello.get("hello") != HELLO or hello.get("version") != VERSION or isinstance(hello.get("version"), bool):
        return None
    token, nonce = hello.get("token"), hello.get("nonce")
    if set(hello) == {"hello", "version", "token"} and isinstance(token, str) and _TOKEN.fullmatch(token):
        old = places.get("tabs")
        return old if old is not None and not old.proven and old.admits(token) else None
    if set(hello) - {"place"} != {"hello", "version", "nonce"}:
        return None
    one = places.get(str(hello.get("place", "cookies")))
    known = one is not None and one.proven and isinstance(nonce, str) and _TOKEN.fullmatch(nonce)
    return one if known and await _proven(websocket, cast("_Place", one), cast("str", nonce), where) else None


def proof(token: str, side: str, where: str, theirs: str, ours: str) -> str:
    """That `side` (`hz` or `app`) knows `token`, for this one connection at `where`; it tells nothing of the token."""
    said = f"heinzel-cookie-bridge-v1\n{side}\n{where}\n{theirs}\n{ours}"
    return hmac.new(token.encode(), said.encode(), hashlib.sha256).hexdigest()


async def _proven(websocket: WebSocket, place: "_Place", nonce: str, where: str) -> bool:
    """Whether the app knows this place's token, once this hz has shown it that it does; neither sends it (ADR 0189).

    So a program that listens on hz's port while hz is down learns nothing it could use later. `where` is in the proof,
    so one that listens elsewhere can't pass the frames on either.
    """
    token = None if place.slot is None else place.slot.current()
    if token is None:
        return False
    ours = secrets.token_urlsafe(32)
    if not await _said(websocket, {"nonce": ours, "proof": proof(token, "hz", where, nonce, ours)}):
        return False
    answer = await _first(websocket)
    given = answer.get("proof")
    return (
        set(answer) == {"proof"}
        and isinstance(given, str)
        and _PROOF.fullmatch(given) is not None
        and hmac.compare_digest(given.encode(), proof(token, "app", where, nonce, ours).encode())
        and place.admits(token)
    )


async def _serve(desktop: _Desktop, stopped: asyncio.Event) -> None:
    """Read the desktop's frames until it leaves, is replaced, breaks the protocol or the server stops."""
    websocket = desktop.websocket
    ends = [asyncio.ensure_future(stopped.wait()), asyncio.ensure_future(desktop.replaced.wait())]
    try:
        while True:
            reading = asyncio.ensure_future(websocket.receive_text())
            await asyncio.wait([reading, *ends], return_when=asyncio.FIRST_COMPLETED)
            if not reading.done():
                reading.cancel()
                with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
                    await reading
                reason = "A newer desktop app connected." if desktop.replaced.is_set() else "The web app stopped."
                await websocket.close(code=GOING_AWAY, reason=reason)
                return
            try:
                frame: object = json.loads(reading.result())
            except (WebSocketDisconnect, RuntimeError, KeyError):
                return
            except ValueError:
                frame = None
            if not desktop.take(frame):
                await websocket.close(code=PROTOCOL_ERROR, reason="Refused: not a frame of the browser bridge.")
                return
    finally:
        for end in ends:
            end.cancel()
