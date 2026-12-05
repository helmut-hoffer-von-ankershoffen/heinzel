"""Notices also as pushes to your iPhone, iPad and Mac, end-to-end encrypted, through the Heinzel relay (ADR 0176).

Dark behind the feature `push_notices`, and the relay is contacted only while the person also has `[system.notify]
push` on (off by default). A device registers over the paired connection with its APNs token and an X25519 public key;
hz keeps it here, in `state_dir/notify/push/` (0700, files 0600), with a random route id. While the relay is on, hz
registers that route there (`sync` catches up on devices that registered while it was off); switched off, `sync`
removes the routes it registered and nothing else is sent. Each due notice is sealed with HPKE (RFC 9180:
DHKEM(X25519, HKDF-SHA256), HKDF-SHA256, ChaCha20-Poly1305) for each device alone and sent to the relay, which sees
the route, the ciphertext and an opaque collapse id, never a title, body, kind or notice id. A notice shown in the web
app is cleared on every device it went to. Every relay request is signed with this install's Ed25519 key.

Each notice is pushed at most once: claimed in the ledger before the relay is called. A failure is logged, not
retried; a device the relay says is gone is dropped.

A device registered by a paired device may add an Ed25519 action key with its scopes (ADR 0181): it signs the few
background actions under `/api/_web/device-action/`, checked in `_device_action`. The key lives on the device's
record, so forgetting the device forgets the key.
"""

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol

from cryptography.hazmat.primitives import hpke
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
from pydantic import BaseModel, Field, ValidationError

from heinzel import Config, HeinzelError, Notice, NoticeKind, Settings
from heinzel.kernel import KERNEL_SECTION, feature_enabled
from heinzel.kernel._logging import get_logger, log_event
from heinzel.kernel.session._self_chat import SelfChatLedger

if TYPE_CHECKING:
    from heinzel.modules.system.notify._models import NotifySettings

_EVENTS = get_logger("system.notify")

FEATURE = "push_notices"
RELAY_URL = "https://push.heinzel.team"
INFO = b"heinzel-push-v1"
MAX_PAYLOAD = 2600
"""Bytes of a payload before sealing: sealed and in base64url it stays under the relay's 3,600 and APNs' 4 KB."""
WINDOW = timedelta(hours=1)
"""Only notices that became due this recently are pushed, so switching push on doesn't replay a backlog."""
CHAT_ROUTE = "/heinzel?chat="
TIMEOUT = 10.0
SUITE = hpke.Suite(hpke.KEM.X25519, hpke.KDF.HKDF_SHA256, hpke.AEAD.CHACHA20_POLY1305)
NEEDS_FEATURE = (
    f"Push notifications need the preview feature {FEATURE}: add it to `features` under [hz] in your user "
    f"configuration or set HZ_FEATURES={FEATURE}"
)

DEVICE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
TOKEN = re.compile(r"^[0-9a-f]{64,200}$")
TOPIC = re.compile(r"^[A-Za-z0-9.-]{3,155}$")
Platform = Literal["ios", "macos"]
Environment = Literal["production", "sandbox"]
ActionScope = Literal["notice.reply", "notice.decide", "share.send", "attention"]
"""What a device's action key may do, each a separate switch in its registration (ADR 0181)."""
ACTION_KEY = r"^[A-Za-z0-9_-]{43}$"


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


def b64(data: bytes) -> str:
    """base64url without padding."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    """Bytes of base64url without padding.

    Raises:
        ValueError: If `text` isn't base64url.
    """
    if not re.fullmatch(r"[A-Za-z0-9_-]*", text):
        msg = "not base64url"
        raise ValueError(msg)
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _info(device: str) -> bytes:
    return INFO + b"\x00" + device.encode()


def seal(public_key: str, device: str, plaintext: bytes) -> str:
    """`plaintext` sealed for one device: HPKE's encapsulated key, then the ciphertext, base64url."""
    key = x25519.X25519PublicKey.from_public_bytes(unb64(public_key))
    return b64(SUITE.encrypt(plaintext, key, info=_info(device)))


