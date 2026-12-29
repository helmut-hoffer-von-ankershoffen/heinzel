"""`POST /api/_web/widget-renew`: the widget renews its own reading credential while nobody opens the app.

The page gives it for a day whenever it is open (`_widget_fence_routes`). A widget is there to be looked at without
opening the app, so with the credential it holds it asks for the next one: it makes the new one and sends its SHA-256,
as the page does. Neither the request's body nor the answer holds a credential.

A renewal is no use of the pairing. hz sets the end itself: three days, and never later than 14 days after the page was
last open (`Devices.widget_renew`). `open_by` in each answer is that day. What the page took back it can't renew.

`{"operation": "status"}` asks for the fence's epoch and revision; the rest is the page's own request.
"""

from collections.abc import Callable
from http import HTTPStatus
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, JsonValue, ValidationError
from starlette.concurrency import run_in_threadpool

from heinzel.heads.web._widget_fence_routes import (
    NO_STORE,
    Devices,
    FenceConflictError,
    FencedWidgetRequest,
    FenceRequest,
    RequestTooLargeError,
    _read_body,  # pyright: ignore[reportPrivateUsage] - an older hz that updates itself lacks a public name
    committed,
    paired_token,
    standing,
)
from heinzel.heads.web._workspace_version import (  # type: ignore[attr-defined]  # an updating older hz has only this
    _client as client,  # pyright: ignore[reportPrivateUsage]
)
from heinzel.kernel import CurrentUser, HeinzelError

NOT_OPENED = "Open Heinzel on this device once to keep its widgets up to date"
"""What the widget hears when the page was not open for too long: always this, never the text of an error."""


class _Status(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation: Literal["status"]


def _asked(body: bytes) -> FenceRequest | None:
    """The renewal in `body`; None when it only asks how things stand."""
    try:
        _Status.model_validate_json(body)
    except ValidationError:
        return FenceRequest(**FencedWidgetRequest.model_validate_json(body).model_dump())
    return None


def _done(devices: Devices, holder: tuple[str, str, str], request: FenceRequest | None) -> dict[str, JsonValue] | None:
    """What hz did, or how things stand when nothing was asked; None when the credential doesn't read here."""
    if request is None:
        stands = devices.widget_renewable(*holder)
        return stands and standing(stands[0]) | {"open_by": stands[1].isoformat()}
    renewed = devices.widget_renew(*holder, request)
    return renewed and committed(renewed[0], renewed[1]) | {"open_by": renewed[2].isoformat()}


def _answer(status: HTTPStatus, **body: JsonValue) -> JSONResponse:
    return JSONResponse(body, status_code=status, headers=NO_STORE)


def _refusal(error: Exception) -> JSONResponse:
    if isinstance(error, RequestTooLargeError):
        return _answer(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, error="Widget request too large.")
    if isinstance(error, ValidationError):
        return _answer(HTTPStatus.BAD_REQUEST, error="Invalid widget request.")
    if isinstance(error, client.WidgetNotOpenedError):
        return _answer(HTTPStatus.FORBIDDEN, error=NOT_OPENED, why="open")
    if isinstance(error, FenceConflictError):
        return _answer(HTTPStatus.CONFLICT, error="Widget operation conflict.")
    return _answer(HTTPStatus.SERVICE_UNAVAILABLE, error="Widget fence unavailable.")


def add_widget_renewal(app: FastAPI, devices: Devices, user: CurrentUser, enabled: Callable[[], bool]) -> None:
    """Install the renewal; its credential is all it asks for, so it stands outside the page's own API."""

    @app.post("/api/_web/widget-renew", include_in_schema=False)
    async def renew(request: Request) -> JSONResponse:
        if not enabled():
            return _answer(HTTPStatus.NOT_FOUND, error="Not found")
        holder = paired_token(request), user.owner().id, request.headers.get("x-hz-workspace-id", "")
        try:
            asked = _asked(bytes(await _read_body(request)))
            done = await run_in_threadpool(_done, devices, holder, asked)
        except (HeinzelError, OSError, ValueError) as error:
            return _refusal(error)
        if done is None:
            return _answer(HTTPStatus.UNAUTHORIZED, error="Invalid widget credential.")
        return JSONResponse(done, headers=NO_STORE)
