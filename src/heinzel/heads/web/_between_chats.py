"""A chat with a Heinzel of another workspace of the same person, both ends of it (ADR 0243).

`POST /api/_web/between/chat` is the door: `WorkspaceChats` checks the signature, the person's switch and hz's short
list of what may be asked. Then this server asks its own API in the same process, as that connection, and sends the
answer part by part, each part signed. While nothing is said an empty part goes over every second, so either side
knows within a second or two that the other one is gone, or that chats were switched off.

`/api/there/{connection}/{heinzel}/{operation}` is for the page: the same operations as at home, done over there. It
stands behind the API's token, and only the person's own window or paired device may ask.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncGenerator, MutableMapping
from functools import partial
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, Final, override
from urllib.parse import urlencode
from weakref import WeakValueDictionary

import anyio.to_thread
from anyio import CapacityLimiter
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from heinzel.heads._errand import ERRAND
from heinzel.heads.web._between import NO_STORE, read_body, well_formed
from heinzel.kernel import CurrentUser
from heinzel.kernel._logging import get_logger, log_event
from heinzel.spec._between import DoorAnswer
from heinzel.spec._between_chats import Came, Errand, WorkspaceChats

if TYPE_CHECKING:
    from starlette.types import Receive, Scope, Send

    from heinzel.kernel import _head_view

_EVENTS = get_logger("web.between")
DOOR: Final = "/api/_web/between/chat"
THERE: Final = "/there/{connection}/{heinzel}/{path:path}"
BEATS: Final = 1.0
"""Seconds of silence before an empty part says that this side is still there."""
LOOKS: Final = 0.5
"""Seconds between two looks whether the person still lets chats in."""
PART: Final = 128 * 1024
"""The most bytes of one part."""
MOST_WAIT: Final = 64
"""So many parts of an answer wait for a reader that is slow; then the operation waits, as for a slow browser."""
AT_ONCE: Final = 8
"""So many threads read what one other workspace says. The rest of this server never waits for them."""
_AT_THE_APP: Final = frozenset({"web-session", "web-device"})
_MEDIA: Final = frozenset({"application/json", "text/event-stream"})
"""What an operation answers with; nothing else of this server goes over."""
_OF_A_BROWSER: Final = ("origin", "cookie", "sec-fetch-site")
"""What another hz never sends: the door is no way in for a page, whatever else the request carries."""

type _Message = MutableMapping[str, Any]


def _chats(kernel: "_head_view.HeadKernel") -> WorkspaceChats | None:
    return kernel.resolve(WorkspaceChats) if kernel.provides(WorkspaceChats) else None


def _no(status: HTTPStatus, why: str) -> JSONResponse:
    return JSONResponse({"error": why}, status_code=status, headers=NO_STORE)


# The door -------------------------------------------------------------------------------------------------------------


class _Inside:
    """One request to this server's own API, in this process, whose answer is read as it is made."""

    def __init__(self, api: FastAPI, errand: Errand, port: int | None) -> None:
        self._api, self._errand = api, errand
        self._host = f"127.0.0.1:{port}" if port is not None else "127.0.0.1"
        self._told: asyncio.Queue[_Message | None] = asyncio.Queue(MOST_WAIT)
        self._over = asyncio.Event()
        self._asked = False
        self._work: asyncio.Task[None] | None = None

    def _scope(self) -> _Message:
        path = f"/{self._errand.path}"
        headers = [(b"host", self._host.encode()), (b"content-length", str(len(self._errand.body)).encode())]
        if self._errand.body:
            headers.append((b"content-type", b"application/json"))
        return {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": self._errand.method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "root_path": "",
            "query_string": urlencode(dict(self._errand.query)).encode(),
            "headers": headers,
            "client": ("127.0.0.1", 0),
            "server": ("127.0.0.1", 0),
            ERRAND: self._errand.connection,
        }

    async def _receive(self) -> _Message:
        if not self._asked:
            self._asked = True
            return {"type": "http.request", "body": self._errand.body, "more_body": False}
        await self._over.wait()
        return {"type": "http.disconnect"}

    async def _send(self, message: _Message) -> None:
        await self._told.put(message)

    async def _run(self) -> None:
        with contextlib.suppress(Exception):  # it broke off: whoever reads hears no end
            await self._api(self._scope(), self._receive, self._send)
        await self._told.put(None)

    def begin(self) -> None:
        """Ask it now."""
        self._work = asyncio.create_task(self._run())

    async def next(self) -> _Message | None:
        """The next thing it says, or that it is still at it; None once it is over."""
        try:
            return await asyncio.wait_for(self._told.get(), BEATS)
        except TimeoutError:
            return {"type": "http.response.body", "body": b"", "more_body": True}

    async def end(self) -> None:
        """Listen no longer. What an operation has begun it finishes, as when a browser leaves."""
        self._over.set()
        if self._work is not None:
            self._work.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._work


