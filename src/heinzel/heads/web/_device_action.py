"""`POST /api/_web/device-action/{name}`: background actions a paired device's action key signs (ADR 0181).

Outside the API's bearer middleware, like the widget snapshot: the signature is the only credential, checked by
`DeviceActionCheck` before anything runs. 404 while the feature `push_notices` is off or for a name no action has, so
the surface is exactly the actions registered here. Each action names the one scope it needs.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from heinzel.kernel import KERNEL_SECTION, Config, Settings
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.system.client import Devices
from heinzel.modules.system.notify._device_action import (
    MAX_BODY,
    PREFIX,
    SIGNED_HEADERS,
    DeviceActionCheck,
    DeviceActionRefusedError,
    NonceStore,
)
from heinzel.modules.system.notify._push import ActionScope, PushDevice, Pusher, user_feature

_EVENTS = get_logger("system.notify")

NO_STORE = {"Cache-Control": "no-store"}


@dataclass(frozen=True, slots=True)
class DeviceAction:
    """One background action: the scope it needs and what it does for the verified device with the body."""

    scope: ActionScope
    run: Callable[[PushDevice, bytes], Response]


ACTIONS: Mapping[str, DeviceAction] = {}
"""None yet: the reply and decide actions come with their grants (ADR 0181)."""


def device_action_check(paired: Devices) -> DeviceActionCheck:
    """The check over the person's own push devices and nonces, where `NotifyService.for_user` keeps them."""
    directory = Config.load(Path.home()).settings(Settings, KERNEL_SECTION).state_dir / "notify" / "push"
    return DeviceActionCheck(Pusher(directory), paired.paired, NonceStore(directory), lambda: datetime.now(UTC))


def _refuse(status: HTTPStatus, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status, headers=NO_STORE)


async def _body(request: Request) -> bytes:
    """The body, never read past `MAX_BODY`.

    Raises:
        DeviceActionRefusedError: If the body is longer.
    """
    chunks, size = list[bytes](), 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY:
            raise DeviceActionRefusedError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "body", "The request is too large")
        chunks.append(chunk)
    return b"".join(chunks)


def _signed_headers(request: Request) -> dict[str, str]:
    """The headers the check reads; one given twice refuses, so no layer picks a different copy than the check.

    Raises:
        DeviceActionRefusedError: If a signed header appears more than once, or the request has a query.
    """
    if request.url.query:
        raise DeviceActionRefusedError(HTTPStatus.BAD_REQUEST, "query", "A device action takes no query")
    values = {header: request.headers.getlist(header) for header in SIGNED_HEADERS}
    if any(len(found) > 1 for found in values.values()):
        raise DeviceActionRefusedError(HTTPStatus.UNAUTHORIZED, "repeated header")
    return {header: found[0] for header, found in values.items() if found}


def _checker(check: Callable[[], DeviceActionCheck]) -> DeviceActionCheck:
    try:
        return check()
    except Exception as exc:  # noqa: BLE001 - fail closed: no check, no action
        log_event(_EVENTS, "notify.device_action.failed", level=logging.WARNING, problem=type(exc).__name__)
        raise DeviceActionRefusedError(
            HTTPStatus.SERVICE_UNAVAILABLE, type(exc).__name__, "Device actions are unavailable right now"
        ) from None


def add_device_actions(
    app: FastAPI,
    check: Callable[[], DeviceActionCheck],
    feature: Callable[[], bool] = user_feature,
    actions: Mapping[str, DeviceAction] = ACTIONS,
) -> None:
    """Add the signed device-action route to the web head's outer app, before `/api` is mounted."""

    @app.post(PREFIX + "{name}", include_in_schema=False)
    async def act(name: str, request: Request) -> Response:
        action = actions.get(name)
        if action is None or not feature():
            return _refuse(HTTPStatus.NOT_FOUND, "Not found")
        try:
            headers = _signed_headers(request)
            body = await _body(request)
            device = _checker(check).verify(
                method="POST", path=PREFIX + name, headers=headers, body=body, scope=action.scope
            )
        except DeviceActionRefusedError as refused:
            return _refuse(refused.status, refused.message)
        response = action.run(device, body)
        response.headers.update(NO_STORE)
        return response
