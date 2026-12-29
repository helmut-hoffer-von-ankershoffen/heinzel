"""The Heinzel push relay as hz calls it: signed requests over HTTPS, and what it can answer (ADR 0176)."""

__lazy_modules__ = [
    "heinzel.modules.system.notify._push_seal",
]

import hashlib
import json
import logging
import secrets
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from enum import StrEnum
from http import HTTPStatus
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.system.notify._push_seal import b64

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric import ed25519

type Signer = ed25519.Ed25519PrivateKey

_EVENTS = get_logger("system.notify")
TIMEOUT = 10.0


class RelayAnswer(StrEnum):
    """What the relay said to a request."""

    SENT = "sent"
    GONE = "gone"
    """The device's token is no longer valid: drop the device."""
    LIMITED = "limited"
    FAILED = "failed"


class Relay(Protocol):
    """The Heinzel push relay, as hz uses it."""

    def put_route(self, route: str, token: str, environment: str, topic: str) -> RelayAnswer:
        """Register or rotate a device's token under `route`."""
        ...

    def delete_route(self, route: str) -> RelayAnswer:
        """Unregister `route`."""
        ...

    def push(
        self, route: str, ciphertext: str, collapse: str | None, kind: str, hint: str | None = None
    ) -> RelayAnswer:
        """Send one sealed payload: `alert` (shown by the extension) or `background` (the app handles it).

        `hint` is the device key's opaque hint, so a device with a key per workspace knows which one opens it.
        """
        ...


@runtime_checkable
class WidgetRelay(Relay, Protocol):
    """A relay that can also ask a device's widgets to look again."""

    def look_again(self, route: str) -> RelayAnswer:
        """Send the one fixed push to a route of the widgets' topic."""
        ...


def signed_headers(key: Signer, method: str, path: str, body: bytes, timestamp: int) -> dict[str, str]:
    """The headers that sign one relay request: the install, the time and Ed25519 over what the relay checks."""
    public = key.public_key().public_bytes_raw()
    text = f"heinzel-push-v1\n{method}\n{path}\n{timestamp}\n{hashlib.sha256(body).hexdigest()}".encode()
    return {
        "Heinzel-Install": b64(hashlib.sha256(public).digest()[:16]),
        "Heinzel-Timestamp": str(timestamp),
        "Heinzel-Signature": b64(key.sign(text)),
    }


class HttpRelay:
    """The relay over HTTPS; enrols this install's key once, before its first other request."""

    def __init__(
        self,
        base: str,
        key: Signer,
        enrolled: Callable[[], bool],
        enrol: Callable[[], None],
        forget: Callable[[], None] = lambda: None,
    ) -> None:
        """`enrolled()` says whether this install enrolled at `base`; `enrol()` records that it did, `forget()` not."""
        self.base = base.rstrip("/")
        self.key = key
        self._enrolled = enrolled
        self._enrol = enrol
        self._forget = forget

    def _send(self, method: str, path: str, value: dict[str, object] | None) -> tuple[int, str]:
        # A fresh nonce in every body: the relay accepts each signed request once (ADR 0176), so two identical intents
        # (a second unregister, a repeated rotation) must be two distinct requests.
        body = json.dumps({**(value or {}), "nonce": secrets.token_urlsafe(16)}, separators=(",", ":")).encode()
        headers = signed_headers(self.key, method, path, body, int(time.time()))
        headers["Content-Type"] = "application/json"
        request = urllib.request.Request(  # noqa: S310 - the relay's fixed https base
            self.base + path, data=body, method=method, headers=headers
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310 - the relay's fixed https base
                return response.status, ""
        except urllib.error.HTTPError as error:
            error.close()  # its body is never read: free it now
            return error.code, str(error.reason or "")
        except (urllib.error.URLError, OSError, TimeoutError) as error:
            return 0, type(error).__name__

    def _call(self, method: str, path: str, value: dict[str, object] | None = None) -> RelayAnswer:
        if not self._enrolled():
            public = self.key.public_key().public_bytes_raw()
            status, _ = self._send("POST", "/v1/installs", {"public_key": b64(public)})
            if status != HTTPStatus.OK:
                return RelayAnswer.FAILED
            self._enrol()
        status, reason = self._send(method, path, value)
        if status == HTTPStatus.OK:
            return RelayAnswer.SENT
        if status == HTTPStatus.GONE:  # the device's token is no longer valid
            return RelayAnswer.GONE
        if status == HTTPStatus.TOO_MANY_REQUESTS:
            return RelayAnswer.LIMITED
        if status == HTTPStatus.UNAUTHORIZED:
            self._forget()  # the relay forgot this install (its key expired): enrol again next time
        log_event(_EVENTS, "notify.push.relay", level=logging.WARNING, status=status, problem=reason[:80])
        return RelayAnswer.FAILED

    def put_route(self, route: str, token: str, environment: str, topic: str) -> RelayAnswer:
        """Register or rotate a device's token."""
        return self._call("PUT", f"/v1/routes/{route}", {"token": token, "environment": environment, "topic": topic})

    def delete_route(self, route: str) -> RelayAnswer:
        """Unregister a device's route."""
        return self._call("DELETE", f"/v1/routes/{route}")

    def push(
        self, route: str, ciphertext: str, collapse: str | None, kind: str, hint: str | None = None
    ) -> RelayAnswer:
        """Send one sealed payload."""
        value: dict[str, object] = {"route": route, "ciphertext": ciphertext, "kind": kind}
        if collapse is not None:
            value["collapse"] = collapse
        if hint is not None:
            value["hint"] = hint
        return self._call("POST", "/v1/push", value)

    def look_again(self, route: str) -> RelayAnswer:
        """Ask a device's widgets to look again; the relay takes nothing more than the route."""
        return self._call("POST", "/v1/widget-pushes", {"route": route})
