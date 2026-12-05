"""A paired device's action key signs background actions (ADR 0181); this checks such a request, fail closed.

A device registered for pushes (ADR 0176) by a paired device (ADR 0046) may add an Ed25519 public key with scopes. The
app signs a request under `/api/_web/device-action/` with it; no bearer is involved. A request is accepted only when
every check holds: well-formed headers, a timestamp within `WINDOW` of now, the device's registered key verifies the
signature over `canonical`, the key was used or registered within `UNUSED_FOR`, its paired parent is still paired, the
nonce was never seen, and the action's scope is switched on. Anything else refuses; a check that cannot be made
refuses too.

Dark behind the feature `push_notices`, like the rest of push.
"""

import hashlib
import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from http import HTTPStatus
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import ed25519
from pydantic import JsonValue

from heinzel import CurrentUser, HeinzelError, Kernel
from heinzel.kernel._logging import get_logger, log_event
from heinzel.kernel.session._self_chat import SelfChatLedger
from heinzel.modules.system.notify._push import DEVICE, ActionScope, PushDevice, Pusher, b64, unb64

_EVENTS = get_logger("system.notify")

CONTEXT = "heinzel-device-action-v1"
"""The first line of what is signed: a signature for anything else (the relay's `heinzel-push-v1`) never fits here."""
PREFIX = "/api/_web/device-action/"
WINDOW = timedelta(minutes=5)
"""How far a request's timestamp may be from this machine's clock, either way."""
UNUSED_FOR = timedelta(days=30)
"""An action key neither registered nor used this long is dropped."""
TOUCH_EVERY = timedelta(hours=1)
MAX_BODY = 16 * 1024
MAX_NONCES = 400
"""Nonces kept at once, under the ledger's bound of 500: when full, a request is refused, never a nonce forgotten."""
ACTION_NAME = re.compile(r"^[a-z][a-z-]{0,31}$")
NONCE = re.compile(r"^[A-Za-z0-9_-]{22,64}$")
SIGNATURE = re.compile(r"^[A-Za-z0-9_-]{86}$")
TIMESTAMP = re.compile(r"^[0-9]{1,12}$")
REFUSED = "Refused: this device action isn't signed by a current key of a paired device"

HEADER_DEVICE = "heinzel-device"
HEADER_TIMESTAMP = "heinzel-timestamp"
HEADER_NONCE = "heinzel-nonce"
HEADER_SIGNATURE = "heinzel-signature"
SIGNED_HEADERS = (HEADER_DEVICE, HEADER_TIMESTAMP, HEADER_NONCE, HEADER_SIGNATURE)
"""The request headers the check reads, each at most once."""


class DeviceActionRefusedError(Exception):
    """A request that is not accepted, with the status to answer; `reason` is logged, never answered."""

    def __init__(self, status: HTTPStatus, reason: str, message: str = REFUSED) -> None:
        """Keep the answer's status and message apart from the logged reason."""
        super().__init__(reason)
        self.status = status
        self.reason = reason
        self.message = message


def canonical(  # noqa: PLR0913, PLR0917 - every part of what is signed
    device: str, method: str, path: str, timestamp: int, nonce: str, body: bytes
) -> bytes:
    r"""What the device signs: the context, its id, method, exact path, Unix seconds, nonce, hex SHA-256 of the body.

    Lines joined by a single `\\n`, no trailing newline, UTF-8; the method upper case; the path without a query.
    """
    digest = hashlib.sha256(body).hexdigest()
    return f"{CONTEXT}\n{device}\n{method.upper()}\n{path}\n{timestamp}\n{nonce}\n{digest}".encode()


