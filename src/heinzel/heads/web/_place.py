"""How the two places come in: `POST /api/_web/place/mine` from a device, `POST /api/_web/place` from the Mac app.

A device says where it is for its person (ADR 0251). hz tells it by the credential it shows and its own random id, never
by the body alone. Where the workspace runs only the Heinzel app on that very Mac says: with a proof made from the
secret it gave `hz ui attach`, straight to a loopback address. A browser on that Mac and an SSH tunnel have no such
proof. Places stand in the body, never in an address a log could keep, and no route here gives one back.
"""

import hashlib
import hmac
import logging
import re
from collections.abc import Awaitable, Callable
from functools import partial
from http import HTTPStatus
from typing import TYPE_CHECKING, Final

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from heinzel.heads import _kit
from heinzel.kernel._logging import get_logger, log_event
from heinzel.services.core._error_kind import broke
from heinzel.services.core._writes_from import screen_of
from heinzel.spec._model import BaseModel
from heinzel.spec._named_places import NamedPlaces
from heinzel.spec._place import Asker, Fix, Places, Word, asking, device_key, zone_of

if TYPE_CHECKING:
    from heinzel.kernel._head_view import HeadKernel

MINE: Final = "/_web/place/mine"
WORKSPACE: Final = "/_web/place"
DEVICE: Final = "x-heinzel-device"
"""The random id a page or an app made for itself."""
CLOCK: Final = "x-heinzel-clock"
"""The time zone of the device."""
TOUCHED: Final = "x-heinzel-touched"
"""That the person is at the device: it was touched within the last minute."""
PROOF: Final = "x-heinzel-proof"
MAX_BODY: Final = 4 * 1024
_OWN_ID: Final = re.compile(r"[A-Za-z0-9_-]{16,64}")
_HIDDEN: Final = frozenset({"UTC", "Etc/UTC", "GMT", "Etc/GMT", "Etc/UCT", "UCT"})
"""What a browser says that hides its zone."""
_APPS: Final = frozenset({"iphone-app", "ipad-app", "mac-app"})
_NO_STORE: Final = {"Cache-Control": "no-store"}
_log = get_logger("web.place")


class Said(BaseModel):
    """What a device says of its place; a newer app may say more."""

    model_config = ConfigDict(extra="ignore")

    word: Word = Field(description="`given`, or why there is none.")
    place: Fix | None = Field(default=None, description="The place, with `given`.")
    guest: bool = Field(default=False, description="This workspace is not the person's own: for their questions alone.")
    pressed: bool = Field(default=False, description="The person has just pressed “Use where I am” for it.")


def proof_of(secret: str, body: bytes) -> str:
    """What the app shows with a body, made from the secret that neither side sends."""
    return hmac.new(secret.encode(), b"heinzel-place-v1\n" + body, hashlib.sha256).hexdigest()


def honest_zone(screen: str, zone: str) -> str:
    """The zone a device says, or nothing: some browsers say UTC to hide it."""
    hidden = zone in _HIDDEN and screen not in _APPS
    return zone if zone_of(zone) is not None and not hidden else ""


def _credential(request: Request) -> str:
    auth = getattr(request.state, "auth", None)
    if auth == "device":
        return f"device:{request.state.device}"
    return "session" if auth == "session" else ""


def asker_from(request: Request) -> Asker | None:
    """The device a request comes from, once its credential is known; None before, and for one that names none."""
    credential, own = _credential(request), request.headers.get(DEVICE, "")
    if not credential:
        return None
    screen = screen_of(request.headers)
    zone = honest_zone(screen, request.headers.get(CLOCK, "")[:60])
    return Asker(device_key(credential, own) if _OWN_ID.fullmatch(own) else "", screen=screen, zone=zone)


def is_this_macs_app(request: Request, body: bytes, secret: str | None) -> bool:
    """Whether the Heinzel app on this very Mac says it: with its proof, straight to a loopback address."""
    here = request.headers.get("host", "").rsplit(":", 1)[0] in _kit.LOOPBACK
    proxied = any(header in request.headers for header in _kit.PROXY_HEADERS)
    shown = request.headers.get(PROOF, "")
    known = secret is not None and hmac.compare_digest(shown.encode(), proof_of(secret, body).encode())
    return getattr(request.state, "auth", None) == "session" and here and not proxied and known


