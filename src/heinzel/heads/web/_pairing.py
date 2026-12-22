"""Pairing endpoints of the web head (ADR 0046): the app asks for a device token with its session token, or forgets it.

Under `/api/_web/`, a path no module's operation can take (module names have no underscore in front), outside the
OpenAPI schema, behind the API's middleware like every call. Whoever pairs with a session, or says which paired device
it is already, ties the two: removing the device ends that session too, so it can't pair itself again (`_sign_ins`).
"""

from collections.abc import Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from heinzel.heads import _kit
from heinzel.heads.web._sign_ins import SignIns
from heinzel.modules.system.client import Devices

FORBIDDEN = 403
SHARED_SIGN_IN = "iCloud sign-in"
"""What the Mac app calls the sign-in it shares with the person's other devices (`CloudSignInPlan.deviceName`)."""


class Pairing(BaseModel):
    """What the app says about itself when it asks for a device token."""

    name: str = Field(default="", max_length=200, description="What it calls itself, e.g. `Chrome on macOS`.")


class Kept(BaseModel):
    """The device token a page keeps beside the session it calls with."""

    token: str = Field(max_length=200, description="The device token.")


def add_pairing(app: FastAPI, devices: Devices, sessions: SignIns, unpaired: Callable[[bool], object]) -> None:
    """Add `/_web/device` and `/_web/link`: what a page signed in with a link may ask, and what a paired device may.

    `unpaired` ends what a device registered elsewhere, its pushes, once it is unpaired; it learns whether that was the
    last one.
    """
    _for_session(app, devices, sessions)
    _for_device(app, devices, unpaired)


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


def _for_session(app: FastAPI, devices: Devices, sessions: SignIns) -> None:
    """`POST` pairs, `PUT` says which paired device this page is already; `/_web/link` makes a link to hand on."""

    @app.post("/_web/device", include_in_schema=False)
    async def pair(request: Request, body: Pairing) -> JSONResponse:
        # Only the token `hz ui serve` opened this tab with may pair.
        if (session := _session(request)) is None:
            return _refused("pair with the link `hz ui serve` opened, not with a device token.")
        device, token = devices.pair(body.name)
        if not _for_others(request, body.name):
            sessions.holds(session, device.id)  # whoever pairs with a session ends with the device, that session too
        return JSONResponse({"id": device.id, "name": device.name, "token": token})

    @app.put("/_web/device", include_in_schema=False)
    async def keep(request: Request, body: Kept) -> JSONResponse:
        session, device = _session(request), devices.check(body.token)
        if session is None or device is None:
            return _refused("not a paired device's token.")
        sessions.holds(session, device.id)
        return JSONResponse({"id": device.id, "name": device.name})

    @app.post("/_web/link", include_in_schema=False)
    async def link(request: Request) -> JSONResponse:
        if (session := _session(request)) is None:
            return _refused("make a link where you signed in with one.")
        return JSONResponse({"token": sessions.new(by=session)})


def _for_device(app: FastAPI, devices: Devices, unpaired: Callable[[bool], object]) -> None:
    """`DELETE` forgets this device."""

    @app.delete("/_web/device", include_in_schema=False)
    async def forget(request: Request) -> JSONResponse:
        # The device the request authenticated as, never one it names: a device forgets only itself.
        device = getattr(request.state, "device", None)
        gone = devices.revoke(device) if isinstance(device, str) and device != "all" else []
        # After the answer: the relay may be slow, and nothing is sent to an unpaired device meanwhile anyway.
        ends = BackgroundTask(lambda: unpaired(devices.nobody())) if gone else None
        return JSONResponse({"revoked": [d.id for d in gone]}, background=ends)