def open_sealed(private_key: x25519.X25519PrivateKey, device: str, sealed: str) -> bytes:
    """What `seal` sealed for this device; for tests and fixtures, the apps open it with CryptoKit."""
    return SUITE.decrypt(unb64(sealed), private_key, info=_info(device))


def signed_headers(
    key: ed25519.Ed25519PrivateKey, method: str, path: str, body: bytes, timestamp: int
) -> dict[str, str]:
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
        key: ed25519.Ed25519PrivateKey,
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


class PushDevice(BaseModel):
    """A device registered for pushes, as kept on this machine: its token and key never leave it but to the relay."""

    device: str = Field(pattern=DEVICE.pattern)
    name: str = Field(max_length=100)
    platform: Platform
    environment: Environment
    topic: str = Field(pattern=TOPIC.pattern)
    token: str = Field(pattern=TOKEN.pattern)
    public_key: str = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")
    route: str = Field(pattern=r"^[A-Za-z0-9_-]{16,64}$")
    registered: datetime
    action_key: str | None = Field(default=None, pattern=ACTION_KEY)
    """The device's Ed25519 public key for signed background actions (ADR 0181); None: it has none."""
    action_scopes: list[ActionScope] = Field(default_factory=list[ActionScope], max_length=4)
    parent: str | None = Field(default=None, max_length=64)
    """The paired device (ADR 0046) that registered the action key: unpaired, the key stops working."""
    action_used: datetime | None = None
    """When the action key last signed an accepted request, to the hour."""


class PushDeviceView(BaseModel):
    """A registered device as listed: no token, no key."""

    device: str = Field(description="The device's own id, random, made by the app.")
    name: str = Field(description="What the app calls the device, such as `iPhone`.")
    platform: Platform = Field(description="`ios` (iPhone and iPad) or `macos`.")
    registered: datetime = Field(description="When it last registered.")
    actions: list[ActionScope] = Field(
        default_factory=list[ActionScope],
        description="What it may do from a notification with its action key; empty: nothing.",
    )


class RemovedDevice(BaseModel):
    """A device removed from the list: its registrations are refused until it is allowed again."""

    device: str = Field(description="The device's own id.")
    name: str = Field(description="What the app called it.")
    platform: Platform = Field(description="`ios` (iPhone and iPad) or `macos`.")


REMOVED = "This device was removed from the push list: choose Allow again in Settings > Notifications first"


class PushStatus(BaseModel):
    """Whether notices also reach your devices as pushes, which kinds, and which devices."""

    feature: bool = Field(description="Whether the preview feature `push_notices` is on; off, nothing is pushed.")
    on: bool = Field(description="Whether `[system.notify] push` is on.")
    kinds: dict[str, bool] = Field(description="Each kind of notice and whether it is pushed.")
    devices: list[PushDeviceView] = Field(description="The devices registered for pushes.")
    removed: list[RemovedDevice] = Field(
        default_factory=list[RemovedDevice], description="Devices removed from the list, refused until allowed again."
    )
    detail: str = Field(description="How it stands, in words.")


def actions(notice: Notice) -> list[str]:
    """What a notification offers: `reply` in a Heinzel chat, `decide` for a draft to approve; nothing else."""
    if notice.route.startswith(CHAT_ROUTE):
        return ["reply"]
    if notice.kind is NoticeKind.DRAFT:
        return ["decide"]
    return []


@dataclass(frozen=True, slots=True)
class GrantOffer:
    """What one device's copy of a notice adds so it can act from the background (ADR 0176, amended by 0181).

    `fields` go into the sealed payload (`grant`, and for a decision `digest`, `direct` and `terms`); `keep` records
    the grant once the payload is final, with whether it stayed `direct` (its terms fit).
    """

    fields: dict[str, object]
    keep: Callable[[bool], None]


def _no_offer(_notice: Notice, _device: "PushDevice") -> GrantOffer | None:
    return None


def payload(notice: Notice, route: str, now: datetime, extra: Mapping[str, object] | None = None) -> bytes:
    """A notice as the device reads it, at most `MAX_PAYLOAD` bytes: the body is cut to fit.

    `at` (Unix seconds) lets the device drop a stale or replayed notice: older than APNs' 12-hour expiry.
    """
    return fitted(notice, route, now, extra)[0]