def _answer(status: int, **content: object) -> JSONResponse:
    return JSONResponse(content, status_code=status, headers=_NO_STORE)


async def _body(request: Request) -> bytes | None:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY:
            return None
        body.extend(chunk)
    return bytes(body)


def _said(body: bytes | None) -> Said | None:
    """What stands in the body; None when it is too long or says something else, which is never repeated."""
    try:
        said = Said.model_validate_json(body or b"")
    except ValidationError:
        return None
    return said if (said.word == "given") == (said.place is not None) else None


def _places(kernel: "HeadKernel") -> Places | None:
    return kernel.resolve(Places) if kernel.provides(Places) else None


def _add_who_asks(app: FastAPI, kernel: "HeadKernel") -> None:
    """Know with every request which device asks, and keep the clock of one that sent something."""

    @app.middleware("http")
    async def device(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        with asking(lambda: asker_from(request)):
            response = await call_next(request)
        sent = request.method == "POST" and HTTPStatus.OK <= response.status_code < HTTPStatus.MULTIPLE_CHOICES
        asker = asker_from(request) if sent else None
        if asker is None or not asker.device or request.url.path.rstrip("/").endswith((MINE, WORKSPACE)):
            return response
        try:
            if (service := _places(kernel)) is not None:
                touched = request.headers.get(TOUCHED) == "1"
                await run_in_threadpool(service.heard, asker, _credential(request), touched=touched)
        except Exception as exc:  # noqa: BLE001 - what was asked for is done; only the clock stays as it was
            log_event(_log, "web.place.unheard", level=logging.WARNING, error=broke(exc))
        return response


def add_place(app: FastAPI, kernel: "HeadKernel", secret: Callable[[], str | None] = lambda: None) -> None:
    """Add both routes behind the API's own checks, and know with every request which device asks.

    `secret`: what the Heinzel app on this Mac gave its last attach; None while there is none.
    """
    _add_who_asks(app, kernel)

    @app.post(MINE, include_in_schema=False)
    async def mine(request: Request) -> JSONResponse:
        if (service := _places(kernel)) is None:
            return _answer(404, error="Not found")
        asker, said = asker_from(request), _said(await _body(request))
        if said is None or asker is None or not asker.device:
            return _answer(422, error="This is no place.")
        tell = partial(service.tell, guest=said.guest, pressed=said.pressed)
        know = await run_in_threadpool(tell, asker, _credential(request), said.word, said.place)
        if request.headers.get(TOUCHED) == "1":  # who presses “Use where I am” uses this device
            await run_in_threadpool(partial(service.heard, asker, _credential(request), touched=True))
        return _answer(200, know=know)

    @app.post(WORKSPACE, include_in_schema=False)
    async def workspace(request: Request) -> JSONResponse:
        body = await _body(request)
        if body is None or not is_this_macs_app(request, body, secret()):
            return _answer(403, error="Refused: only the Heinzel app on this Mac says where the workspace is.")
        if (service := _places(kernel)) is None:
            return _answer(404, error="Not found")
        if (said := _said(body)) is None:
            return _answer(422, error="This is no place.")
        # `unknown` is how the app asks before it measures: one that isn't wanted any more doesn't, and keeps nothing.
        tells = said.word in {"given", "off", "denied"}
        tell = partial(service.tell_workspace, said.place) if tells else service.wants_workspace
        return _answer(200, know=await run_in_threadpool(tell))


def forget_unpaired(kernel: "HeadKernel", device: str) -> None:
    """Forget where a device was whose pairing has ended; a failure keeps the device out all the same."""
    try:
        if kernel.provides(NamedPlaces):
            kernel.resolve(NamedPlaces).unpaired(f"device:{device}")
        if (service := _places(kernel)) is not None:
            service.unpaired(f"device:{device}")
    except Exception as exc:  # noqa: BLE001 - as above
        log_event(_log, "web.place.unforgotten", level=logging.WARNING, error=broke(exc))