def signed_headers(  # noqa: PLR0913, PLR0917 - every part of what is signed
    key: ed25519.Ed25519PrivateKey, device: str, method: str, path: str, body: bytes, timestamp: int, nonce: str
) -> dict[str, str]:
    """The headers of one signed request, as the app sends them; for tests and fixtures."""
    signature = key.sign(canonical(device, method, path, timestamp, nonce, body))
    return {
        "Heinzel-Device": device,
        "Heinzel-Timestamp": str(timestamp),
        "Heinzel-Nonce": nonce,
        "Heinzel-Signature": b64(signature),
    }


class NonceStore:
    """Each accepted nonce, per device, until its timestamp is outside the window: a signature is accepted once."""

    def __init__(self, directory: Path) -> None:
        """Keep the nonces in `directory`/action.json, beside the push devices (0700, the file 0600)."""
        self.ledger = SelfChatLedger(directory, "action", ("nonces",))

    def claim(self, device: str, nonce: str, timestamp: int, now: datetime) -> None:
        """Record the nonce, or refuse a seen one, or refuse when the store is full.

        Raises:
            DeviceActionRefusedError: If the nonce was seen, or `MAX_NONCES` are kept and none has lapsed.
        """
        current = int(now.timestamp())
        with self.ledger.locked() as state:
            nonces = state["nonces"]
            for key in [k for k, until in nonces.items() if not until.isdigit() or int(until) < current]:
                del nonces[key]
            key = f"{device}:{nonce}"
            if key in nonces:
                raise DeviceActionRefusedError(HTTPStatus.UNAUTHORIZED, "replay")
            if len(nonces) >= MAX_NONCES:
                raise DeviceActionRefusedError(
                    HTTPStatus.TOO_MANY_REQUESTS, "nonces full", "Too many device actions: try again in a few minutes"
                )
            nonces[key] = str(timestamp + int(WINDOW.total_seconds()) + 1)


def _header(headers: Mapping[str, str], name: str, pattern: re.Pattern[str]) -> str:
    value = headers.get(name, "")
    if not pattern.fullmatch(value):
        raise DeviceActionRefusedError(HTTPStatus.UNAUTHORIZED, f"malformed {name}")
    return value


def _verify_signature(device: PushDevice, message: bytes, signature: str) -> None:
    try:
        key = ed25519.Ed25519PublicKey.from_public_bytes(unb64(device.action_key or ""))
        key.verify(unb64(signature), message)
    except (InvalidSignature, ValueError):
        raise DeviceActionRefusedError(HTTPStatus.UNAUTHORIZED, "signature") from None


