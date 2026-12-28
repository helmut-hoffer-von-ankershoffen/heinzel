"""`POST /api/_web/between/{door}`: what another workspace of the same person asks of this one (ADR 0219).

Outside the API's bearer middleware, like the signed device actions: the signature is the only credential, and
`WorkspaceDoors` checks it before anything runs. A bearer neither helps nor hurts. The head reads the request, no query,
at most `MAX_BODY` bytes, each `Heinzel-*` header once, and brings back the answer. Any other door is 404.

While the server runs, a thread of it visits the other workspaces.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import asyncio
import contextlib
import logging
import threading
from collections.abc import Callable, Generator
from http import HTTPStatus
from typing import TYPE_CHECKING, Final

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from heinzel.kernel._logging import get_logger, log_event
from heinzel.spec._between import WorkspaceDoors

if TYPE_CHECKING:
    from heinzel.kernel import _head_view

_EVENTS = get_logger("web.between")
ROUTE: Final = "/api/_web/between/{door}"
MAX_BODY: Final = 64 * 1024
NO_STORE: Final = {"Cache-Control": "no-store"}
_STOP_WAIT: Final = 1.0
"""Seconds a stopping server waits for a visit; one that is on its way is done again by the next server."""


def _doors(kernel: "_head_view.HeadKernel") -> WorkspaceDoors | None:
    return kernel.resolve(WorkspaceDoors) if kernel.provides(WorkspaceDoors) else None


def _no(status: HTTPStatus, why: str) -> JSONResponse:
    return JSONResponse({"error": why}, status_code=status, headers=NO_STORE)


def well_formed(request: Request) -> bool:
    """Whether a request has no query and each of hz's own headers at most once."""
    names = [name.lower() for name in request.headers]
    return not request.url.query and all(names.count(name) == 1 for name in names if name.startswith("heinzel-"))


async def read_body(request: Request) -> bytes | None:
    """The body; None when it is longer than it may be, and then the rest is never read."""
    read = bytearray()
    async for chunk in request.stream():
        read += chunk
        if len(read) > MAX_BODY:
            return None
    return bytes(read)


def add_between(app: FastAPI, kernel: "_head_view.HeadKernel") -> None:
    """Add the doors to the web head's outer app, before `/api` is mounted."""

    @app.post(ROUTE, include_in_schema=False)
    async def knock(door: str, request: Request) -> Response:
        try:
            doors = _doors(kernel)
            if doors is None or not await asyncio.to_thread(doors.has, door):
                return _no(HTTPStatus.NOT_FOUND, "Not found")
            if not well_formed(request):
                return _no(HTTPStatus.BAD_REQUEST, "Refused")
            if (body := await read_body(request)) is None:
                return _no(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "The request is too large")
            headers = {name.lower(): value for name, value in request.headers.items()}
            answer = await asyncio.to_thread(doors.knock, door, headers, body)
        except Exception as exc:  # noqa: BLE001 - fail closed: no check, no answer
            log_event(_EVENTS, "web.between.failed", level=logging.WARNING, problem=type(exc).__name__)
            return _no(HTTPStatus.SERVICE_UNAVAILABLE, "Not now")
        return Response(answer.body, answer.status, {**NO_STORE, **answer.headers}, media_type="application/json")


@contextlib.contextmanager
def visiting(kernel: "_head_view.HeadKernel", started: Callable[[], bool]) -> Generator[None]:
    """Look after the other workspaces while the block runs, once the server is `started`.

    Yields:
        Nothing.
    """
    over = threading.Event()

    def run() -> None:
        while not started():
            if over.wait(0.2):
                return
        try:
            if (doors := _doors(kernel)) is not None:
                doors.visit_until(over.is_set)
        except Exception as exc:  # noqa: BLE001 - the app goes on without its neighbours
            log_event(_EVENTS, "web.between.ended", level=logging.WARNING, problem=type(exc).__name__)

    thread = threading.Thread(target=run, name="hz-between", daemon=True)
    thread.start()
    try:
        yield
    finally:
        over.set()
        with contextlib.suppress(Exception):
            if (doors := _doors(kernel)) is not None:
                doors.wake()
        thread.join(_STOP_WAIT)


__all__ = ["MAX_BODY", "NO_STORE", "add_between", "read_body", "visiting", "well_formed"]
