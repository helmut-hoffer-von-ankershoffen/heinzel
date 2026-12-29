"""A paired device's action key signs background actions (ADR 0181): registered with push, checked fail closed."""

import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
from fastapi import FastAPI
from fastapi.testclient import TestClient

from heinzel import HeinzelError, Notifications
from heinzel.heads.web._device_action import MAX_BODY, add_device_actions
from heinzel.modules.system.client import Devices
from heinzel.modules.system.notify import NotifyService, NotifySettings
from heinzel.modules.system.notify._device_action import (
    MAX_NONCES,
    MAX_NONCES_PER_DEVICE,
    Answer,
    DeviceAction,
    DeviceActionCheck,
    DeviceActionRefusedError,
    NonceStore,
    canonical,
    paired_device,
    signed_headers,
)
from heinzel.modules.system.notify._native import Native
from heinzel.modules.system.notify._push import FEATURE, PushDevice, Pusher, RelayAnswer, b64
from heinzel.modules.system.notify._push import signed_headers as relay_headers
from heinzel.services.core._attention import CountdownAlert

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")
DEVICE = "0f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f"
PATH = "/api/_web/device-action/reply"
BODY = b'{"grant":"g-1","text":"Yes"}'
FIXTURE = Path(__file__).resolve().parents[3] / "apple" / "tests" / "fixtures" / "device-action-signed.json"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 10, 21, 12, 0, tzinfo=BERLIN)

    def __call__(self) -> datetime:
        return self.now

    @property
    def stamp(self) -> int:
        return int(self.now.timestamp())


class Relay:
    def put_route(self, route: str, token: str, environment: str, topic: str) -> RelayAnswer:
        return RelayAnswer.SENT

    def delete_route(self, route: str) -> RelayAnswer:
        return RelayAnswer.SENT

    def push(self, *args: object, **values: object) -> RelayAnswer:
        return RelayAnswer.SENT


class World:
    """One workspace: a paired app, its push registration with an action key, and the check over both."""

    def __init__(self, tmp_path: Path, settings, *, feature: bool = True) -> None:
        self.clock = Clock()
        kernel = settings.model_copy(update={"features": frozenset({FEATURE})}) if feature else settings
        self.service = NotifyService(
            kernel,
            NotifySettings.model_validate({"push": True}),
            {"working_hours": "09-18", "timezone": "Europe/Berlin"},
            clock=self.clock,
            notifier=Native(None, None, detail="none"),
        )
        self.service.pusher.relay = Relay
        self.service.push_in_background = False
        self.paired = Devices(tmp_path / "web", clock=self.clock)
        self.parent, _ = self.paired.pair("iPhone app")
        self.service.actions.parent = lambda: self.parent.id
        self.service.trust_paired(self.paired.still_paired)
        self.key = ed25519.Ed25519PrivateKey.generate()
        self.nonce = 0
        directory = self.service.pusher.directory
        self.check = DeviceActionCheck(Pusher(directory), self.paired.still_paired, NonceStore(directory), self.clock)

    @property
    def action_key(self) -> str:
        return b64(self.key.public_key().public_bytes_raw())

    def register(self, scopes: tuple[str, ...] = ("notice.reply",), *, action_key: str | None = "") -> None:
        self.service.push_register(
            action_key=self.action_key if action_key == "" else action_key,
            action_scopes=scopes,
            device=DEVICE,
            name="Test iPhone",
            platform="ios",
            environment="production",
            topic="team.example.app",
            token="ab" * 32,
            public_key=b64(x25519.X25519PrivateKey.generate().public_key().public_bytes_raw()),
        )

    def headers(self, *, path: str = PATH, body: bytes = BODY, stamp: int | None = None, nonce: str = "") -> dict:
        self.nonce += 1
        nonce = nonce or b64(hashlib.sha256(str(self.nonce).encode()).digest()[:16])
        signed = signed_headers(
            self.key, DEVICE, "POST", path, body, self.clock.stamp if stamp is None else stamp, nonce
        )
        return {name.lower(): value for name, value in signed.items()}

    def verify(self, headers: dict, *, scope: str = "notice.reply", body: bytes = BODY) -> PushDevice:
        return self.check.verify(method="POST", path=PATH, headers=headers, body=body, scope=scope)  # type: ignore[arg-type]

    def stored(self) -> PushDevice:
        [device] = self.service.pusher.devices()
        return device


