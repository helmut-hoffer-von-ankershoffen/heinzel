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

The meeting countdown's steps go the same way to iPhones and iPads only (`send_countdown`), once each and at most
`COUNTDOWN_PER_HOUR`. The phone may have scheduled the same step itself; its notification extension then shows the
push silently.

A registration belongs to the paired device that made it (`parent`), and unpairing that device ends it: nothing is
sealed for it any more in any process, and `sync` forgets it here and removes its route at the relay, again and again
until the relay did. A registration an older hz made names none; it keeps working and learns its parent the next time
the device registers. Settings says which have none.

A device registered by a paired device may add an Ed25519 action key with its scopes (ADR 0181): it signs the few
background actions under `/api/_web/device-action/`, checked in `_device_action`. The key lives on the device's
record, so forgetting the device forgets the key.
"""

__lazy_modules__ = [
    "heinzel.modules.system.notify",
    "heinzel.modules.system.notify._push_seal",
    "heinzel.modules.system.notify._text",
]

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

from pydantic import Field, ValidationError

from heinzel import HeinzelError, Notice, NoticeKind
from heinzel.kernel._logging import get_logger, log_event
from heinzel.kernel.session._self_chat import SelfChatLedger
from heinzel.modules.system.notify import _push_claims as claims
from heinzel.modules.system.notify._push_payload import (
    GrantOffer,
    clear_payload,
    countdown_payload,
    device_plaintext,
    no_offer,
)
from heinzel.modules.system.notify._push_relay import HttpRelay, Relay, RelayAnswer, Signer, signed_headers
from heinzel.modules.system.notify._push_seal import b64, load_cipher, open_sealed, seal, unb64
from heinzel.modules.system.notify._text import silent
from heinzel.services.core._paired_devices import StillPaired, paired_in, recorded_in
from heinzel.services.core._remembered import remembered
from heinzel.spec._model import BaseModel

__all__ = ["HttpRelay", "RelayAnswer", "b64", "open_sealed", "seal", "signed_headers", "unb64"]

if TYPE_CHECKING:
    from heinzel.modules.system.notify._models import NotifySettings
    from heinzel.services.core._attention import CountdownAlert

_EVENTS = get_logger("system.notify")

FEATURE = "push_notices"
RELAY_URL = "https://push.heinzel.team"
WINDOW = timedelta(hours=1)
"""Only notices that became due this recently are pushed, so switching push on doesn't replay a backlog."""
COUNTDOWN_PER_HOUR = 20
"""Countdown steps pushed in any hour, at most: four countdowns of five steps."""
NEEDS_FEATURE = (
    f"Push notifications need the preview feature {FEATURE}: add it to `features` under [hz] in your user "
    f"configuration or set HZ_FEATURES={FEATURE}"
)

DEVICE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
TOKEN = re.compile(r"^[0-9a-f]{64,200}$")
TOPIC = re.compile(r"^[A-Za-z0-9.-]{3,155}$")
Platform = Literal["ios", "macos"]
Environment = Literal["production", "sandbox"]
ActionScope = Literal["notice.reply", "notice.decide", "share.send", "attention", "widget.press"]
"""What a device's action key may do, each a separate switch in its registration (ADR 0181)."""
ACTION_KEY = r"^[A-Za-z0-9_-]{43}$"


CLOCK_SLACK = timedelta(days=1)
"""How far a clock may have been ahead when a phone was paired: what it registers once it is right is still its own."""


