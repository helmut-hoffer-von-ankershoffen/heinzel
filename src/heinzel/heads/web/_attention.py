"""The meeting countdown over HTTP: `GET /api/_web/attention` and the signed device action `attention`.

Both sit outside the API's bearer middleware. The read takes the widget credential, like the widget snapshot; the
action takes only a paired device's signature (ADR 0181), checked by the injected `Notifications` before `run`.
While the feature `attention_countdown` is off, both answer 404. The `org` module's operations do the work.
"""

from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import JsonValue

from heinzel import Config, Settings
from heinzel.kernel import (
    KERNEL_SECTION,
    CallIdentity,
    CurrentUser,
    HeinzelError,
    Notifications,
    OperationLet,
    feature_enabled,
)
from heinzel.kernel._identity import PRIVATE_READ, PRIVATE_WRITE

if TYPE_CHECKING:
    from heinzel.kernel import _head_view
    from heinzel.services.core._attention_models import AttentionRead

FEATURE = "attention_countdown"
NO_STORE = {"Cache-Control": "no-store"}
UNAVAILABLE = "The meeting countdown is unavailable."


class _Widgets(Protocol):
    """The paired devices' widget credential check."""

    def widget_check(self, token: str, owner: str, workspace: str) -> str | None: ...


def _operation(kernel: "_head_view.HeadKernel", name: str) -> OperationLet | None:
    return next(
        (
            op
            for record, op in kernel.lets(OperationLet)
            if record.qualname == "org" and record.origin.builtin and op.name == name
        ),
        None,
    )


def _enabled() -> bool:
    """The person's own files, read afresh: a project's hz.toml can't switch the feature. Off when unreadable."""
    try:
        return feature_enabled(Config.load(Path.home()).settings(Settings, KERNEL_SECTION), FEATURE)
    except (HeinzelError, OSError, ValueError):
        return False


def countdown(kernel: "_head_view.HeadKernel") -> "AttentionRead | None":
    """The countdown the app shows now, read as this server's owner; None while the feature is off."""
    operation = _operation(kernel, "attention") if _enabled() else None
    if operation is None:
        return None
    with kernel.resolve(CurrentUser).local_read("daemon"):
        found: AttentionRead = kernel.invoke(operation)
    return found


def _act(
    kernel: "_head_view.HeadKernel", user: CurrentUser, device: str, body: bytes
) -> tuple[int, dict[str, JsonValue]]:
    """Run an action whose signature `Notifications` has accepted, as the owner's paired device."""
    try:
        permissions = frozenset({PRIVATE_READ, PRIVATE_WRITE})
        with user.using(CallIdentity(user.owner(), "web-device", device, "hz-device-action", permissions)):
            operation = _operation(kernel, "attention-act")
            if operation is not None:
                answer = kernel.invoke(operation, body=body.decode())
                return answer.status, answer.body
    except (HeinzelError, OSError, ValueError):
        pass
    return HTTPStatus.SERVICE_UNAVAILABLE, {"error": UNAVAILABLE}


def _read(kernel: "_head_view.HeadKernel", user: CurrentUser, devices: _Widgets, request: Request) -> JSONResponse:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    workspace = request.headers.get("x-hz-workspace-id", "")
    try:
        owner = user.owner()
        device = devices.widget_check(token, owner.id, workspace) if scheme == "Bearer" else None
        if not device:
            return JSONResponse({"error": "Invalid widget credential."}, status_code=401, headers=NO_STORE)
        with user.using(CallIdentity(owner, "web-device", device, "hz-widget", frozenset({PRIVATE_READ}))):
            operation = _operation(kernel, "attention")
            if operation is not None:
                return JSONResponse(kernel.invoke(operation).model_dump(mode="json"), headers=NO_STORE)
    except (HeinzelError, OSError, ValueError):
        pass
    return JSONResponse({"error": UNAVAILABLE}, status_code=503, headers=NO_STORE)


def add_attention(app: FastAPI, devices: _Widgets, kernel: "_head_view.HeadKernel") -> None:
    """Install the read route and connect the signed action."""
    user = kernel.resolve(CurrentUser)
    if kernel.provides(Notifications):
        kernel.resolve(Notifications).add_device_action(
            "attention", "attention", lambda device, body: _act(kernel, user, device, body), _enabled
        )

    @app.get("/api/_web/attention", include_in_schema=False)
    def read(request: Request) -> JSONResponse:
        if not _enabled():
            return JSONResponse({"error": "Not found"}, status_code=404, headers=NO_STORE)
        return _read(kernel, user, devices, request)
