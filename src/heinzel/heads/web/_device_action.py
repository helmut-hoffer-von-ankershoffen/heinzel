"""`POST /api/_web/device-action/{name}`: background actions a paired device's action key signs (ADR 0181).

Outside the API's bearer middleware, like the widget snapshot: the signature is the only credential, and the injected
`Notifications` checks it before anything runs. The head only reads the request: no query, at most `MAX_BODY` bytes,
each `Heinzel-*` header once. Without `system.notify`, with
the action's feature off (`push_notices` unless it has its own) or for a name no action has: 404.
"""

import asyncio
import logging
from collections.abc import Callable
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from heinzel.kernel import Notifications
from heinzel.kernel._logging import get_logger, log_event

_EVENTS = get_logger("web.device_action")

PREFIX = "/api/_web/device-action/"
MAX_BODY = 16 * 1024
NO_STORE = {"Cache-Control": "no-store"}
UNAVAILABLE = "Device actions are unavailable right now"


class _RefusedError(Exception):
    def __init__(self, status: HTTPStatus, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _refuse(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status, headers=NO_STORE)


async def _body(request: Request) -> bytes:
    """The body, never read past `MAX_BODY`.

    Raises:
        _RefusedError: If the body is longer.
    """
    chunks, size = list[bytes](), 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY:
            raise _RefusedError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "The request is too large")
        chunks.append(chunk)
    return b"".join(chunks)


def _headers(request: Request) -> dict[str, str]:
    """The request's headers, lower case; a `Heinzel-*` header given twice refuses, so no layer picks another copy.

    Raises:
        _RefusedError: If the request has a query or a repeated `Heinzel-*` header.
    """
    if request.url.query:
        raise _RefusedError(HTTPStatus.BAD_REQUEST, "A device action takes no query")
    names = [name.lower() for name in request.headers]
    if any(names.count(name) > 1 for name in names if name.startswith("heinzel-")):
        raise _RefusedError(HTTPStatus.UNAUTHORIZED, "Refused: a signed header is repeated")
    return {name.lower(): value for name, value in request.headers.items()}


def add_device_actions(app: FastAPI, notifications: Callable[[], Notifications | None]) -> None:
    """Add the signed device-action route to the web head's outer app, before `/api` is mounted."""

    @app.post(PREFIX + "{name}", include_in_schema=False)
    async def act(name: str, request: Request) -> JSONResponse:
        try:
            service = notifications()
            # Nothing of the request is read while there is no such action: off, the route answers only 404.
            if service is None or not service.has_device_action(name):
                return _refuse(HTTPStatus.NOT_FOUND, "Not found")
            headers = _headers(request)
            body = await _body(request)
            status, answer = await asyncio.to_thread(service.device_action, name, headers, body)
        except _RefusedError as refused:
            return _refuse(refused.status, refused.message)
        except Exception as exc:  # noqa: BLE001 - fail closed: no check, no action
            log_event(_EVENTS, "web.device_action.failed", level=logging.WARNING, problem=type(exc).__name__)
            return _refuse(HTTPStatus.SERVICE_UNAVAILABLE, UNAVAILABLE)
        return JSONResponse(answer, status_code=status, headers=NO_STORE)