class PushDevice(BaseModel):
    """A device registered for pushes, as kept on this machine: its token and key never leave it but to the relay."""

    device: str = Field(pattern=DEVICE.pattern)
    name: str = Field(max_length=100)
    platform: Platform
    environment: Environment | None = None
    topic: str | None = Field(default=None, pattern=TOPIC.pattern)
    token: str | None = Field(default=None, pattern=TOKEN.pattern)
    """The APNs token; None with the other three push fields: a key-only device, nothing is ever pushed to it."""
    public_key: str | None = Field(default=None, min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")
    route: str = Field(pattern=r"^[A-Za-z0-9_-]{16,64}$")
    registered: datetime
    action_key: str | None = Field(default=None, pattern=ACTION_KEY)
    """The device's Ed25519 public key for signed background actions (ADR 0181); None: it has none."""
    action_scopes: list[ActionScope] = Field(default_factory=list[ActionScope], max_length=5)
    places: bool | None = None
    """Whether the key may tell of named places (ADR 0181); None: the app or its page is from before that question."""
    parent: str | None = Field(default=None, max_length=64)
    """The paired device (ADR 0046) that registered it: unpaired, its pushes and its action key end.

    None: an older hz kept it only beside an action key, or a page without a paired device registered."""
    action_used: datetime | None = None
    """When the action key last signed an accepted request, to the hour."""

    def relay_fields(self) -> tuple[str, str, str]:
        """The token, environment and topic the relay's route holds.

        Raises:
            ValueError: If the device is key-only.
        """
        if self.token is None or self.environment is None or self.topic is None:
            msg = "A key-only device has no push route"
            raise ValueError(msg)
        return self.token, self.environment, self.topic

    @property
    def pushable(self) -> bool:
        """Whether a push can reach it: a key-only device (ADR 0181) has no token, public key, topic or environment."""
        return None not in (self.token, self.public_key, self.topic, self.environment)


class PushDeviceView(BaseModel):
    """A registered device as listed: no token, no key."""

    device: str = Field(description="The device's own id, random, made by the app.")
    name: str = Field(description="What the app calls the device, such as `iPhone`.")
    platform: Platform = Field(description="`ios` (iPhone and iPad) or `macos`.")
    registered: datetime = Field(description="When it last registered.")
    linked: bool = Field(
        default=True,
        description="Whether it belongs to a paired device, so that unpairing ends its pushes. False: remove it here "
        "if you no longer have it; it links itself when the app is next opened on it.",
    )
    actions: list[ActionScope] = Field(
        default_factory=list[ActionScope],
        description="What it may do from a notification with its action key; empty: nothing.",
    )


class RemovedDevice(BaseModel):
    """A device removed from the list: its registrations are refused until it is allowed again."""

    device: str = Field(description="The device's own id.")
    name: str = Field(description="What the app called it.")
    platform: Platform = Field(description="`ios` (iPhone and iPad) or `macos`.")


def _removed_by_newer(device: str, entry: object) -> RemovedDevice:
    """What can be told of an entry a newer hz wrote: enough to allow the device again."""
    told = cast("dict[str, object]", entry) if isinstance(entry, dict) else {}
    try:
        return RemovedDevice.model_validate({**told, "device": device})
    except ValidationError:
        return RemovedDevice(device=device, name="A device removed with a newer hz", platform="ios")


REMOVED = "This device was removed from the push list: choose Allow again in Settings > Notifications first"


def _removed_entry(device: str, text: str) -> RemovedDevice:
    """The device as removed; a text this hz can't read still names it, so that it can be allowed again."""
    try:
        return RemovedDevice.model_validate_json(text)
    except ValidationError:
        return _removed_by_newer(device, text)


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
    share: bool = Field(default=False, description="Whether Send to Heinzel (`share_to_heinzel`) is on here.")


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
    from cryptography.hazmat.primitives.asymmetric import ed25519  # noqa: PLC0415 - as in _push_seal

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


PUSH_FIELDS = ("token", "public_key", "topic", "environment")
"""What only a push registration carries: all four or none (a key-only registration, ADR 0181)."""


def _check(values: dict[str, str]) -> None:
    """Refuse a registration that isn't what an app sends.

    Raises:
        HeinzelError: If a value is malformed, or only some of the push fields are there.
    """
    if not DEVICE.match(values["device"]):
        msg = "The device id isn't a UUID"
        raise HeinzelError(msg)
    given = [name for name in PUSH_FIELDS if name in values]
    if not given:
        return
    if len(given) != len(PUSH_FIELDS):
        msg = "A push registration needs the token, public key, topic and environment together"
        raise HeinzelError(msg)
    from cryptography.hazmat.primitives.asymmetric import x25519  # noqa: PLC0415 - as in _push_seal

    try:
        key = unb64(values["public_key"])
        x25519.X25519PublicKey.from_public_bytes(key)
    except ValueError:
        msg = "The device's public key isn't an X25519 key"
        raise HeinzelError(msg) from None
    if not TOKEN.match(values["token"]):
        msg = "The APNs token isn't hexadecimal"
        raise HeinzelError(msg)
    if values.get("environment") == "sandbox":
        msg = (
            "This build uses the APNs sandbox, and the Heinzel push key is production-only: only TestFlight and App "
            "Store builds can receive pushes"
        )
        raise HeinzelError(msg)


def _keep_push(values: dict[str, str], held: PushDevice | None) -> dict[str, str]:
    """`values`, with a held device's push fields when they have none: a key-only registration never takes a route."""
    if held is None or not held.pushable or "token" in values:
        return values
    return {**values, **{name: str(getattr(held, name)) for name in PUSH_FIELDS}}


class Pusher:
    """The devices, this install's relay key, and which notices went to which devices; all in one private directory."""

    def __init__(self, directory: Path, relay_url: str = RELAY_URL) -> None:
        """Keep the push state under `directory`; nothing is written until something registers."""
        self.directory = directory
        self.ledger = SelfChatLedger(
            directory, "push", ("devices", "sent", "cleared", "install", "routes", "removed", "countdown")
        )
        self.relay_url = relay_url
        self.on: Callable[[], bool] = lambda: False
        """Whether the person switched the relay on; the service sets it. Closed until then."""
        self.paired: StillPaired = paired_in(directory.parent.parent)
        """Whether a paired device still stands; raises when that can't be told."""
        self.recorded = recorded_in(directory.parent.parent)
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

    def install_key(self) -> Signer:
        """This install's Ed25519 key for the relay, made once, kept 0600."""
        from cryptography.hazmat.primitives.asymmetric import ed25519  # noqa: PLC0415 - as in _push_seal

        load_cipher()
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

    def ended(self, device: PushDevice) -> bool | None:
        """Whether the paired device that registered `device` is gone; None when that can't be told now."""
        if device.parent is None:
            return False
        try:
            return not self.paired(device.parent, device.registered + CLOCK_SLACK)
        except (HeinzelError, OSError) as exc:
            log_event(_EVENTS, "notify.push.parent_unknown", level=logging.WARNING, problem=type(exc).__name__)
            return None

    def _removed(self, device: PushDevice) -> bool:
        """Whether the paired device that registered `device` has no record any more.

        While it has one, a pairing that went unused only gets nothing: a clock put right brings its pushes back.
        """
        if not self.ended(device) or device.parent is None:
            return False
        try:
            return not self.recorded(device.parent)
        except (HeinzelError, OSError):
            return False

    def _parent(self, given: str | None, held: PushDevice | None) -> str | None:
        """Whom a registration belongs to: the paired device that sends it, else the one it had that still stands."""
        return held.parent if given is None and held is not None and self.ended(held) is False else given

    def pushable(self) -> list[PushDevice]:
        """The registered devices a push may go to: with a token (ADR 0181), and not unpaired as far as can be told."""
        return [d for d in self.devices() if d.pushable and self.ended(d) is False]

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
        places: bool | None = None,
    ) -> PushDevice:
        """Register a device, or rotate its token: the same device keeps its route.

        With the relay off, or `relay` False, the device and its action key are only kept here: nothing is sent to the
        relay, and `sync` registers the route later, once it is on.

        Each registration replaces the action key: one without it leaves the device without one. `parent` is the
        paired device that sends the registration, None for any other caller (ADR 0181), which leaves a parent that
        still stands in place. A key another caller registered is replaced only when `replaceable` says its parent no
        longer stands. `places`: whether the key may tell of named places.

        Raises:
            HeinzelError: If the registration is malformed, would take another paired device's key, or the relay
                refused it.
        """
        _check(values)
        _check_action(action_key, [*action_scopes, *(["place"] if places else [])], parent)
        if self._refused(values["device"]):
            raise HeinzelError(REMOVED)
        held = next((d for d in self.devices() if d.device == values["device"]), None)
        if held is not None and held.action_key is not None and held.parent != parent and not replaceable(held):
            msg = "Another paired device holds this device's action key: register from that device, or unpair it first"
            raise HeinzelError(msg)
        route = held.route if held is not None else b64(secrets.token_bytes(18))
        values = _keep_push(values, held)
        action: dict[str, object] = {}
        if action_key is not None:
            action = {"action_key": action_key, "action_scopes": sorted(set(action_scopes)), "places": places}
        try:
            device = PushDevice.model_validate(
                {**values, **action, "parent": self._parent(parent, held), "route": route, "registered": now}
            )
        except ValidationError as error:
            msg = f"The registration is invalid: {error.errors()[0]['loc'][0]}"
            raise HeinzelError(msg) from None
        self._track()
        on = relay and self.on() and device.pushable
        if on:
            answer = self.relay().put_route(route, *device.relay_fields())
            if answer is not RelayAnswer.SENT:
                msg = f"The push relay refused the device ({answer.value}); try again later"
                raise HeinzelError(msg)
        with self.ledger.locked() as state:
            if on:
                state["routes"][route] = _route_digest(device)
            # Removed while the relay was asked: `sync` takes the route.
            removed = device.device in {**state["removed"], **self.ledger.unread("removed")}
            if not removed:
                state["devices"].pop(device.device, None)
                state["devices"][device.device] = device.model_dump_json()
        if removed:
            raise HeinzelError(REMOVED)
        return device

    def _refused(self, device: str) -> bool:
        """Whether a person removed the device, also when a newer hz wrote so in words this one can't read."""
        if not self.ledger.path.exists():
            return False
        with self.ledger.locked() as state:
            return device in state["removed"] or device in self.ledger.unread("removed")

    def removed(self) -> list[RemovedDevice]:
        """The devices whose registrations are refused, each to be allowed again."""
        if not self.ledger.path.exists():
            return []
        with self.ledger.locked() as state:
            known = [_removed_entry(device, text) for device, text in state["removed"].items()]
            return known + [_removed_by_newer(device, entry) for device, entry in self.ledger.unread("removed").items()]

    def allow(self, device: str) -> None:
        """Let a removed device register again; it appears in the list once its app does."""
        if self.ledger.path.exists():
            with self.ledger.locked(change=True) as state:
                state["removed"].pop(device, None)
                self.ledger.drop_unread("removed", device)

    def forget_ended(self, *, unlinked: bool = False) -> list[PushDevice]:
        """Forget every device whose paired device is gone, with `unlinked` also those that name none; the ones gone.

        Its route stays on the list of routes until the relay removed it (`sync`).
        """
        if not self.ledger.path.exists():
            return []
        self._track()
        gone = [d for d in self.devices() if self._removed(d) or (unlinked and d.parent is None)]
        with self.ledger.locked() as state:
            current = self.devices_in(state)  # as read, not as text: an older hz wrote fewer fields
            gone = [device for device in gone if device in current]  # not registered again since
            for device in gone:
                del state["devices"][device.device]
        for device in gone:
            log_event(_EVENTS, "notify.push.unpaired", level=logging.INFO, platform=device.platform)
        return gone

    def sync(self) -> list[PushDevice]:
        """Run `forget_ended` and `_sync`; never raises, since a push never costs a notice. The devices forgotten."""
        gone: list[PushDevice] = []
        try:
            gone = self.forget_ended()
            self._sync()
        except Exception as exc:  # noqa: BLE001 - isolation boundary: a push never costs a notice
            log_event(_EVENTS, "notify.push.failed", level=logging.WARNING, problem=type(exc).__name__)
        return gone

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
            wanted = {d.route: d for d in self.devices_in(state) if d.pushable} if on else {}
        stale = [route for route in held if route not in wanted]
        missing = [d for route, d in wanted.items() if held.get(route) != _route_digest(d)]
        if not stale and not missing:
            return
        relay = self.relay()
        for route in stale:
            if not self._delete_route(relay, route):
                break
        for device in missing:
            answer = relay.put_route(device.route, *device.relay_fields())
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

        A list that can't be read now refuses (`StateUnreadableError`): the device would go on getting notices.

        Unless `own` (the device switched itself off, and its app dropped this id), its id is refused from now on.
        """
        if not self.ledger.path.exists():
            return False
        with self.ledger.locked(change=True) as state:
            found = next((d for d in self.devices_in(state) if d.device == device), None)
        if found is None:
            return False
        self._track()
        with self.ledger.locked(change=True) as state:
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
            else {"action_key": None, "action_scopes": [], "places": None, "action_used": None}
        )
        with self.ledger.locked() as state:
            if device in self.devices_in(state):  # as read, not as text: an older hz wrote fewer fields
                state["devices"][device.device] = device.model_copy(update=update).model_dump_json()

    @staticmethod
    def _can_seal() -> bool:
        """Whether a push can be sealed now; asked before anything is marked as sent, so a refusal loses nothing."""
        try:
            load_cipher()
        except Exception as exc:  # noqa: BLE001 - half replaced files fail in any way; the next call tries again
            log_event(_EVENTS, "notify.push.unavailable", level=logging.WARNING, problem=type(exc).__name__)
            return False
        return True

    def send(
        self,
        notices: Sequence[Notice],
        wanted: Callable[[NoticeKind], bool],
        route: Callable[[Notice], str],
        now: datetime,
        offer: Callable[[Notice, PushDevice], GrantOffer | None] | None = None,
    ) -> tuple[int, list[str]]:
        """Push the due notices to every device they did not reach yet: how many pushes, and the ids a Mac took.

        `offer` gives a device's copy its one-use grant (ADR 0181), so each device's payload is its own.
        Never raises for the relay: a failure is logged, and tried again for an hour (`again_at`).
        """
        devices = self.pushable()
        if not devices or not self._can_seal():
            return 0, []
        relay = self.relay()
        pushed, to_mac = 0, list[str]()
        offers: Callable[[Notice, PushDevice], GrantOffer | None] = offer or no_offer
        for notice in notices:
            if not claims.is_open(notice, now, WINDOW) or not wanted(notice.kind) or silent(notice):
                continue  # a silent one would make a phone ring
            with self.ledger.locked() as state:
                chosen = claims.claim(state["sent"], notice, {d.device: d.platform for d in devices}, now, WINDOW)
            refused = list[str]()
            for device in (each for each in devices if each.device in chosen):
                plaintext = device_plaintext(notice, route(notice), now, offers(notice, device))
                if plaintext is None:
                    continue
                kind = "background" if device.platform == "macos" else "alert"
                answer = self._push(relay, device, plaintext, self._collapse(notice.id), kind)
                pushed += answer is RelayAnswer.SENT
                if answer in {RelayAnswer.FAILED, RelayAnswer.LIMITED}:
                    refused.append(device.device)
                elif answer is RelayAnswer.SENT and device.platform == "macos":
                    to_mac.append(notice.id)
            if chosen:
                with self.ledger.locked() as state:
                    claims.answered(state["sent"], notice.id, refused, now)
        return pushed, sorted(set(to_mac))

    def has_a_phone(self) -> bool:
        """Whether an iPhone or iPad is registered that a push may go to."""
        return any(device.platform == "ios" for device in self.pushable())

    def leaves_to_phone(self, notice: Notice, wanted: Callable[[NoticeKind], bool], now: datetime) -> bool:
        """Whether an iPhone or iPad has this notice or gets it now; `send` asks the same before it pushes."""
        with self.ledger.locked() as state:
            before = state["sent"].get(notice.id)
        return self.has_a_phone() and claims.is_there(notice, before, now, WINDOW, wanted=wanted(notice.kind))

    def again_at(self, now: datetime) -> datetime | None:
        """When a push the relay did not take is tried again; None when none waits for that."""
        if not self.ledger.path.exists():
            return None
        with self.ledger.locked() as state:
            return claims.again_at(state["sent"], now, WINDOW)

    def forget_ahead(self, now: datetime) -> None:
        """Drop the countdown steps a clock that was ahead pushed: in truth their time has not come, and they go again.

        Asked at every look for due steps: once the time they were written for is reached, nothing tells them apart.
        """
        with self.ledger.locked() as state:
            sent = state["countdown"]
            for key in [key for key, at in sent.items() if remembered(datetime.fromisoformat(at), now) is None]:
                del sent[key]

    def send_countdown(self, alert: "CountdownAlert", now: datetime) -> int:
        """Push one countdown step to every iPhone and iPad; how many took it.

        Claimed before the relay is called, like a notice, by object, step and time, so a moved target alerts again.
        All steps of one countdown share an opaque collapse id. Never raises for the relay.
        """
        devices = [d for d in self.pushable() if d.platform == "ios"]
        if not devices or not self._can_seal():
            return 0
        key = f"{alert.object}:{alert.offset}:{alert.due}"
        with self.ledger.locked() as state:
            sent = state["countdown"]
            for old in [k for k, at in sent.items() if now - datetime.fromisoformat(at) > WINDOW]:
                del sent[old]
            if key in sent or len(sent) >= COUNTDOWN_PER_HOUR:
                return 0
            sent[key] = now.isoformat()
        relay, collapse = self.relay(), self._collapse(f"countdown:{alert.object}")
        plaintext = countdown_payload(alert, now)
        return sum(self._push(relay, d, plaintext, collapse, "alert") is RelayAnswer.SENT for d in devices)

    def wake_phones(self, now: datetime) -> int:
        """A background push without content to every iPhone and iPad: the app reads the countdown again."""
        devices = [device for device in self.pushable() if device.platform == "ios"]
        if not devices or not self._can_seal():
            return 0
        relay, nothing = self.relay(), clear_payload([], now)
        return sum(self._push(relay, d, nothing, None, "background") is RelayAnswer.SENT for d in devices)

    def clear_acted(self, notice_id: str, by: str, now: datetime) -> int:
        """Remove a notice a device acted on from the other devices it went to, once; how many clears were sent."""
        if not self.ledger.path.exists():
            return 0
        with self.ledger.locked() as state:
            if notice_id not in state["sent"] or notice_id in state["cleared"] or not self._can_seal():
                return 0
            state["cleared"][notice_id] = "1"
            targets = set(json.loads(state["sent"][notice_id]).get("devices", [])) - {by}
        relay, sent = self.relay(), 0
        for device in self.pushable():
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
            if not pending or not self._can_seal():
                return 0
            for notice_id in pending:
                state["cleared"][notice_id] = "1"
        relay, sent = self.relay(), 0
        for device in self.pushable():
            ids = sorted(i for i, targets in pending.items() if device.device in targets)
            if ids and self._push(relay, device, clear_payload(ids, now), None, "background") is RelayAnswer.SENT:
                sent += 1
        return sent

    def _push(self, relay: Relay, device: PushDevice, plaintext: bytes, collapse: str | None, kind: str) -> RelayAnswer:
        if device.public_key is None:
            return RelayAnswer.FAILED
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
            linked=d.parent is not None,
            actions=d.action_scopes if d.action_key is not None else [],
        )
        for d in registered
        if d.pushable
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


def _route_digest(device: PushDevice) -> str:
    """What the relay holds for a device's route: a change means the route has to be registered again."""
    return hashlib.sha256(f"{device.token} {device.environment} {device.topic}".encode()).hexdigest()
