"""A paired device's action key signs background actions (ADR 0181); this checks such a request, fail closed.

A device registered for pushes (ADR 0176) by a paired device (ADR 0046) may add an Ed25519 public key with scopes. The
app signs a request under `/api/_web/device-action/` with it; no bearer is involved. A request is accepted only when
every check holds: well-formed headers, a timestamp within `WINDOW` of now, the device's registered key verifies the
signature over `canonical`, the key was used or registered within `UNUSED_FOR`, its paired parent is still paired, the
nonce was never seen, and the action's scope is switched on. Anything else refuses; a check that cannot be made
refuses too.

Dark behind the feature `push_notices`, like the rest of push, except an action with a flag or switch of its own
(the meeting countdown, `attention_countdown`), which that one switches instead; every check above applies to it too.
"""

import contextlib
import fcntl
import hashlib
import json
import logging
import os
import re
import secrets
import threading
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

from pydantic import JsonValue, TypeAdapter

from heinzel import CurrentUser, HeinzelError, Kernel
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.system.notify._push import (
    DEVICE,
    NEEDS_FEATURE,
    ActionScope,
    PushDevice,
    Pusher,
    PushStatus,
    b64,
    status,
    unb64,
)
from heinzel.spec._named_places import NamedPlaces

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric import ed25519

    from heinzel.modules.system.notify._models import NotifySettings

type Signer = ed25519.Ed25519PrivateKey

PLACE: Final = "place"
"""The scope of named places (ADR 0264), and its one action. A device's record keeps it beside the other scopes
(`PushDevice.places`), because an hz from before it would drop a device with a scope that it doesn't know."""
type Scope = ActionScope | Literal["place"]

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
"""Nonces kept at once: when full, a request is refused, never a nonce forgotten."""
MAX_NONCES_PER_DEVICE = 100
"""Nonces one device may hold at once, so one device can't fill the store for the others."""
MAX_STORE_BYTES = 64 * 1024
LOG_EVERY = 60.0
"""Seconds between two warnings of the same refusal; the ones between are counted into the next."""
ACTION_NAME = re.compile(r"^[a-z][a-z-]{0,31}$")
NONCE = re.compile(r"^[A-Za-z0-9_-]{22,64}$")
SIGNATURE = re.compile(r"^[A-Za-z0-9_-]{86}$")
TIMESTAMP = re.compile(r"^[0-9]{1,12}$")
WEB_AUDIENCE = "hz-web"
"""The audience of a call the web head authenticated with a paired device's token."""
KEY_NEEDS_FEATURE = (
    "An action key needs an action that is switched on, such as the meeting countdown (hz.attention_countdown)"
)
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
    key: Signer, device: str, method: str, path: str, body: bytes, timestamp: int, nonce: str
) -> dict[str, str]:
    """The headers of one signed request, as the app sends them; for tests and fixtures."""
    signature = key.sign(canonical(device, method, path, timestamp, nonce, body))
    return {
        "Heinzel-Device": device,
        "Heinzel-Timestamp": str(timestamp),
        "Heinzel-Nonce": nonce,
        "Heinzel-Signature": b64(signature),
    }


_NONCES = TypeAdapter(dict[str, int])


class NonceStoreError(Exception):
    """The nonce store can't be read safely: nothing is accepted and nothing is written until it can."""