@dataclass(frozen=True, slots=True)
class DeviceActionCheck:
    """Everything one check reads: the push devices, whether a parent is still paired, the nonces and the clock.

    `paired(device, since)`: whether the paired device is paired, was paired by `since`, and is not expired.
    """

    pusher: Pusher
    paired: Callable[[str, datetime], bool]
    nonces: NonceStore
    clock: Callable[[], datetime]

    def verify(
        self, *, method: str, path: str, headers: Mapping[str, str], body: bytes, scope: ActionScope
    ) -> PushDevice:
        """The device that signed this request for `scope`, or a refusal; never accepts on an error.

        `headers` with lower-case names; `path` the exact request path, without a query.

        Raises:
            DeviceActionRefusedError: If any check fails.
        """
        try:
            return self._verify(method, path, headers, body, scope)
        except DeviceActionRefusedError as refused:
            log_event(_EVENTS, "notify.device_action.refused", level=logging.WARNING, problem=refused.reason)
            raise
        except Exception as exc:  # noqa: BLE001 - fail closed: a check that cannot be made refuses
            log_event(_EVENTS, "notify.device_action.failed", level=logging.WARNING, problem=type(exc).__name__)
            raise DeviceActionRefusedError(
                HTTPStatus.SERVICE_UNAVAILABLE, type(exc).__name__, "Device actions are unavailable right now"
            ) from None

    def _verify(
        self, method: str, path: str, headers: Mapping[str, str], body: bytes, scope: ActionScope
    ) -> PushDevice:
        if not path.startswith(PREFIX) or not ACTION_NAME.fullmatch(path.removeprefix(PREFIX)):
            raise DeviceActionRefusedError(HTTPStatus.NOT_FOUND, "path", "Not found")
        if len(body) > MAX_BODY:
            raise DeviceActionRefusedError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "body", "The request is too large")
        name = _header(headers, HEADER_DEVICE, DEVICE)
        stamp = int(_header(headers, HEADER_TIMESTAMP, TIMESTAMP))
        nonce = _header(headers, HEADER_NONCE, NONCE)
        signature = _header(headers, HEADER_SIGNATURE, SIGNATURE)
        now = self.clock()
        if abs(now.timestamp() - stamp) > WINDOW.total_seconds():
            raise DeviceActionRefusedError(HTTPStatus.UNAUTHORIZED, "timestamp")
        device = self.pusher.action_device(name)
        if device is None:
            raise DeviceActionRefusedError(HTTPStatus.UNAUTHORIZED, "unknown device")
        _verify_signature(device, canonical(name, method, path, stamp, nonce, body), signature)
        last = max(device.registered, device.action_used or device.registered)
        if now - last > UNUSED_FOR:
            self.pusher.update_action(device, None)
            raise DeviceActionRefusedError(HTTPStatus.UNAUTHORIZED, "expired")
        if device.parent is None or not self.paired(device.parent, device.registered):
            self.pusher.update_action(device, None)
            raise DeviceActionRefusedError(HTTPStatus.UNAUTHORIZED, "unpaired")
        self.nonces.claim(name, nonce, stamp, now)
        if scope not in device.action_scopes:
            raise DeviceActionRefusedError(
                HTTPStatus.FORBIDDEN, "scope", "This device's action key isn't allowed to do this"
            )
        if now - last > TOUCH_EVERY:
            self.pusher.update_action(device, now)
        return device


Answer = tuple[int, dict[str, JsonValue]]


@dataclass(frozen=True, slots=True)
class DeviceAction:
    """One background action: the one scope it needs and what it does for the verified device with the body."""

    scope: ActionScope
    run: Callable[[PushDevice, bytes], Answer]


ACTIONS: dict[str, DeviceAction] = {}
"""None yet: the reply and decide actions come with their grants (ADR 0181)."""


def paired_device(kernel: Kernel) -> str | None:
    """The paired device this call authenticated as; None for a session token, the CLI, or no identity."""
    try:
        context = kernel.resolve(CurrentUser).context()
    except HeinzelError:
        return None
    return context.credential_id if context.authentication == "web-device" else None


class DeviceActions:
    """The registered actions and the check in front of them; dark while `feature()` is off (ADR 0181)."""

    def __init__(
        self,
        pusher: Pusher,
        feature: Callable[[], bool],
        clock: Callable[[], datetime],
        actions: Mapping[str, DeviceAction] = ACTIONS,
    ) -> None:
        """No caller until `bind`: no registration gets an action key."""
        self.pusher = pusher
        self.feature = feature
        self.clock = clock
        self.actions = actions
        self.parent: Callable[[], str | None] = lambda: None
        """The paired device the current call came from, the parent of a key it registers."""

    def bind(self, kernel: Kernel) -> None:
        """Know the caller through `kernel`."""
        self.parent = lambda: paired_device(kernel)

    def run(
        self, name: str, headers: Mapping[str, str], body: bytes, paired: Callable[[str, datetime], bool]
    ) -> Answer:
        """The action `name` for a request every check accepts, or the refusal."""
        action = self.actions.get(name)
        if action is None or not self.feature():
            return HTTPStatus.NOT_FOUND, {"error": "Not found"}
        check = DeviceActionCheck(self.pusher, paired, NonceStore(self.pusher.directory), self.clock)
        try:
            device = check.verify(method="POST", path=PREFIX + name, headers=headers, body=body, scope=action.scope)
        except DeviceActionRefusedError as refused:
            return refused.status, {"error": refused.message}
        return action.run(device, body)