@pytest.fixture
def world(tmp_path, settings) -> World:
    return World(tmp_path, settings)


def _refused(world: World, headers: dict, **values: object) -> DeviceActionRefusedError:
    with pytest.raises(DeviceActionRefusedError) as refused:
        world.verify(headers, **values)  # type: ignore[arg-type]
    return refused.value


# Registration


def test_a_paired_device_registers_its_action_key_with_its_scopes(world):
    world.register(("notice.decide", "notice.reply", "notice.reply"))
    device = world.stored()
    assert device.action_key == world.action_key
    assert device.action_scopes == ["notice.decide", "notice.reply"]
    assert device.parent == world.parent.id
    [view] = world.service.push_status().devices
    assert view.actions == ["notice.decide", "notice.reply"]
    assert world.action_key not in world.service.push_status().model_dump_json()


def test_only_a_paired_device_may_register_an_action_key(world):
    world.service.actions.parent = lambda: None  # the session token, the CLI
    with pytest.raises(HeinzelError, match="paired device"):
        world.register()
    assert world.service.pusher.devices() == []


@pytest.mark.parametrize(
    ("scopes", "action_key", "problem"),
    [
        ((), "", "at least one scope"),
        (("notice.reply",), None, "need an action key"),
        (("notice.reply",), "A" * 10, "isn't an Ed25519 key"),
        (("notice.reply",), "!" * 43, "isn't an Ed25519 key"),
    ],
)
def test_a_malformed_action_registration_is_refused(world, scopes, action_key, problem):
    with pytest.raises(HeinzelError, match=problem):
        world.register(scopes, action_key=action_key)
    assert world.service.pusher.devices() == []


def _key_only(world, scopes=("notice.reply",)):
    world.service.push_register(
        action_key=world.action_key, action_scopes=scopes, device=DEVICE, name="Mac", platform="macos"
    )


def test_a_key_only_registration_is_refused_without_an_action_of_its_own_feature(world):
    with pytest.raises(HeinzelError, match="needs an action that is switched on"):
        _key_only(world)  # notice scopes need a token and push
    assert world.service.pusher.devices() == []


def test_a_key_only_registration_keeps_a_push_devices_route_and_token(world):
    world.register()
    held = world.stored()
    world.service.actions.add("probe", "attention", lambda device, body: (200, {}), lambda: True)
    _key_only(world, ("attention", "notice.reply"))
    kept = world.stored()
    assert (kept.token, kept.public_key, kept.topic, kept.route) == (
        held.token,
        held.public_key,
        held.topic,
        held.route,
    )
    assert kept.action_scopes == ["attention"]


def test_a_key_only_device_is_never_pushed_to_or_sent_to_the_relay(world):
    world.service.actions.add("probe", "attention", lambda device, body: (200, {}), lambda: True)
    _key_only(world, ("attention",))
    assert world.stored().pushable is False
    assert world.service.pusher.pushable() == []
    assert world.service.push_status().devices == []
    world.service.pusher.sync()
    with world.service.pusher.ledger.locked() as state:
        assert state["routes"] == {}


def test_some_push_fields_without_the_others_are_refused(world):
    with pytest.raises(HeinzelError, match="together"):
        world.service.push_register(
            action_key=world.action_key,
            action_scopes=("attention",),
            device=DEVICE,
            name="Mac",
            platform="macos",
            token="ab" * 32,
        )


def test_registering_again_without_the_key_removes_it(world):
    world.register()
    world.register((), action_key=None)
    assert world.stored().action_key is None
    assert _refused(world, world.headers()).status == 401


# The check


