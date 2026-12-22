"""Pairing endpoints of the web head (ADR 0046): the app asks for a device token with its session token, or forgets it.

Under `/api/_web/`, a path no module's operation can take (module names have no underscore in front), outside the
OpenAPI schema, behind the API's middleware like every call. Whoever pairs with a session, or says which paired device
it is already, ties the two: removing the device ends that session too, so it can't pair itself again (`_sign_ins`).

A device is its record, not its key. The sign-in the Mac app shares through iCloud gets a new key every two weeks; what
the devices that use it registered and have open goes on.

A pairing that ended unused ends like one the person removed, with everything the device held, and is said once: every
use is refused the moment the 30 days are over, and `ending_unused` takes the record away with the rest.
"""

import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from typing import TYPE_CHECKING

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from heinzel.heads import _kit
from heinzel.heads.web._sign_ins import SignIns
from heinzel.heads.web._widget_fence_routes import paired_token
from heinzel.kernel import NoticeKind, Notifications
from heinzel.modules.system.client import DeviceAccess, McpToken, Removal

if TYPE_CHECKING:
    from heinzel.kernel import _head_view

FORBIDDEN = 403
SHARED_SIGN_IN = "iCloud sign-in"
"""What the Mac app calls the sign-in it shares with the person's other devices (`CloudSignInPlan.deviceName`)."""
EVERY_SECONDS = 3600.0
FIRST_SECONDS = 60.0
"""How long after its start the server looks first: a start has more urgent work."""


class Pairing(BaseModel):
    """What the app says about itself when it asks for a device token."""

    name: str = Field(default="", max_length=200, description="What it calls itself, e.g. `Chrome on macOS`.")


class Kept(BaseModel):
    """The device token a page keeps beside the session it calls with."""

    token: str = Field(max_length=200, description="The device token.")


def add_pairing(app: FastAPI, access: DeviceAccess, sessions: SignIns, unpaired: Callable[[bool], object]) -> None:
    """Add `/_web/device` and `/_web/link`: what a page signed in with a link may ask, and what a paired device may.

    `unpaired` ends what a device registered elsewhere, its pushes, once it is unpaired; it learns whether that was the
    last one.
    """
    _for_session(app, access, sessions)
    _for_device(app, access, unpaired)


def _session(request: Request) -> str | None:
    """The session this request came with; None for a device token, which never makes more of itself."""
    session = getattr(request.state, "session", None)
    return session if getattr(request.state, "auth", None) == "session" and isinstance(session, str) else None


def _for_others(request: Request, name: str) -> bool:
    """Whether this Mac's own app asks for the sign-in it shares through iCloud: that one is not the app's own device.

    Through a proxy the name means nothing: whoever is elsewhere pairs for itself.
    """
    here = request.headers.get("host", "").rsplit(":", 1)[0] in _kit.LOOPBACK
    return name == SHARED_SIGN_IN and here and not any(header in request.headers for header in _kit.PROXY_HEADERS)


def _refused(problem: str) -> JSONResponse:
    return JSONResponse(status_code=FORBIDDEN, content={"error": f"Refused: {problem}"})


def _for_session(app: FastAPI, access: DeviceAccess, sessions: SignIns) -> None:
    """`POST` pairs, `PUT` says which paired device this page is already; `/_web/link` makes a link to hand on."""

    @app.post("/_web/device", include_in_schema=False)
    async def pair(request: Request, body: Pairing) -> JSONResponse:
        # Only the token `hz ui serve` opened this tab with may pair.
        if (session := _session(request)) is None:
            return _refused("pair with the link `hz ui serve` opened, not with a device token.")
        if _for_others(request, body.name):
            device, token = access.devices.pair_shared(body.name)
        else:
            device, token = access.devices.pair(body.name)
            sessions.holds(session, device.id)  # whoever pairs with a session ends with the device, that session too
        return JSONResponse({"id": device.id, "name": device.name, "token": token})

    @app.put("/_web/device", include_in_schema=False)
    async def keep(request: Request, body: Kept) -> JSONResponse:
        session, device = _session(request), access.devices.check(body.token)
        if session is None or device is None:
            return _refused("not a paired device's token.")
        sessions.holds(session, device.id)
        return JSONResponse({"id": device.id, "name": device.name})

    @app.post("/_web/link", include_in_schema=False)
    async def link(request: Request) -> JSONResponse:
        if (session := _session(request)) is None:
            return _refused("make a link where you signed in with one.")
        return JSONResponse({"token": sessions.new(by=session)})


def _for_device(app: FastAPI, access: DeviceAccess, unpaired: Callable[[bool], object]) -> None:
    """`GET` says what goes with this device, for the question before `DELETE` forgets it."""

    def this(request: Request) -> str:
        # The device the request authenticated as, never one it names: a device asks for and forgets only itself.
        device = getattr(request.state, "device", None)
        return device if isinstance(device, str) else ""

    @app.get("/_web/device", include_in_schema=False)
    async def holds(request: Request) -> JSONResponse:
        plan = access.plan(this(request))
        if not plan.devices:
            return _refused("only a paired device asks this.")
        return JSONResponse({"id": this(request), "tokens": _names(plan.tokens), "unknown": _names(plan.unknown)})

    @app.delete("/_web/device", include_in_schema=False)
    async def forget(request: Request, whole: bool = False) -> JSONResponse:
        # The Mac app renews the shared sign-in by making a new key and deleting the old one: that removes nothing.
        # Whoever means the device itself says `whole`; then it goes, in the middle of a renewal too.
        device = this(request)
        if device and not whole and access.devices.let_go(paired_token(request)):
            return JSONResponse({"revoked": []})
        gone = access.remove(device).devices if device not in {"", "all"} else []
        # After the answer: the relay may be slow, and nothing is sent to an unpaired device meanwhile anyway.
        ends = BackgroundTask(lambda: unpaired(access.devices.nobody())) if gone else None
        return JSONResponse({"revoked": [d.id for d in gone]}, background=ends)


def _names(tokens: list[McpToken]) -> list[dict[str, str]]:
    return [{"id": token.id, "actor": token.actor, "scope": token.scope} for token in tokens]


def end_unused(kernel: "_head_view.HeadKernel", access: DeviceAccess) -> Removal:
    """Remove the devices whose pairing ended unused, with everything they held, and say so."""
    removed = access.remove_unused()
    if not removed.devices or not kernel.provides(Notifications):
        return removed
    notifications = kernel.resolve(Notifications)
    notifications.device_unpaired(last=access.devices.nobody())
    for device in removed.devices:
        own = Removal([device], [token for token in removed.tokens if token.device == device.id], removed.unknown)
        notifications.emit(
            NoticeKind.DOCTOR,
            f"{device.name} was unpaired: unused for 30 days",
            " ".join(
                [
                    "It gets no more push notices and needs a new sign-in link to open Heinzel.",
                    *own.words(),
                ]
            ),
            route="/settings",
            command="hz ui serve --devices",
            key=f"device-ended:{device.id}",
        )
    return removed


@contextmanager
def ending_unused(kernel: "_head_view.HeadKernel", access: DeviceAccess) -> Generator[None]:
    """Look every hour while the server runs.

    Yields:
        Nothing; the looking ends with the block.
    """
    done = threading.Event()

    def look() -> None:
        wait = FIRST_SECONDS
        while not done.wait(wait):
            wait = EVERY_SECONDS
            end_unused(kernel, access)

    threading.Thread(target=look, name="hz-unused-devices", daemon=True).start()
    try:
        yield
    finally:
        done.set()