def _begins(message: _Message) -> tuple[bytes, bool]:
    """The first part, and whether what follows may go over: only what an operation answers with."""
    kinds = [value.decode("latin-1") for name, value in message["headers"] if name == b"content-type"]
    media = kinds[0].partition(";")[0].strip() if kinds else ""
    known = media in _MEDIA and message["status"] not in {HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN}
    begins = {
        "status": message["status"] if known else HTTPStatus.BAD_GATEWAY,
        "media": media if known else "application/json",
    }
    return json.dumps(begins).encode(), known


async def _parts(inside: _Inside, errand: Errand) -> AsyncGenerator[bytes]:
    """The answer in signed parts: first how it went, then what is said, and at the end that this was all.

    Without that last part the other side takes nothing for whole. It is left out when chats are switched off meanwhile.

    Yields:
        One signed part at a time.
    """
    number, looked = 0, asyncio.get_running_loop().time()

    def sealed(body: bytes, *, last: bool = False) -> bytes:
        nonlocal number
        number += 1
        return errand.seal(number - 1, body, last)

    try:
        while True:
            message = await inside.next()
            now = asyncio.get_running_loop().time()
            if now - looked >= LOOKS:
                looked = now
                if not await run_in_threadpool(errand.stands):
                    return
            if message is None:
                return  # it broke off
            if message["type"] == "http.response.start":
                begins, known = _begins(message)
                yield sealed(begins)
                if not known:
                    yield sealed(b'{"error":"This can\'t go over"}', last=True)
                    return
                continue
            body = bytes(message.get("body", b""))
            for start in range(0, max(len(body), 1), PART):
                yield sealed(body[start : start + PART])
            if not message.get("more_body", False):
                yield sealed(b"", last=True)
                return
    finally:
        await inside.end()


def add_chat_door(app: FastAPI, api: FastAPI, kernel: "_head_view.HeadKernel", port: int | None) -> None:
    """Add the door to the web head's outer app, before the other doors and before `/api` is mounted."""

    @app.post(DOOR, include_in_schema=False)
    async def knock(request: Request) -> Response:
        try:
            chats = _chats(kernel)
            if chats is None or not await run_in_threadpool(chats.has):
                return _no(HTTPStatus.NOT_FOUND, "Not found")
            if not well_formed(request) or any(name in request.headers for name in _OF_A_BROWSER):
                return _no(HTTPStatus.BAD_REQUEST, "Refused")
            if (body := await read_body(request)) is None:
                return _no(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "The request is too large")
            headers = {name.lower(): value for name, value in request.headers.items()}
            errand = await run_in_threadpool(chats.knock, headers, body)
        except Exception as exc:  # noqa: BLE001 - fail closed: no check, no answer
            log_event(_EVENTS, "web.between.failed", level=logging.WARNING, problem=type(exc).__name__)
            return _no(HTTPStatus.SERVICE_UNAVAILABLE, "Not now")
        if isinstance(errand, DoorAnswer):
            return Response(errand.body, errand.status, {**NO_STORE, **errand.headers}, media_type="application/json")
        inside = _Inside(api, errand, port)
        inside.begin()
        return StreamingResponse(_parts(inside, errand), media_type="application/octet-stream", headers=NO_STORE)