def test_a_signed_request_from_a_registered_key_is_accepted(world):
    world.register()
    assert world.verify(world.headers()).device == DEVICE


def test_a_wrong_signature_is_refused(world):
    world.register()
    world.key = ed25519.Ed25519PrivateKey.generate()  # not the registered key
    assert _refused(world, world.headers()).reason == "signature"


@pytest.mark.parametrize("part", ["path", "body"])
def test_a_signature_over_anything_else_is_refused(world, part):
    world.register()
    headers = world.headers(path="/api/_web/device-action/decide") if part == "path" else world.headers(body=b"{}")
    assert _refused(world, headers).reason == "signature"


def test_the_relays_signature_never_fits_here(world):
    world.register()
    relay = {
        name.lower(): value for name, value in relay_headers(world.key, "POST", PATH, BODY, world.clock.stamp).items()
    }
    headers = world.headers()
    headers["heinzel-signature"] = relay["heinzel-signature"]
    assert _refused(world, headers).reason == "signature"


def test_a_replay_is_refused_even_by_a_new_check(world):
    world.register()
    headers = world.headers()
    world.verify(headers)
    assert _refused(world, headers).reason == "replay"
    again = DeviceActionCheck(
        Pusher(world.service.pusher.directory), world.paired.still_paired, world.check.nonces, world.clock
    )
    with pytest.raises(DeviceActionRefusedError, match="replay"):
        again.verify(method="POST", path=PATH, headers=headers, body=BODY, scope="notice.reply")


def test_a_scope_not_switched_on_is_refused(world):
    world.register(("notice.reply",))
    refused = _refused(world, world.headers(), scope="notice.decide")
    assert (refused.status, refused.reason) == (403, "scope")


@pytest.mark.parametrize("seconds", [-301, 301])
def test_a_timestamp_outside_five_minutes_is_refused(world, seconds):
    world.register()
    assert _refused(world, world.headers(stamp=world.clock.stamp + seconds)).reason == "timestamp"
    world.verify(world.headers(stamp=world.clock.stamp + (299 if seconds > 0 else -299)))


def test_unpairing_the_parent_revokes_the_key(world):
    world.register()
    world.paired.revoke(world.parent.id)
    assert _refused(world, world.headers()).reason == "unpaired"
    assert world.stored().action_key is None, "dropped, not only refused"


def test_a_new_pairing_never_inherits_an_old_key(world):
    world.register()
    world.paired.revoke(world.parent.id)
    world.clock.now += timedelta(minutes=1)
    newer, _ = world.paired.pair("iPhone app")
    world.check = DeviceActionCheck(  # as if the new pairing had the old id
        world.check.pusher,
        lambda device, since: device == world.parent.id and newer.created <= since,
        world.check.nonces,
        world.clock,
    )
    assert _refused(world, world.headers()).reason == "unpaired"


def test_stop_pushing_to_this_device_revokes_the_key(world):
    world.register()
    world.service.push_unregister(DEVICE)
    assert _refused(world, world.headers()).reason == "unknown device"


@pytest.mark.parametrize("scopes", [("notice.reply",), ("attention",)])
def test_a_phone_that_signed_out_is_forgotten_and_gets_no_reminder(world, scopes):
    """The app asks once it can, maybe days later: whatever its key may do, it may take its own address away."""
    asked: list[str] = []

    class Watched(Relay):
        def push(self, *args: object, **values: object) -> RelayAnswer:
            asked.append("push")
            return RelayAnswer.SENT

        def delete_route(self, route: str) -> RelayAnswer:
            asked.append("delete")
            return RelayAnswer.SENT

    def step(offset: int) -> CountdownAlert:
        due = world.clock.stamp + offset * 60
        return CountdownAlert(object="a1b2c3d4", offset=offset, due=due, title="Mina", body="Review now.", sound="tap")

    def leave(body: bytes = b"{}") -> Answer:
        path = PATH.replace("reply", "push-off")
        return world.service.device_action("push-off", world.headers(path=path, body=body), b"{}")

    world.service.pusher.relay = Watched
    world.register(scopes)
    assert world.service.push_countdown(step(-5)) == 1
    world.service.push_feature = lambda: False  # switched off meanwhile: leaving works all the same
    assert leave(b"{ }")[0] == 401, "only what its key signed"
    assert leave() == (200, {"status": "off"})
    world.service.push_feature = lambda: True
    assert asked == ["push", "delete"]
    assert world.service.push_countdown(step(-2)) == 0
    assert asked == ["push", "delete"]
    assert world.service.pusher.devices() == []
    assert world.service.pusher.removed() == [], "signed in again, it may register"
    assert leave()[0] == 401, "said twice: nothing left to forget"
    world.register(scopes)
    assert world.service.push_countdown(step(-1)) == 1


