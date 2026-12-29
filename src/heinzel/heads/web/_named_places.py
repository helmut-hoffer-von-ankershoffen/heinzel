"""How an app tells hz of the places its person named, and hears what it shall watch (ADR 0264).

Two doors with one body and one answer. An app that is paired signs `POST /api/_web/device-action/place` with the key
of its device. The Mac app speaks to its own hz at `POST /api/_web/place/named`, with the proof that it is that app, as
it does for the place of the workspace. No body and no answer goes into a log, and a browser has neither door.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Callable
from http import HTTPStatus
from typing import TYPE_CHECKING, Final, cast

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import JsonValue
from starlette.concurrency import run_in_threadpool

from heinzel.heads.web._place import is_this_macs_app
from heinzel.kernel import Notifications
from heinzel.services.core._user_features import users_feature_enabled
from heinzel.spec._errors import HeinzelError
from heinzel.spec._named_places import NamedPlaces

if TYPE_CHECKING:
    from heinzel.kernel._head_view import HeadKernel

ACTION: Final = "place"
SCOPE: Final = "attention"
PATH: Final = "/_web/place/named"
MAX_BODY: Final = 16 * 1024
_SWITCH: Final = "home_and_work"
_NO_STORE: Final = {"Cache-Control": "no-store"}

type Answer = tuple[int, dict[str, JsonValue]]


def _on() -> bool:
    return users_feature_enabled(_SWITCH)


def _told(kernel: "HeadKernel", credential: str, body: bytes) -> Answer:
    """What hz answers to one body, whichever door it came through."""
    if not _on() or not kernel.provides(NamedPlaces):
        return HTTPStatus.NOT_FOUND, {"error": "Not found"}
    try:
        answer = kernel.resolve(NamedPlaces).told(credential, body)
    except HeinzelError:  # the list can't be read or is in use: the app keeps what it has and comes again
        return HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Your places can't be read right now."}
    if answer is None:
        return HTTPStatus.UNPROCESSABLE_ENTITY, {"error": "This says nothing of your places."}
    return HTTPStatus.OK, cast("dict[str, JsonValue]", answer)


async def _body(request: Request) -> bytes | None:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY:
            return None
        body.extend(chunk)
    return bytes(body)


def add_named_places(app: FastAPI, kernel: "HeadKernel", secret: Callable[[], str | None] = lambda: None) -> None:
    """Open both doors. `secret`: what the Heinzel app on this Mac gave its last attach; None while there is none."""

    def signed(device: str, body: bytes) -> Answer:
        parent = kernel.resolve(Notifications).action_parent(device)
        if parent is None:
            return HTTPStatus.UNAUTHORIZED, {"error": "This device is not paired any more."}
        return _told(kernel, f"device:{parent}", body)

    if kernel.provides(Notifications):
        kernel.resolve(Notifications).add_device_action(ACTION, SCOPE, signed, _on)

    @app.post(PATH, include_in_schema=False)
    async def named(request: Request) -> JSONResponse:
        body = await _body(request)
        if body is None:
            return JSONResponse({"error": "Too large."}, status_code=413, headers=_NO_STORE)
        if not is_this_macs_app(request, body, secret()):
            refused = "Refused: only the Heinzel app on this Mac speaks here."
            return JSONResponse({"error": refused}, status_code=403, headers=_NO_STORE)
        status, answer = await run_in_threadpool(_told, kernel, "session", body)
        return JSONResponse(answer, status_code=status, headers=_NO_STORE)


__all__ = ["ACTION", "PATH", "add_named_places"]
