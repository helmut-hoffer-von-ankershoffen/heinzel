"""What stays open for a device or an agent ends when it is removed (ADR 0046).

A request is checked when it arrives. A terminal, an event stream or an MCP stream stays open long after that, and the
removal may come from another process (`hz ui serve --revoke`). So while one is open, the server asks again every
`LOOK_SECONDS` whether its owner may still be here, and ends it when not. When it can't tell, because the store can't be
read, it ends after `TRUST_SECONDS`: a fault never keeps a removed device connected.
"""

import asyncio
import logging
import time
from collections.abc import Callable

import anyio
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from heinzel.kernel._logging import log_event

LOOK_SECONDS = 1.0
"""How long a removed device or agent may keep what it had open."""
TRUST_SECONDS = 30.0
"""How long the last good look counts while the store can't be read."""
REMOVED = "This device was removed. Pair it again with a new link from hz ui open."
"""The close reason the app shows as it is."""

log = logging.getLogger(__name__)
Allowed = Callable[[], bool]


async def removed(allowed: Allowed, *, clock: Callable[[], float] = time.monotonic) -> None:
    """Return as soon as `allowed` says no, or can't say for `TRUST_SECONDS`."""
    trusted = clock()
    while True:
        try:
            if not allowed():  # a short file read, here on purpose: busy worker threads must not delay it
                return
            trusted = clock()
        except Exception as exc:  # noqa: BLE001 - whatever went wrong, it is no yes: nobody else ends what is open
            if clock() - trusted >= TRUST_SECONDS:
                log_event(log, "web.removed.unknown", level=logging.WARNING, problem=type(exc).__name__)
                return
        await asyncio.sleep(LOOK_SECONDS)


async def while_allowed(app: ASGIApp, scope: Scope, receive: Receive, send: Send, owner: Callable[[], Allowed]) -> None:
    """Answer one HTTP request with `app`; a response that stays open ends when its owner is removed.

    `owner` is asked once the response starts, when the request has been authenticated: it returns the question to
    repeat. A response of a known length is one answer to an authenticated request and is left alone.
    """
    streaming = asyncio.Event()
    finished = gone = False
    failed: Exception | None = None

    async def watched(message: Message) -> None:
        nonlocal finished
        if message["type"] == "http.response.start":
            if not any(name.lower() == b"content-length" for name, _ in message.get("headers", ())):
                streaming.set()
        elif message["type"] == "http.response.body" and not message.get("more_body", False):
            finished = True
        await send(message)

    async def ending() -> None:
        nonlocal gone
        await streaming.wait()
        await removed(owner())
        gone = True
        both.cancel_scope.cancel()

    # The app stays in the request's own task, so whoever cancels the request still finds its own cancellation.
    async with anyio.create_task_group() as both:
        both.start_soon(ending)
        try:
            await app(scope, receive, watched)
        except Exception as exc:  # noqa: BLE001 - raised below as it is, not as a group's
            failed = exc
        both.cancel_scope.cancel()
    if failed is not None:
        raise failed
    if gone and not finished:
        await send({"type": "http.response.body", "body": b"", "more_body": False})


class DeviceStreams:
    """The ASGI middleware that ends a paired device's open responses, whichever route sends them."""

    def __init__(self, app: ASGIApp, *, still: Callable[[str], bool]) -> None:
        """Serve `app`; `still` says whether a device, or a sign-in link's session, may still be here."""
        self.app = app
        self._still = still

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pass everything on; watch an HTTP response whose request a device or a session authenticated."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        state = scope.setdefault("state", {})  # the API's token check writes the device into it

        def owner() -> Allowed:
            who = state.get("device") or state.get("session")
            return (lambda: self._still(who)) if isinstance(who, str) else (lambda: True)

        await while_allowed(self.app, scope, receive, send, owner)


__all__ = ["LOOK_SECONDS", "REMOVED", "TRUST_SECONDS", "Allowed", "DeviceStreams", "removed", "while_allowed"]