def fitted(notice: Notice, route: str, now: datetime, extra: Mapping[str, object] | None = None) -> tuple[bytes, bool]:
    """The payload with `extra`, and whether its `terms` stayed: cut the body first, then drop the terms.

    Terms are never cut: they go whole or not at all, and without them the notice isn't `direct`.

    Raises:
        ValueError: If the payload doesn't fit even with an empty body and no terms.
    """
    value: dict[str, object] = {
        "v": 1,
        "type": "notice",
        "at": int(now.timestamp()),
        "id": notice.id,
        "kind": notice.kind.value,
        "title": notice.title[:200],
        "body": notice.body,
        "route": route[:1000],
        "heinzel": notice.helper.name if notice.helper is not None else None,
        "actions": actions(notice),
        **(extra or {}),
    }
    body = notice.body
    while True:
        data = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
        over = len(data) - MAX_PAYLOAD
        if over <= 0:
            return data, "terms" in value
        if not body and "terms" in value:
            del value["terms"]
            value["direct"] = False
            continue
        if not body:
            msg = "A push payload doesn't fit even without its body"
            raise ValueError(msg)
        body = body[: max(0, len(body) - max(over // 2, 1) - 1)]
        value["body"] = body + "…"


def clear_payload(ids: Sequence[str], now: datetime) -> bytes:
    """A request to remove these notices from Notification Center."""
    value = {"v": 1, "type": "clear", "at": int(now.timestamp()), "ids": list(ids)}
    return json.dumps(value, separators=(",", ":")).encode()


def key_hint(public_key: str) -> str:
    """An opaque digest of a device's public key: which of its keys (one per workspace) opens a push."""
    return b64(hashlib.sha256(unb64(public_key)).digest()[:12])


def _check_action(action_key: str | None, scopes: Sequence[str], parent: str | None) -> None:
    """Refuse an action key that isn't an Ed25519 key, comes without scopes, or not from a paired device.

    Raises:
        HeinzelError: If the action key or its scopes are malformed, or no paired device registers it.
    """
    if action_key is None:
        if scopes:
            msg = "Action scopes need an action key"
            raise HeinzelError(msg)
        return
    try:
        ed25519.Ed25519PublicKey.from_public_bytes(unb64(action_key))
    except ValueError:
        msg = "The device's action key isn't an Ed25519 key"
        raise HeinzelError(msg) from None
    if not scopes:
        msg = "An action key needs at least one scope"
        raise HeinzelError(msg)
    if parent is None:
        msg = "Only a paired device can register an action key: pair this app with the workspace first"
        raise HeinzelError(msg)


def _check(values: dict[str, str]) -> None:
    """Refuse a registration that isn't what an app sends.

    Raises:
        HeinzelError: If a value is malformed.
    """
    try:
        key = unb64(values["public_key"])
        x25519.X25519PublicKey.from_public_bytes(key)
    except ValueError:
        msg = "The device's public key isn't an X25519 key"
        raise HeinzelError(msg) from None
    if not DEVICE.match(values["device"]):
        msg = "The device id isn't a UUID"
        raise HeinzelError(msg)
    if not TOKEN.match(values["token"]):
        msg = "The APNs token isn't hexadecimal"
        raise HeinzelError(msg)
    if values.get("environment") == "sandbox":
        msg = (
            "This build uses the APNs sandbox, and the Heinzel push key is production-only: only TestFlight and App "
            "Store builds can receive pushes"
        )
        raise HeinzelError(msg)


class Pusher:
    """The devices, this install's relay key, and which notices went to which devices; all in one private directory."""

    def __init__(self, directory: Path, relay_url: str = RELAY_URL) -> None:
        """Keep the push state under `directory`; nothing is written until something registers."""
        self.directory = directory
        self.ledger = SelfChatLedger(directory, "push", ("devices", "sent", "cleared", "install", "routes", "removed"))
        self.relay_url = relay_url
        self.on: Callable[[], bool] = lambda: False
        """Whether the person switched the relay on; the service sets it. Closed until then."""
        self.relay: Callable[[], Relay] = lambda: HttpRelay(
            self.relay_url, self.install_key(), self._enrolled, self._enrol, self._forget
        )

    def _enrolled(self) -> bool:
        with self.ledger.locked() as state:
            return state["install"].get("enrolled") == self.relay_url

    def _enrol(self) -> None:
        with self.ledger.locked() as state:
            state["install"]["enrolled"] = self.relay_url

    def _forget(self) -> None:
        with self.ledger.locked() as state:
            state["install"].pop("enrolled", None)
            state["install"]["tracked"] = "1"
            state["routes"].clear()  # the relay doesn't know this install: it holds no route of it

    def _track(self) -> None:
        """Once: hz before the relay switch kept no list of its routes, so an enrolled install had one per device."""
        with self.ledger.locked() as state:
            if "tracked" in state["install"]:
                return
            state["install"]["tracked"] = "1"
            if state["install"].get("enrolled") == self.relay_url:
                for device in self.devices_in(state):
                    state["routes"][device.route] = ""

    def install_key(self) -> ed25519.Ed25519PrivateKey:
        """This install's Ed25519 key for the relay, made once, kept 0600."""
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = self.directory / "install.key"
        try:
            return ed25519.Ed25519PrivateKey.from_private_bytes(path.read_bytes())
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            # Damaged: replace it, and enrol the new key, since the relay knows only the old one.
            path.unlink(missing_ok=True)
            self._forget()
        key = ed25519.Ed25519PrivateKey.generate()
        partial = path.with_name(f".install.key.{os.getpid()}")
        descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(key.private_bytes_raw())
        try:
            os.link(partial, path)  # the first writer wins; a concurrent one reads its key
        except FileExistsError:
            partial.unlink()
            return ed25519.Ed25519PrivateKey.from_private_bytes(path.read_bytes())
        partial.unlink()
        return key

    def _collapse(self, notice_id: str) -> str:
        with self.ledger.locked() as state:
            secret = state["install"].get("collapse")
            if secret is None:
                secret = state["install"]["collapse"] = secrets.token_hex(32)
        return b64(hmac.new(bytes.fromhex(secret), notice_id.encode(), hashlib.sha256).digest()[:24])

    def devices(self) -> list[PushDevice]:
        """The registered devices; a damaged entry is skipped."""
        if not self.ledger.path.exists():
            return []
        with self.ledger.locked() as state:
            return self.devices_in(state)

    @staticmethod
    def devices_in(state: dict[str, dict[str, str]]) -> list[PushDevice]:
        """The devices in a locked ledger; a damaged entry is skipped."""
        found: list[PushDevice] = []
        for text in state["devices"].values():
            try:
                found.append(PushDevice.model_validate_json(text))
            except ValidationError:
                continue
        return found

    def register(  # noqa: PLR0913, PLR0917 - a registration and who sends it
        self,
        values: dict[str, str],
        now: datetime,
        action_key: str | None = None,
        action_scopes: Sequence[str] = (),
        parent: str | None = None,
        replaceable: Callable[[PushDevice], bool] = lambda _: False,
        *,
        relay: bool = True,
    ) -> PushDevice:
        """Register a device, or rotate its token: the same device keeps its route.

        With the relay off, or `relay` False, the device and its action key are only kept here: nothing is sent to the
        relay, and `sync` registers the route later, once it is on.

        Each registration replaces the action key: one without it leaves the device without one. `parent` is the
        paired device that sends the registration, None for any other caller (ADR 0181). A key another caller
        registered is replaced only when `replaceable` says its parent no longer stands.

        Raises:
            HeinzelError: If the registration is malformed, would take another paired device's key, or the relay
                refused it.
        """
        _check(values)
        _check_action(action_key, action_scopes, parent)
        if any(d.device == values["device"] for d in self.removed()):
            raise HeinzelError(REMOVED)
        known = {d.device: d for d in self.devices()}
        held = known.get(values["device"])
        if held is not None and held.action_key is not None and held.parent != parent and not replaceable(held):
            msg = "Another paired device holds this device's action key: register from that device, or unpair it first"
            raise HeinzelError(msg)
        route = known[values["device"]].route if values["device"] in known else b64(secrets.token_bytes(18))
        action: dict[str, object] = {}
        if action_key is not None:
            action = {
                "action_key": action_key,
                "action_scopes": sorted(set(action_scopes)),
                "parent": parent,
                "action_used": None,
            }
        try:
            device = PushDevice.model_validate({**values, **action, "route": route, "registered": now})
        except ValidationError as error:
            msg = f"The registration is invalid: {error.errors()[0]['loc'][0]}"
            raise HeinzelError(msg) from None
        self._track()
        on = relay and self.on()
        if on:
            answer = self.relay().put_route(route, device.token, device.environment, device.topic)
            if answer is not RelayAnswer.SENT:
                msg = f"The push relay refused the device ({answer.value}); try again later"
                raise HeinzelError(msg)
        with self.ledger.locked() as state:
            if on:
                state["routes"][route] = _route_digest(device)
            removed = device.device in state["removed"]  # removed while the relay was asked: `sync` takes the route
            if not removed:
                state["devices"].pop(device.device, None)
                state["devices"][device.device] = device.model_dump_json()
        if removed:
            raise HeinzelError(REMOVED)
        return device

    def removed(self) -> list[RemovedDevice]:
        """The devices whose registrations are refused."""
        if not self.ledger.path.exists():
            return []
        with self.ledger.locked() as state:
            return [RemovedDevice.model_validate_json(text) for text in state["removed"].values()]

    def allow(self, device: str) -> None:
        """Let a removed device register again; it appears in the list once its app does."""
        if self.ledger.path.exists():
            with self.ledger.locked() as state:
                state["removed"].pop(device, None)

    def sync(self) -> None:
        """Run `_sync`; never raises, since a push never costs a notice."""
        try:
            self._sync()
        except Exception as exc:  # noqa: BLE001 - isolation boundary: a push never costs a notice
            log_event(_EVENTS, "notify.push.failed", level=logging.WARNING, problem=type(exc).__name__)

    def _sync(self) -> None:
        """Make the relay hold a route for every device while it is on, and none of this install's while it is off.

        Calls the relay only when something differs. A failure stays for the next call.
        """
        if not self.ledger.path.exists():
            return
        self._track()
        on = self.on()
        with self.ledger.locked() as state:
            held = dict(state["routes"])
            wanted = {d.route: d for d in self.devices_in(state)} if on else {}
        stale = [route for route in held if route not in wanted]
        missing = [d for route, d in wanted.items() if held.get(route) != _route_digest(d)]
        if not stale and not missing:
            return
        relay = self.relay()
        for route in stale:
            if not self._delete_route(relay, route):
                break
        for device in missing:
            answer = relay.put_route(device.route, device.token, device.environment, device.topic)
            if answer is RelayAnswer.GONE:
                self._drop(device)
            elif answer is RelayAnswer.SENT:
                with self.ledger.locked() as state:
                    state["routes"][device.route] = _route_digest(device)
            else:
                break

    def _delete_route(self, relay: Relay, route: str) -> bool:
        """Remove a route at the relay; whether it is gone. Kept on the list until it is."""
        if relay.delete_route(route) is not RelayAnswer.SENT:
            return False
        with self.ledger.locked() as state:
            state["routes"].pop(route, None)
        return True

    def unregister(self, device: str, *, own: bool = False) -> bool:
        """Forget a device here and, if it has a route there, at the relay; whether it was registered.

        Unless `own` (the device switched itself off, and its app dropped this id), its id is refused from now on.
        """
        found = next((d for d in self.devices() if d.device == device), None)
        if found is None:
            return False
        self._track()
        with self.ledger.locked() as state:
            state["devices"].pop(found.device, None)
            if not own:
                entry = RemovedDevice(device=found.device, name=found.name, platform=found.platform)
                state["removed"][found.device] = entry.model_dump_json()
            routed = found.route in state["routes"]
        if routed:
            self._delete_route(self.relay(), found.route)
        return True

    def _drop(self, device: PushDevice) -> None:
        """Forget a device the relay says is gone: it removed the route itself."""
        with self.ledger.locked() as state:
            state["devices"].pop(device.device, None)
            state["routes"].pop(device.route, None)

    def action_device(self, device: str) -> PushDevice | None:
        """The registered device `device` if it has an action key; None otherwise."""
        found = next((d for d in self.devices() if d.device == device), None)
        return found if found is not None and found.action_key is not None else None

    def update_action(self, device: PushDevice, used: datetime | None) -> None:
        """Note when `device`'s action key was used; with `used` None, drop its key (expired or orphaned).

        Only the record `device` was read from changes: a registration since then wins.
        """
        update: dict[str, object] = (
            {"action_used": used}
            if used is not None
            else {"action_key": None, "action_scopes": [], "parent": None, "action_used": None}
        )
        with self.ledger.locked() as state:
            if state["devices"].get(device.device) == device.model_dump_json():
                state["devices"][device.device] = device.model_copy(update=update).model_dump_json()

    def send(
        self,
        notices: Sequence[Notice],
        wanted: Callable[[NoticeKind], bool],
        route: Callable[[Notice], str],
        now: datetime,
        offer: Callable[[Notice, PushDevice], GrantOffer | None] | None = None,
    ) -> tuple[int, list[str]]:
        """Push the due, recent notices not pushed yet to every device: how many pushes, and the ids a Mac took.

        `offer` gives a device's copy its one-use grant (ADR 0181), so each device's payload is its own.
        Never raises for the relay: a failure is logged and the rest wait for the next notice.
        """
        devices = self.devices()
        if not devices:
            return 0, []
        relay = self.relay()
        pushed, to_mac = 0, list[str]()
        offers: Callable[[Notice, PushDevice], GrantOffer | None] = offer or _no_offer
        for notice in notices:
            if not (
                notice.popup
                and notice.delivered_by is None
                and notice.resolved_at is None
                and now - WINDOW <= notice.due <= now
                and (notice.expires is None or now < notice.expires)
                and wanted(notice.kind)
            ):
                continue
            with self.ledger.locked() as state:
                if notice.id in state["sent"]:
                    continue
                state["sent"][notice.id] = json.dumps({"at": now.isoformat(), "devices": [d.device for d in devices]})
            collapse = self._collapse(notice.id)
            for device in devices:
                kind = "background" if device.platform == "macos" else "alert"
                plaintext = self._plaintext(notice, route(notice), now, offers(notice, device))
                if plaintext is None:
                    continue
                answer = self._push(relay, device, plaintext, collapse, kind)
                if answer is RelayAnswer.SENT:
                    pushed += 1
                    if device.platform == "macos":
                        to_mac.append(notice.id)
        return pushed, sorted(set(to_mac))

    @staticmethod
    def _plaintext(notice: Notice, route: str, now: datetime, offer: GrantOffer | None) -> bytes | None:
        """One device's payload; its grant is kept once the payload is final, else it goes without one.

        None: not even the plain payload can be built.
        """
        if offer is not None:
            try:
                plaintext, direct = fitted(notice, route, now, offer.fields)
                offer.keep(direct)
            except Exception as exc:  # noqa: BLE001 - isolation boundary: without a grant the notice opens the app
                log_event(_EVENTS, "notify.push.ungranted", level=logging.WARNING, problem=type(exc).__name__)
            else:
                return plaintext
        try:
            return fitted(notice, route, now)[0]
        except ValueError:
            log_event(_EVENTS, "notify.push.unbuilt", level=logging.WARNING, problem="ValueError")
            return None

    def clear_acted(self, notice_id: str, by: str, now: datetime) -> int:
        """Remove a notice a device acted on from the other devices it went to, once; how many clears were sent."""
        if not self.ledger.path.exists():
            return 0
        with self.ledger.locked() as state:
            if notice_id not in state["sent"] or notice_id in state["cleared"]:
                return 0
            state["cleared"][notice_id] = "1"
            targets = set(json.loads(state["sent"][notice_id]).get("devices", [])) - {by}
        relay, sent = self.relay(), 0
        for device in self.devices():
            if device.device in targets and (
                self._push(relay, device, clear_payload([notice_id], now), None, "background") is RelayAnswer.SENT
            ):
                sent += 1
        return sent

    def clear(self, notices: Sequence[Notice], seen: Callable[[Notice], bool], now: datetime) -> int:
        """Remove notices `seen` elsewhere from every device they went to, once; how many clears were sent."""
        if not self.ledger.path.exists():
            return 0
        with self.ledger.locked() as state:
            pending = {
                n.id: json.loads(state["sent"][n.id]).get("devices", [])
                for n in notices
                if n.id in state["sent"] and n.id not in state["cleared"] and seen(n)
            }
            for notice_id in pending:
                state["cleared"][notice_id] = "1"
        if not pending:
            return 0
        relay, sent = self.relay(), 0
        for device in self.devices():
            ids = sorted(i for i, targets in pending.items() if device.device in targets)
            if ids and self._push(relay, device, clear_payload(ids, now), None, "background") is RelayAnswer.SENT:
                sent += 1
        return sent

    def _push(self, relay: Relay, device: PushDevice, plaintext: bytes, collapse: str | None, kind: str) -> RelayAnswer:
        try:
            sealed = seal(device.public_key, device.device, plaintext)
            answer = relay.push(device.route, sealed, collapse, kind, hint=key_hint(device.public_key))
        except Exception as exc:  # noqa: BLE001 - isolation boundary: a push never costs the notice
            log_event(_EVENTS, "notify.push.failed", level=logging.WARNING, problem=type(exc).__name__)
            return RelayAnswer.FAILED
        if answer is RelayAnswer.GONE:
            self._drop(device)
            log_event(_EVENTS, "notify.push.gone", level=logging.INFO, platform=device.platform)
        return answer


def status(
    feature: bool, settings: "NotifySettings", registered: Sequence[PushDevice], removed: Sequence[RemovedDevice] = ()
) -> PushStatus:
    """Whether notices are pushed, which kinds, to which devices; never a token or key."""
    kinds = {kind.value: settings.pushes(kind) for kind in NoticeKind if kind is not NoticeKind.TEST}
    devices = [
        PushDeviceView(
            device=d.device,
            name=d.name,
            platform=d.platform,
            registered=d.registered,
            actions=d.action_scopes if d.action_key is not None else [],
        )
        for d in registered
    ]
    if not feature:
        detail = NEEDS_FEATURE
    elif not settings.push:
        detail = "Push is off: switch it on in Settings > Notifications, then turn it on in the app on each device."
    elif not devices:
        detail = "No device is registered: turn on push in the Heinzel app on your iPhone, iPad or Mac."
    else:
        detail = f"Notices are pushed to {len(devices)} device{'s' if len(devices) != 1 else ''}."
    return PushStatus(
        feature=feature, on=settings.push, kinds=kinds, devices=devices, removed=list(removed), detail=detail
    )


class Background:
    """Runs a job in a thread, one at a time; a call while it runs makes it run once more."""

    def __init__(self) -> None:
        """Nothing runs until `kick`."""
        self._busy = threading.Lock()
        self._again = threading.Event()

    def kick(self, job: Callable[[], object]) -> None:
        """Run `job` in the background, never waiting for it."""
        self._again.set()
        if not self._busy.acquire(blocking=False):
            return

        def run() -> None:
            try:
                while self._again.is_set():
                    self._again.clear()
                    job()
            finally:
                self._busy.release()

        threading.Thread(target=run, name="hz-notify-push", daemon=True).start()


def _route_digest(device: PushDevice) -> str:
    """What the relay holds for a device's route: a change means the route has to be registered again."""
    return hashlib.sha256(f"{device.token} {device.environment} {device.topic}".encode()).hexdigest()


def user_feature() -> bool:
    """Whether the person's own files switch `push_notices` on; a project's hz.toml can't. Off when unreadable."""
    try:
        settings = Config.load(Path.home()).settings(Settings, KERNEL_SECTION)
    except (HeinzelError, OSError, ValueError):
        return False
    return feature_enabled(settings, FEATURE)
