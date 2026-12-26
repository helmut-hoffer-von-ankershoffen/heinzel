"""Letting the widgets on a device know that a card changed (ADR 0249): their token, and a look each minute.

`widget-push` keeps or drops the token Apple gave a device's widgets. Only that paired device may, over its own
connection; it can name no other. While the server runs it looks once a minute whether a card changed, and
`system.notify` asks the devices whose turn it is to look again. Nothing of a card goes there, only two digests that
stay on this machine: one of the cards anybody may know of, one of the private ones.

While the feature `widget_push` or `native_widgets` is off, there is no route (404) and nothing is looked at.
"""

import hashlib
import json
import logging
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from heinzel.heads.web._widget import NO_STORE
from heinzel.heads.web._widget_cards import FEATURE as CARDS
from heinzel.heads.web._widget_cards import card_operation
from heinzel.heads.web._widget_fence_routes import RequestTooLargeError, _read_body  # pyright: ignore[reportPrivateUsage] - an older hz that updates itself lacks a public name
from heinzel.kernel import CallIdentity, CurrentUser, HeinzelError, Notifications
from heinzel.kernel._identity import LOCAL_READ_PERMISSIONS
from heinzel.kernel._logging import log_event
from heinzel.services.core._user_features import users_feature_enabled

if TYPE_CHECKING:
    from heinzel.kernel import _head_view

FEATURE = "widget_push"
EVERY_SECONDS = 60.0

log = logging.getLogger(__name__)


class Registration(BaseModel):
    """The token of a device's widgets; whose they are is never asked, the connection says it."""

    model_config = ConfigDict(extra="forbid", strict=True)
    token: str = Field(pattern=r"^[0-9a-f]{64,200}$")
    environment: Literal["production", "sandbox"]
    topic: str = Field(max_length=155)


def _on() -> bool:
    return users_feature_enabled(FEATURE) and users_feature_enabled(CARDS)


def _no(error: str, status: int) -> JSONResponse:
    return JSONResponse({"error": error}, status_code=status, headers=NO_STORE)


def add_widget_push(endpoints: FastAPI, kernel: "_head_view.HeadKernel") -> None:
    """Add the one path by which a paired device names its widgets' token, or takes it back."""

    def notifications() -> Notifications | None:
        return kernel.resolve(Notifications) if kernel.provides(Notifications) else None

    @endpoints.api_route("/_web/widget-push", methods=["POST", "DELETE"], include_in_schema=False)
    async def widget_push(request: Request) -> JSONResponse:
        port = notifications()
        if not _on() or port is None:
            return _no("Not found", HTTPStatus.NOT_FOUND)
        if getattr(request.state, "auth", None) != "device":
            return _no("A paired device is required.", HTTPStatus.FORBIDDEN)
        device: str = request.state.device
        try:
            if request.method == "DELETE":
                await run_in_threadpool(port.forget_widgets, device)
            else:
                said = Registration.model_validate_json(bytes(await _read_body(request)))
                await run_in_threadpool(port.register_widgets, device, said.token, said.environment, said.topic)
        except RequestTooLargeError:
            return _no("Too large", HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        except ValidationError:
            return _no("Invalid registration", HTTPStatus.UNPROCESSABLE_ENTITY)
        except (HeinzelError, OSError, ValueError):
            return _no("unavailable", HTTPStatus.SERVICE_UNAVAILABLE)
        return JSONResponse({"registered": request.method == "POST"}, headers=NO_STORE)


def cards_now(kernel: "_head_view.HeadKernel") -> tuple[str, str]:
    """A digest of the cards on the devices that anybody may know of, and one of the private ones."""
    user = kernel.resolve(CurrentUser)
    identity = CallIdentity(user.owner(), "web-device", "widget-push", "hz-widget", LOCAL_READ_PERMISSIONS)
    with user.using(identity):
        lines: list[dict[str, Any]] = kernel.invoke(card_operation(kernel)).model_dump(mode="json")["cards"]

    def digest(cards: list[dict[str, Any]]) -> str:
        return hashlib.sha256(json.dumps(cards, sort_keys=True).encode()).hexdigest()

    # Where a private card stands among the others would show in theirs: `chosen` counts with the private ones.
    places = [{"id": each["id"], "chosen": each.pop("chosen")} for each in lines]
    return digest([each for each in lines if not each["private"]]), digest(
        [*places, *(each for each in lines if each["private"])]
    )


def tell_widgets(kernel: "_head_view.HeadKernel") -> int:
    """One look: how many devices were asked to look again."""
    if not users_feature_enabled(CARDS) or not kernel.provides(Notifications):
        return 0
    return kernel.resolve(Notifications).widgets_look(lambda: cards_now(kernel))


@contextmanager
def telling_widgets(kernel: "_head_view.HeadKernel") -> Generator[None]:
    """Look every minute while the server runs.

    Yields:
        Nothing; the looking ends with the block.
    """
    done = threading.Event()

    def look() -> None:
        while not done.wait(EVERY_SECONDS):
            try:
                tell_widgets(kernel)
            except Exception as exc:  # noqa: BLE001 - one look that failed must not be the last one
                log_event(log, "web.widgets.failed", level=logging.WARNING, problem=type(exc).__name__)

    threading.Thread(target=look, name="hz-widgets", daemon=True).start()
    try:
        yield
    finally:
        done.set()


__all__ = ["add_widget_push", "telling_widgets"]