# The page -------------------------------------------------------------------------------------------------------------


async def _shown(came: Came, threads: CapacityLimiter) -> AsyncGenerator[bytes]:
    """The answer as the page reads it: an empty part only said that the other side is there.

    Yields:
        What was said, part by part.
    """

    def following() -> bytes | None:
        return next(came.parts, None)

    while (part := await anyio.to_thread.run_sync(following, limiter=threads)) is not None:
        if part:
            yield part


async def _at_once(came: Came, threads: CapacityLimiter) -> Response:
    """An answer that isn't a stream, whole or not at all: a half one is never shown."""
    try:
        with contextlib.closing(came):
            whole = b"".join([part async for part in _shown(came, threads)])
    except Exception as exc:  # noqa: BLE001 - cut off on its way, or no longer allowed: the same for the page
        log_event(_EVENTS, "web.there.cut", level=logging.INFO, problem=type(exc).__name__)
        said = {"error": "The connection broke off on the way", "code": "away"}
        return JSONResponse(said, status_code=HTTPStatus.FAILED_DEPENDENCY, headers=NO_STORE)
    return Response(whole, came.status, NO_STORE, media_type="application/json")


async def _as_it_comes(came: Came, threads: CapacityLimiter) -> AsyncGenerator[bytes]:
    """A stream; one that is cut off just ends, without its `result`, and the page asks how the turn stands.

    Yields:
        What was said, part by part.
    """
    try:
        async for part in _shown(came, threads):
            yield part
    except Exception as exc:  # noqa: BLE001 - the same
        log_event(_EVENTS, "web.there.cut", level=logging.INFO, problem=type(exc).__name__)


class _ChatStream(StreamingResponse):
    """The page may leave while headers or a part are being sent, outside the body iterator."""

    def __init__(self, came: Came, threads: CapacityLimiter) -> None:
        self._came = came
        headers = {**NO_STORE, "X-Accel-Buffering": "no"}
        super().__init__(_as_it_comes(came, threads), came.status, headers, media_type="text/event-stream")

    @override
    async def __call__(self, scope: "Scope", receive: "Receive", send: "Send") -> None:
        with contextlib.closing(self._came):
            await super().__call__(scope, receive, send)


def add_chats_there(api: FastAPI, kernel: "_head_view.HeadKernel") -> None:
    """Add the person's way into the chats of their other workspaces to the web head's API app."""
    readers: WeakValueDictionary[str, CapacityLimiter] = WeakValueDictionary()
    """The threads for each connection, as long as something of it is open."""

    @api.api_route(THERE, methods=["GET", "POST"], include_in_schema=False)
    async def there(connection: str, heinzel: str, path: str, request: Request) -> Response:
        who = kernel.resolve(CurrentUser).context()
        if who.authentication not in _AT_THE_APP or who.audience != "hz-web":
            return _no(HTTPStatus.FORBIDDEN, "Only you talk to your Heinzels in another workspace, in the app")
        if (chats := _chats(kernel)) is None:
            return _no(HTTPStatus.NOT_FOUND, "Not found")
        query = dict(request.query_params)
        if len(query) != len(request.query_params.multi_items()):
            return _no(HTTPStatus.BAD_REQUEST, "Refused")
        if (body := await read_body(request)) is None:
            return _no(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "This is too long to go there")
        if (threads := readers.get(connection)) is None:
            threads = readers[connection] = CapacityLimiter(AT_ONCE)
        asks = partial(chats.ask, connection, heinzel, request.method, path, query, body)
        came = await anyio.to_thread.run_sync(asks, limiter=threads)
        if came.media != "text/event-stream":
            return await _at_once(came, threads)
        return _ChatStream(came, threads)


__all__ = ["DOOR", "add_chat_door", "add_chats_there"]