def test_a_key_unused_for_thirty_days_is_dropped(world):
    world.register()
    world.clock.now += timedelta(days=29)
    world.check = DeviceActionCheck(  # the parent stays paired: the app opened the page meanwhile
        world.check.pusher,
        lambda device, since: device == world.parent.id and world.parent.created <= since,
        world.check.nonces,
        world.clock,
    )
    world.verify(world.headers())
    assert world.stored().action_used == world.clock.now
    world.clock.now += timedelta(days=30, seconds=1)
    assert _refused(world, world.headers()).reason == "expired"
    assert world.stored().action_key is None


@pytest.mark.parametrize(
    ("header", "value"),
    [
        ("heinzel-device", "not-a-uuid"),
        ("heinzel-timestamp", "12.5"),
        ("heinzel-nonce", "short"),
        ("heinzel-signature", "A" * 85),
        ("heinzel-signature", None),
    ],
)
def test_a_malformed_or_missing_header_is_refused(world, header, value):
    world.register()
    headers = world.headers()
    if value is None:
        del headers[header]
    else:
        headers[header] = value
    assert _refused(world, headers).status == 401


def test_an_unknown_device_is_refused(world):
    world.register()
    headers = world.headers()
    headers["heinzel-device"] = "1f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f"
    assert _refused(world, headers).reason == "unknown device"


def test_a_full_nonce_store_refuses_instead_of_forgetting(world):
    world.register()
    store = world.check.nonces
    for index in range(MAX_NONCES):  # other devices, each within its own share
        other = f"{index % 4:08d}-1d2b-4c3a-9e8f-7a6b5c4d3e2f"
        store.claim(other, f"{index:022d}", world.clock.stamp, world.clock.now)
    assert _refused(world, world.headers()).status == 429
    world.clock.now += timedelta(minutes=6)  # every kept nonce's timestamp is outside the window now
    world.verify(world.headers())


def test_a_check_that_cannot_be_made_refuses(world):
    world.register()

    def broken(device: str, since: datetime) -> bool:
        raise OSError

    world.check = DeviceActionCheck(world.check.pusher, broken, world.check.nonces, world.clock)
    assert _refused(world, world.headers()).status == 503


def test_the_shared_fixture_verifies_here_as_the_apps_sign_it():
    """The Swift test checks the same fixture with CryptoKit: one context, one canonical form, one header set."""
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    key = ed25519.Ed25519PrivateKey.from_private_bytes(hashlib.sha256(fixture["label"].encode()).digest())
    assert b64(key.public_key().public_bytes_raw()) == fixture["public_key"]
    body = fixture["body"].encode()
    assert hashlib.sha256(body).hexdigest() == fixture["body_sha256"]
    parts = (fixture["device"], fixture["method"], fixture["path"], fixture["timestamp"], fixture["nonce"], body)
    assert canonical(*parts).decode() == fixture["canonical"]
    signed = signed_headers(
        key, fixture["device"], fixture["method"], fixture["path"], body, fixture["timestamp"], fixture["nonce"]
    )
    assert signed == fixture["headers"]


# The route