class NonceStore:
    """Each accepted nonce, per device, until its timestamp is outside the window: a signature is accepted once.

    Read strictly: a missing file is empty, anything else that can't be read or isn't what this wrote refuses, and a
    store that failed to read is never written, so a damaged store can't forget a nonce.
    """

    def __init__(self, directory: Path) -> None:
        """Keep the nonces in `directory`/action-nonces.json, beside the push devices (0700, the file 0600)."""
        self.directory = directory
        self.path = directory / "action-nonces.json"

    @contextlib.contextmanager
    def _locked(self) -> Generator[None]:
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(self.directory / "action-nonces.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def _read(self) -> dict[str, int]:
        try:
            descriptor = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return {}
        with os.fdopen(descriptor, "rb") as handle:
            data = handle.read(MAX_STORE_BYTES + 1)
        msg = "The device action nonce store is damaged"
        if len(data) > MAX_STORE_BYTES:
            raise NonceStoreError(msg)
        try:
            return _NONCES.validate_json(data, strict=True)
        except ValueError:
            raise NonceStoreError(msg) from None

    def _write(self, nonces: dict[str, int]) -> None:
        partial = self.directory / f".action-nonces.{os.getpid()}.{secrets.token_hex(6)}"
        descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(nonces, handle, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            partial.replace(self.path)
        finally:
            partial.unlink(missing_ok=True)

    def claim(self, device: str, nonce: str, timestamp: int, now: datetime) -> None:
        """Record the nonce, or refuse a seen one, or refuse when the store or the device's share of it is full.

        Raises:
            DeviceActionRefusedError: If the nonce was seen, or a cap is reached and no nonce under it has lapsed.
            NonceStoreError: If the store can't be read safely; then nothing is written.
            OSError: If the store can't be read or written.
        """
        current = int(now.timestamp())
        with self._locked():
            nonces = {k: until for k, until in self._read().items() if until >= current}
            key = f"{device}:{nonce}"
            if key in nonces:
                raise DeviceActionRefusedError(HTTPStatus.UNAUTHORIZED, "replay")
            mine = sum(k.startswith(f"{device}:") for k in nonces)
            if len(nonces) >= MAX_NONCES or mine >= MAX_NONCES_PER_DEVICE:
                raise DeviceActionRefusedError(
                    HTTPStatus.TOO_MANY_REQUESTS, "nonces full", "Too many device actions: try again in a few minutes"
                )
            nonces[key] = timestamp + int(WINDOW.total_seconds()) + 1
            self._write(nonces)


class _Warnings:
    """At most one warning per reason every `LOG_EVERY` seconds, with how many were held back since."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last: dict[str, float] = {}
        self._held: dict[str, int] = {}

    def warn(self, event: str, reason: str) -> None:
        now = time.monotonic()
        with self._lock:
            if now - self._last.get(reason, -LOG_EVERY) < LOG_EVERY:
                self._held[reason] = self._held.get(reason, 0) + 1
                return
            self._last[reason] = now
            held = self._held.pop(reason, 0)
        log_event(_EVENTS, event, level=logging.WARNING, problem=reason[:80], held_back=held)


_WARNINGS = _Warnings()


def _header(headers: Mapping[str, str], name: str, pattern: re.Pattern[str]) -> str:
    value = headers.get(name, "")
    if not pattern.fullmatch(value):
        raise DeviceActionRefusedError(HTTPStatus.UNAUTHORIZED, f"malformed {name}")
    return value


def _verify_signature(device: PushDevice, message: bytes, signature: str) -> None:
    from cryptography.exceptions import InvalidSignature  # noqa: PLC0415 - only for a signed request, 2 MB less else
    from cryptography.hazmat.primitives.asymmetric import ed25519  # noqa: PLC0415 - as above

    try:
        key = ed25519.Ed25519PublicKey.from_public_bytes(unb64(device.action_key or ""))
        key.verify(unb64(signature), message)
    except (InvalidSignature, ValueError):
        raise DeviceActionRefusedError(HTTPStatus.UNAUTHORIZED, "signature") from None


@dataclass(frozen=True, slots=True)
class DeviceActionCheck:
    """Everything one check reads: the push devices, whether a parent is still paired, the nonces and the clock.

    `paired(device, since)`: whether the paired device is paired, was paired by `since`, and is not expired.
    `countdown()`: whether the meeting countdown is on; while it is, its scope opens the places too for a key that was
    registered before places had a scope of their own.
    """

    pusher: Pusher
    paired: Callable[[str, datetime], bool]
    nonces: NonceStore
    clock: Callable[[], datetime]
    countdown: Callable[[], bool] = lambda: False

    def verify(
        self, *, method: str, path: str, headers: Mapping[str, str], body: bytes, scope: Scope | None
    ) -> PushDevice:
        """The device that signed this request for `scope`, or a refusal; never accepts on an error.

        `scope` None: what any key of a paired device may do.

        `headers` with lower-case names; `path` the exact request path, without a query.

        Raises:
            DeviceActionRefusedError: If any check fails.
        """
        try:
            return self._verify(method, path, headers, body, scope)
        except DeviceActionRefusedError as refused:
            _WARNINGS.warn("notify.device_action.refused", refused.reason)
            raise
        except Exception as exc:  # noqa: BLE001 - fail closed: a check that cannot be made refuses
            _WARNINGS.warn("notify.device_action.failed", type(exc).__name__)
            raise DeviceActionRefusedError(
                HTTPStatus.SERVICE_UNAVAILABLE, type(exc).__name__, "Device actions are unavailable right now"
            ) from None

    def _verify(
        self, method: str, path: str, headers: Mapping[str, str], body: bytes, scope: Scope | None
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
        self._check_scope(device, scope)
        if now - last > TOUCH_EVERY:
            self.pusher.update_action(device, now)
        return device

    def _check_scope(self, device: PushDevice, scope: Scope | None) -> None:
        if scope == PLACE:
            borrowed = device.places is None and "attention" in device.action_scopes and self.countdown()
            if not (device.places or borrowed):  # 404, as switched off: the app then watches nothing
                raise DeviceActionRefusedError(HTTPStatus.NOT_FOUND, "places", "Not found")
        elif scope is not None and scope not in device.action_scopes:
            raise DeviceActionRefusedError(
                HTTPStatus.FORBIDDEN, "scope", "This device's action key isn't allowed to do this"
            )


Answer = tuple[int, dict[str, JsonValue]]


@dataclass(frozen=True, slots=True)
class DeviceAction:
    """One background action: the one scope it needs and what it does for the verified device with the body."""

    scope: Scope | None
    """None: every key may ask it, since it only takes away what its own device has."""
    run: Callable[[PushDevice, bytes], Answer]
    enabled: Callable[[], bool] | None = None
    """The action's own flag or switch, which then switches it instead of `push_notices`; None: push's."""


PUSH_OFF = "push-off"
"""The action of a device whose app signed out: forget it here and at the relay (`signed_out`)."""


def signed_out(pusher: Pusher) -> DeviceAction:
    """Forget the device that asks, its push address and its key, also while push is off; its app made a new id."""

    def run(device: PushDevice, _: bytes) -> Answer:
        pusher.unregister(device.device, own=True)
        return HTTPStatus.OK, {"status": "off"}

    return DeviceAction(None, run, lambda: True)


ACTIONS: dict[str, DeviceAction] = {}
"""None by default: the notify service passes its `reply` and `decide`, which check their grants (`_notice_actions`)."""


def paired_device(kernel: Kernel) -> str | None:
    """The paired device this call authenticated as; None for a session token, the CLI, or no identity."""
    try:
        context = kernel.resolve(CurrentUser).context()
    except HeinzelError:
        return None
    if context.authentication != "web-device" or context.audience != WEB_AUDIENCE:
        return None
    return context.credential_id


class DeviceActions:
    """The registered actions and the check in front of them; dark while `feature()` is off (ADR 0181)."""

    def __init__(
        self,
        pusher: Pusher,
        feature: Callable[[], bool],
        clock: Callable[[], datetime],
        actions: Mapping[str, DeviceAction] = ACTIONS,
    ) -> None:
        """No caller and no paired devices until bound: no registration gets a key, no request is accepted."""
        self.pusher = pusher
        self.feature = feature
        self.clock = clock
        self.actions = actions
        self.added: dict[str, DeviceAction] = {}
        """Actions a head connected to this instance, beside the registered ones."""
        self.parent: Callable[[], str | None] = lambda: None
        """The paired device the current call came from, the parent of a key it registers."""
        self.paired: Callable[[str, datetime], bool] | None = None
        """Whether a paired device still stands, from the web head (`trust_paired`); None until it says."""
        self.named: Callable[[], bool] = lambda: False
        """Whether the person has named any place."""

    def bind(self, kernel: Kernel) -> None:
        """Know the caller and whether places are named through `kernel`."""
        self.parent = lambda: paired_device(kernel)
        self.named = lambda: kernel.provides(NamedPlaces) and bool(kernel.resolve(NamedPlaces).all())

    def replaceable(self, device: PushDevice) -> bool:
        """Whether a registration from another caller may replace `device`'s action key: its parent no longer stands.

        Raises:
            OSError: If the paired devices can't be read.
            HeinzelError: If they are damaged.
        """
        if device.action_key is None:
            return True
        if self.clock() - max(device.registered, device.action_used or device.registered) > UNUSED_FOR:
            return True
        return self.paired is not None and (device.parent is None or not self.paired(device.parent, device.registered))

    def _find(self, name: str) -> DeviceAction | None:
        action = self.added.get(name) or self.actions.get(name)
        if action is None:
            return None
        return action if (action.enabled or self.feature)() else None

    def status(self, push: bool, settings: "NotifySettings") -> PushStatus:
        """How pushes stand, saying whether Send to Heinzel is connected and on here."""
        stands = status(push, settings, self.pusher.devices(), self.pusher.removed())
        return stands.model_copy(update={"share": self.has("share")})

    def without_push(self, scopes: Sequence[str]) -> list[str]:
        """The asked scopes that work with `push_notices` off: each has an action that is on by itself."""
        own = {action.scope for action in self.added.values() if action.enabled is not None and action.enabled()}
        return [scope for scope in scopes if scope in own]

    def has(self, name: str) -> bool:
        """Whether `name` is an action and its features are on."""
        return self._find(name) is not None

    def add(self, name: str, scope: str, run: Callable[[str, bytes], Answer], enabled: Callable[[], bool]) -> None:
        """Connect the action `name` to this instance: `run` gets the verified device's id and the signed body."""
        checked: Scope = TypeAdapter(Scope).validate_python(scope)
        self.added[name] = DeviceAction(checked, lambda device, body: run(device.device, body), enabled)

    def _give_places(self, held: PushDevice | None) -> bool:
        """Whether a key that asks for it may tell of places: their switch is on and one is named.

        A device that could until now can once more after the last one is forgotten: so its app hears that (`run`).
        """
        if not self.has(PLACE):
            return False
        try:
            return self.named() or (held is not None and held.places is True)
        except (HeinzelError, OSError):
            return held is not None and held.places is True

    def _end_places(self, device: PushDevice) -> None:
        """`device`'s key tells of no places from now on; its other scopes stay."""
        with self.pusher.ledger.locked() as state:
            held = next((d for d in self.pusher.devices_in(state) if d.device == device.device), None)
            if held is not None and held.places and held.action_key == device.action_key:
                state["devices"][held.device] = held.model_copy(update={"places": False}).model_dump_json()

    def register(
        self,
        values: dict[str, str],
        action_key: str | None,
        action_scopes: Sequence[str],
        places: bool | None = None,
    ) -> None:
        """Register a device for pushes; with push off, only a key, with just the asked scopes that work without it.

        A registration without a token is key-only (ADR 0181): the same rule, push on or off, and nothing goes to the
        relay. Its scopes are only those whose own feature is on, never `notice.reply` or `notice.decide`.

        `places`: whether the key shall tell of named places; None when the app or its page doesn't know the question.

        Raises:
            HeinzelError: If the feature is off and no asked scope works without it, or the registration is
                malformed or refused.
        """
        push = self.feature()
        key_only = "token" not in values
        held = self.pusher.action_device(values["device"]) if places is not None else None
        places = self._give_places(held) if places else places
        if not push or key_only:
            action_scopes = self.without_push(action_scopes)
            if action_key is None or not (action_scopes or places):
                if held is not None and held.parent == self.parent():
                    self._end_places(held)
                raise HeinzelError(NEEDS_FEATURE if not key_only else KEY_NEEDS_FEATURE)
        self.pusher.register(
            values, self.clock(), action_key, action_scopes, self.parent(), self.replaceable, relay=push, places=places
        )

    def run(self, name: str, headers: Mapping[str, str], body: bytes) -> Answer:
        """The action `name` for a request every check accepts, or the refusal."""
        action = self._find(name)
        if action is None:
            return HTTPStatus.NOT_FOUND, {"error": "Not found"}
        if self.paired is None:
            return HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Device actions are unavailable right now"}
        nonces = NonceStore(self.pusher.directory)
        check = DeviceActionCheck(self.pusher, self.paired, nonces, self.clock, lambda: self.has("attention"))
        try:
            device = check.verify(method="POST", path=PREFIX + name, headers=headers, body=body, scope=action.scope)
        except DeviceActionRefusedError as refused:
            return refused.status, {"error": refused.message}
        answer = action.run(device, body)
        if action.scope == PLACE and device.places and answer[0] == HTTPStatus.OK and not answer[1].get("places"):
            with contextlib.suppress(HeinzelError, OSError):
                if not self.named():  # the last one was forgotten, and now the app has heard that
                    self._end_places(device)
        return answer
