"""The cards Heinzels made for the person's devices: three readings for the widget's credential, one signed press.

The app has one widget for all of them and gets finished trees of parts, never code (ADR 0249). `widget-cards` is the
list for its picker, `widget-card` one card by id or place, `widget-picture` a picture a card names. They take the
credential of the widget snapshot and answer like it: no-store, an ETag of this credential, 304, and 401 for another
workspace. A press comes as the device action `widget-press`, signed by the device's action key (ADR 0181, scope
`widget.press`), since the widget's credential only reads.

The Mac's widget has no network, so its app asks through the page: `my-widget-…` are the same four behind the page's own
sign-in and every check of the API.

While the feature `native_widgets` is off, none of them is there: 404.
"""

import base64
import binascii
import json
import secrets
from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError
from starlette.concurrency import run_in_threadpool

from heinzel import Config, Settings
from heinzel.heads.web._widget import NO_STORE, conditional_tag
from heinzel.heads.web._widget_fence_routes import RequestTooLargeError, _read_body  # pyright: ignore[reportPrivateUsage] - an older hz that updates itself lacks a public name
from heinzel.heads.web._widget_renew import add_widget_renewal
from heinzel.kernel import (
    KERNEL_SECTION,
    CallIdentity,
    CurrentUser,
    HeinzelError,
    Notifications,
    OperationLet,
    feature_enabled,
)
from heinzel.kernel._identity import LOCAL_READ_PERMISSIONS, PRIVATE_WRITE

if TYPE_CHECKING:
    from heinzel.heads.web._widget import WidgetDevices
    from heinzel.kernel import _head_view

FEATURE = "native_widgets"
SCOPE = "widget.press"
ACTION = "widget-press"
VERSION = "1"
MAX_CARD = 128 * 1024
_REFUSED = {
    "gone": HTTPStatus.NOT_FOUND,
    "empty": HTTPStatus.NOT_FOUND,
    "changed": HTTPStatus.CONFLICT,
    "often": HTTPStatus.TOO_MANY_REQUESTS,
}
_SECRET = secrets.token_urlsafe(32)
"""For the tags of the page's own readings: another one with each start, so a tag says nothing."""

Answer = tuple[int, dict[str, JsonValue]]


class Press(BaseModel):
    """One press on a card: which button of which card, as the person saw it, and the id of this press."""

    model_config = ConfigDict(extra="forbid", strict=True)
    id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")]
    revision: Annotated[str, Field(max_length=80)]
    key: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")]
    press: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")]


def _enabled() -> bool:
    """The person's own files, read afresh: a project's hz.toml can't switch the feature. Off when unreadable."""
    try:
        return feature_enabled(Config.load(Path.home()).settings(Settings, KERNEL_SECTION), FEATURE)
    except (HeinzelError, OSError, ValueError):
        return False


def _operation(kernel: "_head_view.HeadKernel", name: str) -> OperationLet:
    """One of hz's own operations; a plugin's of the same name is none.

    Raises:
        HeinzelError: If it isn't there.
    """
    for record, op in kernel.lets(OperationLet):
        if record.qualname == "heinzel" and record.origin.builtin and op.name == name:
            return op
    msg = "Widgets are unavailable"
    raise HeinzelError(msg)


def card_operation(kernel: "_head_view.HeadKernel") -> OperationLet:
    """The list of the cards on the devices.

    Raises:
        HeinzelError: If it isn't there.
    """
    return _operation(kernel, "device-cards")


def _no(error: str, status: int) -> JSONResponse:
    return JSONResponse({"error": error}, status_code=status, headers=NO_STORE)


def _why(error: HeinzelError) -> JSONResponse:
    """The one word a device gets; every card that isn't on a device is gone in the same way."""
    why = getattr(error, "why", "")
    return _no(why, _REFUSED[why]) if why in _REFUSED else _no("unavailable", HTTPStatus.SERVICE_UNAVAILABLE)