def _app(world: World, *, feature: bool = True) -> tuple[TestClient, list[PushDevice]]:
    ran: list[PushDevice] = []

    def run(device: PushDevice, body: bytes) -> Answer:
        ran.append(device)
        return 200, {"ok": True, "body": body.decode()}

    world.service.push_feature = lambda: feature
    world.service.actions.actions = {"reply": DeviceAction("notice.reply", run)}
    app = FastAPI()
    add_device_actions(app, lambda: world.service)
    return TestClient(app), ran


def test_the_route_runs_the_action_only_for_a_valid_signature(world):
    world.register()
    client, ran = _app(world)
    answer = client.post(PATH, content=BODY, headers=world.headers())
    assert answer.status_code == 200
    assert answer.json() == {"ok": True, "body": BODY.decode()}
    assert answer.headers["cache-control"] == "no-store"
    assert [d.device for d in ran] == [DEVICE]
    bad = client.post(PATH, content=BODY, headers={**world.headers(), "authorization": "Bearer hzd_anything"})
    assert bad.status_code == 200, "a bearer neither helps nor hurts: the signature is the credential"
    forged = world.headers()
    forged["heinzel-nonce"] = "B" * 22
    refused = client.post(PATH, content=BODY, headers=forged)
    assert refused.status_code == 401
    assert "signed" in refused.json()["error"]
    assert len(ran) == 2


def test_the_route_is_dark_and_has_only_the_registered_actions(world):
    world.register()
    dark, ran = _app(world, feature=False)
    assert dark.post(PATH, content=BODY, headers=world.headers()).status_code == 404
    client, ran = _app(world)
    assert client.post("/api/_web/device-action/decide", content=BODY, headers=world.headers()).status_code == 404
    assert client.get(PATH).status_code == 405
    assert ran == []
    app = FastAPI()
    add_device_actions(app, lambda: None)  # no system.notify
    assert TestClient(app).post(PATH, content=BODY, headers=world.headers()).status_code == 404


def test_the_route_refuses_a_query_a_repeated_header_and_a_large_body(world):
    world.register()
    client, ran = _app(world)
    assert client.post(PATH + "?x=1", content=BODY, headers=world.headers()).status_code == 400
    headers = [*world.headers().items(), ("heinzel-nonce", "C" * 22)]
    assert client.post(PATH, content=BODY, headers=headers).status_code == 401
    big = b"x" * (MAX_BODY + 1)
    assert client.post(PATH, content=big, headers=world.headers(body=big)).status_code == 413
    assert ran == []


def test_the_route_refuses_when_the_service_cannot_be_had(world):
    world.register()

    def broken() -> NotifyService:
        raise OSError

    app = FastAPI()
    add_device_actions(app, broken)
    assert TestClient(app).post(PATH, content=BODY, headers=world.headers()).status_code == 503


def test_without_system_notify_the_port_has_no_action():
    assert Notifications().device_action("reply", {}, b"")[0] == 404
    assert Notifications().has_device_action("reply") is False


def test_the_parent_is_the_paired_device_the_call_authenticated_as(tmp_path):
    from heinzel.kernel import CurrentUser
    from heinzel.kernel._identity import CallIdentity

    user = CurrentUser(tmp_path / "user")

    class Kernel:
        def resolve(self, _: object) -> CurrentUser:
            return user

    kernel = Kernel()
    assert paired_device(kernel) is None, "no identity: no parent"  # type: ignore[arg-type]
    owner = user.owner()
    with user.using(CallIdentity(owner, "web-device", "ab12cd34", "hz-web")):
        assert paired_device(kernel) == "ab12cd34"  # type: ignore[arg-type]
    with user.using(CallIdentity(owner, "web-session", "session", "hz-web")):
        assert paired_device(kernel) is None  # type: ignore[arg-type]


def test_a_parent_counts_only_while_paired_current_and_paired_before_the_key(world):
    since = world.clock.now
    assert world.paired.still_paired(world.parent.id, since)
    assert not world.paired.still_paired(world.parent.id, since - timedelta(seconds=1))
    assert not world.paired.still_paired("00000000", since)
    world.clock.now += timedelta(days=31)
    assert not world.paired.still_paired(world.parent.id, since)


# Review findings (ADR 0181): a damaged store, one device's share, another device's key, the minors


@pytest.mark.parametrize("damage", ["json", "shape", "unreadable"])
def test_a_damaged_nonce_store_refuses_and_is_never_rewritten(world, damage):
    world.register()
    headers = world.headers()
    world.verify(headers)
    store = world.check.nonces.path
    if damage == "json":
        store.write_text("{not json", encoding="utf-8")
    elif damage == "shape":
        store.write_text('{"a": "1"}', encoding="utf-8")
    else:
        store.chmod(0)
    before = store.stat()
    assert _refused(world, headers).status == 503, "a replay is never accepted because the store forgot"
    assert _refused(world, world.headers()).status == 503
    after = store.stat()
    assert (after.st_mtime_ns, after.st_size, after.st_ino) == (before.st_mtime_ns, before.st_size, before.st_ino)
    store.chmod(0o600)


def test_one_device_cannot_take_the_whole_nonce_store(world):
    world.register()
    store = world.check.nonces
    for index in range(MAX_NONCES_PER_DEVICE):
        store.claim(DEVICE, f"{index:022d}", world.clock.stamp, world.clock.now)
    assert _refused(world, world.headers()).status == 429
    store.claim("1f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f", "A" * 22, world.clock.stamp, world.clock.now)


def test_another_paired_device_cannot_take_a_devices_action_key(world):
    world.register()
    mine = world.action_key
    other, _ = world.paired.pair("another browser")
    world.service.actions.parent = lambda: other.id
    world.key = ed25519.Ed25519PrivateKey.generate()
    with pytest.raises(HeinzelError, match="Another paired device"):
        world.register()
    with pytest.raises(HeinzelError, match="Another paired device"):
        world.register((), action_key=None)
    assert world.stored().action_key == mine
    world.paired.revoke(world.parent.id)  # the old parent is gone: the device may be registered anew
    world.register()
    assert world.stored().parent == other.id


def test_without_the_web_heads_word_no_key_is_replaced_or_accepted(world):
    world.register()
    world.service.actions.paired = None
    world.service.actions.parent = lambda: "ffffffff"
    with pytest.raises(HeinzelError, match="Another paired device"):
        world.register()
    assert world.service.device_action("reply", world.headers(), BODY)[0] == 503, "the service's own reply too"
    world.service.actions.actions = {"reply": DeviceAction("notice.reply", lambda *_: (200, {}))}
    assert world.service.device_action("reply", world.headers(), BODY)[0] == 503


def test_a_paired_store_that_cannot_be_read_refuses_and_keeps_the_key(world):
    world.register()
    world.paired.path.write_text("damaged", encoding="utf-8")
    assert _refused(world, world.headers()).status == 503
    assert world.stored().action_key == world.action_key, "kept: the parent may well still be paired"


def test_while_dark_the_route_reads_nothing_and_answers_404(world):
    world.register()
    client, ran = _app(world, feature=False)
    big = b"x" * (MAX_BODY + 1)
    assert client.post(PATH + "?x=1", content=big, headers=world.headers()).status_code == 404
    repeated = [*world.headers().items(), ("heinzel-nonce", "C" * 22)]
    assert client.post(PATH, content=BODY, headers=repeated).status_code == 404
    assert ran == []


def test_refusals_are_logged_at_most_once_a_minute_each(world, monkeypatch):
    from heinzel.modules.system.notify import _device_action

    logged: list[dict[str, object]] = []
    monkeypatch.setattr(_device_action, "log_event", lambda *_, **values: logged.append(values))
    monkeypatch.setattr(_device_action, "_WARNINGS", _device_action._Warnings())
    world.register()
    world.key = ed25519.Ed25519PrivateKey.generate()
    for _ in range(5):
        _refused(world, world.headers())
    assert [entry["problem"] for entry in logged] == ["signature"]