def _conditional(request: Request, body: dict[str, Any], secret: str) -> Response:
    """The body with its tag, or 304 when the asker has it; the clock is no part of the tag."""
    said = {name: value for name, value in body.items() if name not in {"generated_at", "fresh_until", "look_again"}}
    tag = conditional_tag(secret, json.dumps(said, sort_keys=True, separators=(",", ":")))
    headers = {**NO_STORE, "ETag": tag}
    asked = {value.strip().removeprefix("W/") for value in request.headers.get("if-none-match", "").split(",")}
    if "*" in asked or tag.removeprefix("W/") in asked:
        return Response(
            status_code=HTTPStatus.NOT_MODIFIED,
            headers={**headers, "X-Hz-Widget-Observed-At": datetime.now(UTC).isoformat()},
        )
    return JSONResponse(body, headers=headers)


class _Cards:
    """What both ways in share: the widget's credential, and the page's own sign-in."""

    def __init__(self, kernel: "_head_view.HeadKernel") -> None:
        self._kernel = kernel

    def _body(self, workspace: str, found: BaseModel) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        return {"version": 1, "generated_at": now, **found.model_dump(mode="json"), "workspace_id": workspace}

    def cards(self, request: Request, workspace: str, secret: str) -> Response:
        """The list for the picker."""
        if request.query_params.get("version", VERSION) != VERSION:
            return _no("version", HTTPStatus.BAD_REQUEST)
        found = self._kernel.invoke(_operation(self._kernel, "device-cards"))
        return _conditional(request, self._body(workspace, found), secret)

    def card(self, request: Request, workspace: str, secret: str) -> Response:
        """One card, by `id` or by `place`."""
        asked = request.query_params
        name, place = asked.get("id"), asked.get("place")
        if asked.get("version", VERSION) != VERSION:
            return _no("version", HTTPStatus.BAD_REQUEST)
        if (name is None) == (place is None) or (place is not None and place not in {"1", "2", "3", "4"}):
            return _no("query", HTTPStatus.BAD_REQUEST)
        chosen: dict[str, Any] = {"place": int(place)} if place is not None else {"card_id": name}
        if name is not None and not _is_name(name):
            return _no("gone", HTTPStatus.NOT_FOUND)
        found = self._kernel.invoke(_operation(self._kernel, "device-card"), **chosen)
        body = self._body(workspace, found)
        if len(json.dumps(body, separators=(",", ":")).encode()) > MAX_CARD:
            return _no("unavailable", HTTPStatus.SERVICE_UNAVAILABLE)
        return _conditional(request, body, secret)

    def picture(self, request: Request, _workspace: str, _secret: str) -> Response:
        """A picture that a card on a device shows now; its id is another one when the picture is."""
        name = request.query_params.get("id", "")
        if not _is_name(name):
            return _no("gone", HTTPStatus.NOT_FOUND)
        found = self._kernel.invoke(_operation(self._kernel, "device-picture"), picture_id=name)
        try:
            picture = base64.b64decode(found.jpeg, validate=True)
        except (binascii.Error, ValueError):
            return _no("unavailable", HTTPStatus.SERVICE_UNAVAILABLE)
        return Response(picture, media_type="image/jpeg", headers={**NO_STORE, "X-Content-Type-Options": "nosniff"})

    def press(self, body: bytes, workspace: str) -> JSONResponse:
        """One press; what the button does is what hz has under its key."""
        try:
            press = Press.model_validate_json(body)
        except (ValidationError, ValueError, RecursionError):
            return _no("press", HTTPStatus.UNPROCESSABLE_ENTITY)
        try:
            found = self._kernel.invoke(
                _operation(self._kernel, "press-device-card"),
                card_id=press.id,
                revision=press.revision,
                key=press.key,
                press=press.press,
            )
        except HeinzelError as refused:
            return _why(refused)
        return JSONResponse(self._body(workspace, found), headers=NO_STORE)


def _is_name(name: str) -> bool:
    return 0 < len(name) <= 80 and name.isascii() and name.replace("-", "").replace("_", "").isalnum()  # noqa: PLR2004


type _Read = Callable[[Request, str, str], Response]


class _WaysIn:
    """Who may ask: the widget with its credential, the page with its sign-in, a device with its signature."""

    def __init__(self, cards: _Cards, user: CurrentUser, devices: "WidgetDevices") -> None:
        self._cards, self._user, self._devices = cards, user, devices

    @staticmethod
    def _answered(answer: Callable[[], Response]) -> Response:
        """Everything is a 404 while the feature is off, and nothing of an error goes out."""
        if not _enabled():
            return _no("Not found", HTTPStatus.NOT_FOUND)
        try:
            return answer()
        except HeinzelError as refused:
            return _why(refused)
        except (OSError, ValueError):
            return _no("unavailable", HTTPStatus.SERVICE_UNAVAILABLE)

    def _with_credential(self, request: Request, read: _Read) -> Response:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        workspace = request.headers.get("x-hz-workspace-id", "")
        owner = self._user.owner()
        device = self._devices.widget_check(token, owner.id, workspace) if scheme == "Bearer" else None
        if not device:
            return _no("Invalid widget credential.", HTTPStatus.UNAUTHORIZED)
        with self._user.using(CallIdentity(owner, "web-device", device, "hz-widget", LOCAL_READ_PERMISSIONS)):
            return read(request, workspace, token)

    def for_the_widget(self, read: _Read) -> Callable[[Request], Response]:
        """A reading for the widget itself."""

        def route(request: Request) -> Response:
            return self._answered(lambda: self._with_credential(request, read))

        return route

    def for_the_page(self, read: _Read) -> Callable[[Request], Response]:
        """The same for the page, whose sign-in the API has checked."""

        def route(request: Request) -> Response:
            return self._answered(lambda: read(request, self._devices.widget_workspace(), _SECRET))

        return route

    async def pressed_on_the_page(self, request: Request) -> Response:
        """A press that the Mac's app hands to its page."""
        if not _enabled():
            return _no("Not found", HTTPStatus.NOT_FOUND)
        try:
            body = bytes(await _read_body(request))
        except RequestTooLargeError:
            return _no("press", HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        # A look may take a while: beside the server's loop, as FastAPI runs a plain function.
        return await run_in_threadpool(self._answered, lambda: self._press(body))

    def _press(self, body: bytes) -> JSONResponse:
        return self._cards.press(body, self._devices.widget_workspace())

    def signed(self, device: str, body: bytes) -> Answer:
        """A press whose signature was checked."""
        identity = CallIdentity(
            self._user.owner(), "web-device", device, "hz-device-action", frozenset({PRIVATE_WRITE})
        )
        with self._user.using(identity):
            answer = self._answered(lambda: self._press(body))
        return answer.status_code, json.loads(bytes(answer.body))


def add_widget_cards(
    app: FastAPI, endpoints: FastAPI, devices: "WidgetDevices", kernel: "_head_view.HeadKernel"
) -> None:
    """Add the readings for the widget and for the page, and the signed press."""
    cards = _Cards(kernel)
    ways = _WaysIn(cards, kernel.resolve(CurrentUser), devices)
    for name, read in (("cards", cards.cards), ("card", cards.card), ("picture", cards.picture)):
        app.add_api_route(f"/api/_web/widget-{name}", ways.for_the_widget(read), include_in_schema=False)
        endpoints.add_api_route(f"/_web/my-widget-{name}", ways.for_the_page(read), include_in_schema=False)
    endpoints.add_api_route(
        "/_web/my-widget-press", ways.pressed_on_the_page, methods=["POST"], include_in_schema=False
    )
    if kernel.provides(Notifications):
        kernel.resolve(Notifications).add_device_action(ACTION, SCOPE, ways.signed, _enabled)
    add_widget_renewal(app, devices, kernel.resolve(CurrentUser), _enabled)


__all__ = ["add_widget_cards"]