def test_only_the_web_heads_audience_names_a_parent(tmp_path):
    from heinzel.kernel import CurrentUser
    from heinzel.kernel._identity import CallIdentity

    user = CurrentUser(tmp_path / "user")

    class Kernel:
        def resolve(self, _: object) -> CurrentUser:
            return user

    with user.using(CallIdentity(user.owner(), "web-device", "ab12cd34", "elsewhere")):
        assert paired_device(Kernel()) is None  # type: ignore[arg-type]


def test_an_action_of_a_place_learns_the_pairing_behind_a_device_and_apps_are_woken_without_a_word(world, monkeypatch):
    world.register(("attention",))
    assert world.service.action_parent(world.stored().device) == world.parent.id
    assert world.service.action_parent("ab" * 16) is None
    woken = []
    monkeypatch.setattr(world.service.pusher, "wake_phones", lambda now: woken.append(now) or 1)
    assert world.service.wake_apps() == 1
    monkeypatch.setattr(world.service.pusher, "wake_phones", lambda now: 1 / 0)
    assert world.service.wake_apps() == 0
    assert (Notifications().action_parent("x"), Notifications().wake_apps(), len(woken)) == (None, 0, 1)


# Named places (ADR 0264)

PLACE_PATH = "/api/_web/device-action/place"


def _tells(world, answer: dict | None = None) -> int:
    """What the action `place` answers to this device; `answer` as the head gives it."""
    said = {"places": [{"id": "place-1"}]} if answer is None else answer
    world.service.actions.add("place", "place", lambda device, body: (200, said), lambda: world.switch)
    return world.service.actions.run("place", world.headers(path=PLACE_PATH), BODY)[0]


def _with_places(world, *, named: bool = True) -> None:
    world.switch = True
    world.service.actions.named = lambda: named
    world.service.actions.add("place", "place", lambda device, body: (200, {}), lambda: world.switch)


def _register(world, *, places: bool | None, scopes: tuple[str, ...] = ()) -> None:
    world.service.push_register(
        action_key=world.action_key,
        action_scopes=scopes,
        places=places,
        device=DEVICE,
        name="iPhone",
        platform="ios",
    )


def test_a_key_for_places_alone_is_kept_so_that_an_older_hz_can_read_it(world):
    _with_places(world)
    _register(world, places=True)
    kept = world.stored()
    assert (kept.places, kept.action_scopes) == (True, [])
    assert _tells(world) == 200
    refused = _refused(world, world.headers(), scope="attention")
    assert (refused.status, refused.reason) == (403, "scope")


def test_a_record_of_an_older_hz_still_tells_and_is_still_kept_up(world):
    _with_places(world)
    world.service.actions.add("attention", "attention", lambda device, body: (200, {}), lambda: True)
    _register(world, places=None, scopes=("attention",))
    ledger = world.service.pusher.ledger
    with ledger.locked() as state:
        written = json.loads(state["devices"][DEVICE])
        del written["places"]
        state["devices"][DEVICE] = json.dumps(written)
    world.clock.now += timedelta(hours=2)
    assert _tells(world) == 200
    assert world.stored().action_used == world.clock.now


def test_a_place_list_that_cannot_be_read_gives_nothing_and_takes_nothing(world):
    def damaged() -> bool:
        msg = "damaged"
        raise HeinzelError(msg)

    _with_places(world)
    _register(world, places=True)
    world.service.actions.named = damaged
    _register(world, places=True)
    assert _tells(world, {"places": []}) == 200
    assert world.stored().places is True
    world.service.actions.add("attention", "attention", lambda device, body: (200, {}), lambda: True)
    _register(world, places=False, scopes=("attention",))
    _register(world, places=True, scopes=("attention",))
    assert world.stored().places is False


def test_another_paired_device_ends_no_scope_of_this_one(world):
    _with_places(world)
    _register(world, places=True)
    other, _ = world.paired.pair("another")
    world.service.actions.parent = lambda: other.id
    with pytest.raises(HeinzelError):
        _register(world, places=False)
    assert world.stored().places is True
