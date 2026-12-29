"""Notices also as pushes (ADR 0176): opt-in, end-to-end encrypted per device, same policy, shown once, dark."""

import base64
import hashlib
import importlib
import json
import stat
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Self
from zoneinfo import ZoneInfo

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from heinzel import Config, Delivery, HeinzelError, NoticeKind, Settings
from heinzel.modules.system.notify import NotifyService, NotifySettings, _push_seal
from heinzel.modules.system.notify._device_action import PREFIX
from heinzel.modules.system.notify._device_action import signed_headers as action_headers
from heinzel.modules.system.notify._native import Native
from heinzel.modules.system.notify._push import (
    COUNTDOWN_PER_HOUR,
    FEATURE,
    Pusher,
    RelayAnswer,
    b64,
    key_hint,
    open_sealed,
    signed_headers,
)
from heinzel.modules.system.notify._push_payload import MAX_PAYLOAD
from heinzel.services.core._attention import CountdownAlert

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")
ORG = {"working_hours": "09-18", "timezone": "Europe/Berlin"}
TOKEN = "ab" * 32
MAC = "1a2b3c4d-1d2b-4c3a-9e8f-7a6b5c4d3e2f"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 10, 21, 12, 0, tzinfo=BERLIN)

    def __call__(self) -> datetime:
        return self.now


class FakeRelay:
    """The relay as hz sees it: routes put and deleted, pushes sent, and the answer it gives."""

    def __init__(self) -> None:
        self.routes: dict[str, dict[str, str]] = {}
        self.deleted: list[str] = []
        self.pushes: list[dict[str, str | None]] = []
        self.answer = RelayAnswer.SENT

    def put_route(self, route: str, token: str, environment: str, topic: str) -> RelayAnswer:
        self.routes[route] = {"token": token, "environment": environment, "topic": topic}
        return RelayAnswer.SENT

    def delete_route(self, route: str) -> RelayAnswer:
        self.deleted.append(route)
        self.routes.pop(route, None)
        return RelayAnswer.SENT

    def push(
        self, route: str, ciphertext: str, collapse: str | None, kind: str, hint: str | None = None
    ) -> RelayAnswer:
        self.pushes.append({"route": route, "ciphertext": ciphertext, "collapse": collapse, "kind": kind, "hint": hint})
        return self.answer


class Device:
    def __init__(self, device: str = "0f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f", platform: str = "ios") -> None:
        self.device = device
        self.platform = platform
        self.key = x25519.X25519PrivateKey.generate()

    @property
    def public(self) -> str:
        raw = self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    def open(self, ciphertext: str) -> dict[str, object]:
        return json.loads(open_sealed(self.key, self.device, ciphertext))


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def relay() -> FakeRelay:
    return FakeRelay()


@pytest.fixture
def make(settings, clock, relay):
    def build(*, feature: bool = True, **values: object) -> NotifyService:
        kernel = settings.model_copy(update={"features": frozenset({FEATURE})}) if feature else settings
        service = NotifyService(
            kernel,
            NotifySettings.model_validate({"push": True, **values}),
            ORG,
            clock=clock,
            notifier=Native(None, None, detail="none"),
            ui_url=lambda route: f"http://127.0.0.1:8737{route}",
        )
        service.pusher.relay = lambda: relay
        service.push_in_background = False
        return service

    return build


def _register(service: NotifyService, device: Device, token: str = TOKEN):
    return service.push_register(
        device=device.device,
        name="Test iPhone",
        platform=device.platform,
        environment="production",
        topic="team.example.app",
        token=token,
        public_key=device.public,
    )


def _emit(service: NotifyService, kind: NoticeKind = NoticeKind.DRAFT, key: str = "draft:1", **values: object):
    return service.emit(
        kind,
        "Draft ready: Weekly",
        "Read it.",
        route=values.pop("route", "/contracts/me%3Aweekly"),
        command="hz heinzel drafts --latest",
        key=key,
        **values,
    )


def test_dark_without_the_feature_nothing_registers_or_pushes(make, relay):
    service = make(feature=False)
    with pytest.raises(HeinzelError, match=FEATURE):
        _register(service, Device())
    assert service.push_status().feature is False
    _emit(service)
    assert service.post_push() == 0
    assert relay.pushes == []
    assert relay.routes == {}


def test_off_by_default(settings):
    assert NotifySettings().push is False
    assert all(getattr(NotifySettings(), f"push_{kind.value}") for kind in NoticeKind if kind is not NoticeKind.TEST)


def test_a_registered_device_gets_the_notice_encrypted_for_it_alone(make, relay, clock):
    service = make()
    phone = Device()
    status = _register(service, phone)
    assert [d.name for d in status.devices] == ["Test iPhone"]
    route = next(iter(relay.routes))
    assert relay.routes[route] == {"token": TOKEN, "environment": "production", "topic": "team.example.app"}
    notice = _emit(service)
    assert notice is not None
    assert service.post_push() == 1
    [sent] = relay.pushes
    assert sent["route"] == route
    assert sent["kind"] == "alert"
    ciphertext = str(sent["ciphertext"])
    for clear in ("Draft ready", "Weekly", "Read it", notice.id, "draft", "/contracts"):
        assert clear not in ciphertext
        assert clear not in str(sent["collapse"])
    payload = phone.open(ciphertext)
    assert payload == {
        "v": 1,
        "type": "notice",
        "at": int(clock.now.timestamp()),
        "id": notice.id,
        "kind": "draft",
        "title": "Draft ready: Weekly",
        "body": "Read it.",
        "route": f"/contracts/me%3Aweekly?event={notice.id}",
        "heinzel": None,
        "actions": ["decide"],
    }
    other = Device(device="1f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f")
    with pytest.raises(Exception):  # noqa: B017, PT011 - any failure to open: the key or the device id differs
        other.open(ciphertext)
    assert service.post_push() == 0, "never twice"


def test_the_listing_never_shows_a_token_or_key(make):
    service = make()
    phone = Device()
    status = _register(service, phone)
    text = status.model_dump_json()
    assert TOKEN not in text
    assert phone.public not in text


def test_a_heinzel_chat_notice_offers_reply_and_names_its_heinzel(make, relay):
    from heinzel import NoticeHelper

    service = make()
    phone = Device()
    _register(service, phone)
    _emit(
        service,
        NoticeKind.HEINZEL,
        key="heinzel:1",
        route="/heinzel?chat=s-123",
        helper=NoticeHelper(name="Ada", reason="check-in"),
    )
    service.post_push()
    payload = phone.open(str(relay.pushes[0]["ciphertext"]))
    assert payload["actions"] == ["reply"]
    assert payload["heinzel"] == "Ada"


def test_a_switched_off_kind_and_a_watched_notice_are_not_pushed(make, relay):
    service = make(push_draft=False)
    _register(service, Device())
    _emit(service)
    assert service.post_push() == 0
    service = make()
    _register(service, Device())
    service.watched()
    _emit(service, key="draft:2")
    assert service.post_push() == 0, "the open web app shows it"
    assert relay.pushes == []


def test_quiet_mode_and_push_off_send_nothing(make, relay):
    service = make(quiet=True)
    _register(service, Device())
    _emit(service)
    assert service.post_push() == 0
    service = make(push=False)
    _register(service, Device())
    _emit(service, key="draft:2")
    assert service.post_push() == 0
    assert relay.pushes == []


def test_a_push_names_the_sound_its_person_asked_for_and_quiet_mode_sends_none(make, relay):
    """The relay's push has no sound, so the phone makes one only where the sealed notice says so."""
    service, phone = make(), Device()
    _register(service, phone)

    def tell(key: str, *, with_sound: bool) -> None:
        service.emit_once(NoticeKind.HEINZEL, "Tea", "", route="/", command="hz", key=key, with_sound=with_sound)

    tell("tea", with_sound=True)
    tell("coffee", with_sound=False)
    assert service.post_push() == 2
    pushed = [phone.open(str(each["ciphertext"])) for each in relay.pushes]
    assert sorted(str(each.get("sound", "none")) for each in pushed) == ["True", "none"]
    tell("milk", with_sound=True)
    service.settings = service.settings.model_copy(update={"quiet": True})
    assert service.post_push() == 0


def test_shown_in_the_web_app_clears_it_on_every_device(make, relay):
    service = make()
    phone, pad = Device(), Device(device="2f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f")
    _register(service, phone)
    _register(service, pad, token="cd" * 32)
    notice = _emit(service)
    assert notice is not None
    assert service.post_push() == 2
    service.deliver([notice.id], Delivery.WEB)
    assert service.post_push() == 0
    clears = [push for push in relay.pushes if push["kind"] == "background"]
    assert len(clears) == 2
    assert {phone.open(str(clears[0]["ciphertext"]))["type"]} | {pad.open(str(clears[1]["ciphertext"]))["type"]} == {
        "clear"
    }
    assert phone.open(str(clears[0]["ciphertext"]))["ids"] == [notice.id]
    service.post_push()
    assert len([push for push in relay.pushes if push["kind"] == "background"]) == 2, "cleared once"


@contextmanager
def files_being_replaced() -> Iterator[None]:
    """A process that has not pushed yet, while an update swaps the cipher's files: importing it fails."""
    name = "cryptography.hazmat.primitives.hpke"
    importlib.import_module(name)  # else there is nothing to take away in a process that has not pushed yet
    _push_seal._suite.cache_clear()
    with pytest.MonkeyPatch.context() as patch:
        patch.delattr(name)
        patch.setitem(sys.modules, name, None)
        with pytest.raises(ImportError):
            _push_seal.load_cipher()
        yield
    _push_seal._suite.cache_clear()


def test_a_notice_due_while_an_update_replaces_the_cipher_is_pushed_afterwards(make, relay):
    service, phone = make(), Device()
    _register(service, phone)
    notice = _emit(service)
    assert notice is not None
    with files_being_replaced():
        assert service.post_push() == 0
        assert relay.pushes == []
    assert service.post_push() == 1
    assert phone.open(str(relay.pushes[0]["ciphertext"]))["id"] == notice.id
    assert service.post_push() == 0, "pushed once"


@pytest.mark.parametrize("how", ["shown in the web app", "acted on a device"])
def test_a_clear_due_while_an_update_replaces_the_cipher_is_sent_afterwards(make, relay, clock, how):
    service, phone = make(), Device()
    _register(service, phone)
    notice = _emit(service)
    assert notice is not None
    assert service.post_push() == 1
    if how == "shown in the web app":
        service.deliver([notice.id], Delivery.WEB)
        clear = service.post_push
    else:

        def clear() -> int:
            return service.pusher.clear_acted(notice.id, MAC, clock())

    with files_being_replaced():
        clear()
        assert len(relay.pushes) == 1
    clear()
    clear()
    assert [phone.open(str(push["ciphertext"]))["type"] for push in relay.pushes] == ["notice", "clear"]


def test_a_countdown_step_an_update_held_up_is_not_counted_as_sent(make, relay):
    service = make()
    _register(service, Device())
    with files_being_replaced():
        assert service.push_countdown(countdown_alert()) == 0
    assert service.push_countdown(countdown_alert()) == 1


def test_making_the_install_key_loads_all_a_push_needs(tmp_path):
    with files_being_replaced(), pytest.raises(ImportError):
        Pusher(tmp_path).install_key()
    Pusher(tmp_path).install_key()
    assert _push_seal._suite.cache_info().currsize == 1


def test_a_mac_gets_a_background_push_and_the_daemon_does_not_pop_it_up_again(make, relay):
    service = make()
    mac = Device(platform="macos")
    _register(service, mac)
    notice = _emit(service)
    assert notice is not None
    service.post_push()
    assert relay.pushes[0]["kind"] == "background"
    assert mac.open(str(relay.pushes[0]["ciphertext"]))["type"] == "notice"
    [stored] = [n for n in service.recent() if n.id == notice.id]
    assert stored.delivered_by is Delivery.DAEMON


def test_a_gone_device_is_dropped(make, relay):
    service = make()
    _register(service, Device())
    relay.answer = RelayAnswer.GONE
    _emit(service)
    service.post_push()
    assert service.push_status().devices == []


def test_rotation_keeps_one_device_and_its_route(make, relay):
    service = make()
    phone = Device()
    _register(service, phone)
    route = next(iter(relay.routes))
    status = _register(service, phone, token="cd" * 32)
    assert len(status.devices) == 1
    assert relay.routes == {route: {"token": "cd" * 32, "environment": "production", "topic": "team.example.app"}}


def test_unregister_deletes_the_route(make, relay):
    service = make()
    phone = Device()
    _register(service, phone)
    route = next(iter(relay.routes))
    status = service.push_unregister(phone.device)
    assert status.devices == []
    assert relay.deleted == [route]


def test_invalid_registrations_are_refused(make):
    service = make()
    phone = Device()
    for bad in ({"token": "nothex"}, {"public_key": "short"}, {"platform": "android"}, {"environment": "beta"}):
        values = {
            "device": phone.device,
            "name": "x",
            "platform": "ios",
            "environment": "production",
            "topic": "team.example.app",
            "token": TOKEN,
            "public_key": phone.public,
        } | bad
        with pytest.raises(HeinzelError):
            service.push_register(**values)


def test_a_long_body_is_cut_to_fit_the_payload(make, relay):
    service = make()
    phone = Device()
    _register(service, phone)
    service.emit(NoticeKind.DRAFT, "T", "ü" * 5000, route="/r", command="hz", key="long")
    service.post_push()
    ciphertext = str(relay.pushes[0]["ciphertext"])
    payload = phone.open(ciphertext)
    assert len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()) <= MAX_PAYLOAD
    assert str(payload["body"]).startswith("üüü")
    assert str(payload["body"]).endswith("…")


def test_the_push_state_is_private(make, settings):
    service = make()
    _register(service, Device())
    directory = settings.state_dir / "notify" / "push"
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    for path in directory.iterdir():
        if path.is_file():
            assert stat.S_IMODE(path.stat().st_mode) == 0o600, path.name


def test_requests_to_the_relay_are_signed_over_method_path_time_and_body(tmp_path):
    pusher = Pusher(tmp_path)
    body = b'{"a":1}'
    headers = signed_headers(pusher.install_key(), "PUT", "/v1/routes/r", body, 1_000_000)
    assert headers["Heinzel-Timestamp"] == "1000000"
    public = pusher.install_key().public_key()
    signature = base64.urlsafe_b64decode(headers["Heinzel-Signature"] + "==")
    import hashlib

    text = f"heinzel-push-v1\nPUT\n/v1/routes/r\n1000000\n{hashlib.sha256(body).hexdigest()}".encode()
    public.verify(signature, text)  # raises when it doesn't match the relay's signed text
    assert Pusher(tmp_path).install_key().public_key().public_bytes_raw() == public.public_bytes_raw(), "kept"


def test_a_projects_file_cannot_switch_push_on(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    (project / "hz.toml").write_text("[system.notify]\npush = true\n", encoding="utf-8")
    monkeypatch.chdir(project)
    assert Config.load(project).settings(NotifySettings, "system.notify").push is False
    assert "push" in NotifySettings.ignored_in_project
    assert isinstance(Settings, type)


class FakeResponse:
    def __init__(self, status: int) -> None:
        self.status = status

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return None


def test_the_http_relay_enrols_once_then_signs_each_request(tmp_path, monkeypatch):
    import urllib.error
    import urllib.request

    calls: list[tuple[str, str, dict[str, str]]] = []
    answers = [200, 200, 410, 429, 500]

    def urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        calls.append((request.get_method(), request.full_url, dict(request.header_items())))
        status = answers.pop(0)
        if status != 200:
            raise urllib.error.HTTPError(request.full_url, status, "no", {}, None)  # type: ignore[arg-type]
        return FakeResponse(status)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    pusher = Pusher(tmp_path, relay_url="https://relay.example.test")
    relay = pusher.relay()
    assert relay.put_route("r" * 16, TOKEN, "production", "team.example.app") is RelayAnswer.SENT
    assert [c[:2] for c in calls] == [
        ("POST", "https://relay.example.test/v1/installs"),
        ("PUT", f"https://relay.example.test/v1/routes/{'r' * 16}"),
    ]
    assert relay.push("r" * 16, "c", "collapse", "alert") is RelayAnswer.GONE
    assert relay.delete_route("r" * 16) is RelayAnswer.LIMITED
    assert relay.push("r" * 16, "c", None, "alert") is RelayAnswer.FAILED
    assert len(calls) == 5, "enrolled once"
    assert all("Heinzel-signature" in headers for _, _, headers in calls)


def test_an_unreachable_relay_fails_without_raising(tmp_path, monkeypatch):
    import urllib.error
    import urllib.request

    def urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        reason = "offline"
        raise urllib.error.URLError(reason)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert Pusher(tmp_path).relay().push("r" * 16, "c", None, "alert") is RelayAnswer.FAILED


def test_a_relay_that_refuses_a_registration_says_so(make, relay):
    service = make()
    relay.put_route = lambda *_: RelayAnswer.LIMITED  # type: ignore[method-assign]
    with pytest.raises(HeinzelError, match="limited"):
        _register(service, Device())
    assert service.push_status().devices == []


def test_a_failing_relay_never_costs_the_notice(make, relay):
    service = make()
    _register(service, Device())

    def broken(*_: object) -> RelayAnswer:
        raise OSError

    relay.push = broken  # type: ignore[method-assign]
    notice = _emit(service)
    assert service.post_push() == 0
    assert [n.id for n in service.recent()] == [notice.id] if notice else False


def test_the_status_says_what_to_do_next(make):
    service = make(push=False)
    assert "switch it on" in service.push_status().detail
    service = make()
    assert "No device is registered" in service.push_status().detail
    _register(service, Device())
    assert service.push_status().detail == "Notices are pushed to 1 device."
    assert service.push_status().kinds["draft"] is True


FIXTURE = Path(__file__).resolve().parents[3] / "apple" / "tests" / "fixtures" / "push-sealed.json"


def test_the_shared_fixture_opens_here_as_the_apps_open_it():
    """The Swift test opens the same fixture with CryptoKit: one suite, one `info`, one layout across both."""
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    key = x25519.X25519PrivateKey.from_private_bytes(hashlib.sha256(fixture["label"].encode()).digest())
    assert b64(key.public_key().public_bytes_raw()) == fixture["public_key"]
    assert key_hint(fixture["public_key"]) == fixture["hint"]
    assert json.loads(open_sealed(key, fixture["device"], fixture["sealed"])) == fixture["payload"]


def test_a_sandbox_build_is_told_it_cannot_receive_pushes(make, relay):
    """The APNs key is Production-only: Debug and development builds use the sandbox (ADR 0176)."""
    service = make()
    phone = Device()
    with pytest.raises(HeinzelError, match="TestFlight"):
        service.push_register(
            device=phone.device,
            name="Debug iPhone",
            platform="ios",
            environment="sandbox",
            topic="team.example.app",
            token=TOKEN,
            public_key=phone.public,
        )
    assert relay.routes == {}


def test_each_push_names_the_device_key_that_opens_it(make, relay):
    service = make()
    phone = Device()
    _register(service, phone)
    _emit(service)
    service.post_push()
    assert relay.pushes[0]["hint"] == key_hint(phone.public)
    assert relay.pushes[0]["hint"] != phone.public


def test_every_relay_request_carries_a_fresh_nonce_so_none_is_a_replay(tmp_path, monkeypatch):
    import urllib.request

    bodies: list[bytes] = []

    def urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        bodies.append(request.data or b"")
        return FakeResponse(200)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    relay = Pusher(tmp_path, relay_url="https://relay.example.test").relay()
    relay.delete_route("r" * 16)
    relay.delete_route("r" * 16)
    nonces = [json.loads(body)["nonce"] for body in bodies]
    assert len(nonces) == 3, "enrolment and two deletes"
    assert len(set(nonces)) == 3


def test_a_damaged_install_key_is_replaced_and_enrolled_again(tmp_path):
    pusher = Pusher(tmp_path)
    pusher.install_key()
    pusher._enrol()
    (tmp_path / "install.key").write_bytes(b"short")
    key = pusher.install_key()
    assert len(key.private_bytes_raw()) == 32
    assert not pusher._enrolled()
    assert Pusher(tmp_path).install_key().private_bytes_raw() == key.private_bytes_raw()


def _http_calls(monkeypatch) -> list[tuple[str, str]]:
    """Every request that would leave the machine; each is answered 200."""
    import urllib.request

    calls: list[tuple[str, str]] = []

    def urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        calls.append((request.get_method(), request.full_url.removeprefix("https://push.heinzel.team")))
        return FakeResponse(200)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return calls


def _switch(service: NotifyService, *, on: bool) -> None:
    service.settings = service.settings.model_copy(update={"push": on})


def _real_relay(make, **values: object) -> NotifyService:
    """A service over the real HTTP relay client."""
    service = make(**values)
    on = service.pusher.on
    service.pusher = Pusher(service.pusher.directory)
    service.pusher.on = on
    service.actions.pusher = service.pusher
    return service


def test_while_off_nothing_at_all_goes_to_the_relay(make, monkeypatch):
    calls = _http_calls(monkeypatch)
    service = _real_relay(make, push=False)
    phone = Device()
    assert [d.name for d in _register(service, phone).devices] == ["Test iPhone"]
    _register(service, phone, token="cd" * 32)
    notice = _emit(service)
    assert service.post_push() == 0
    assert notice is not None
    service.deliver([notice.id], Delivery.WEB)
    assert service.post_push() == 0
    service.push_status()
    service.push_unregister(phone.device)
    assert calls == []


def test_an_action_key_registered_while_off_works_and_its_route_follows_the_switch(make, monkeypatch):
    calls = _http_calls(monkeypatch)
    service = _real_relay(make, push=False)
    service.actions.parent = lambda: "paired-app"
    service.trust_paired(lambda device, _since: device == "paired-app")
    phone = Device()
    action_key = b64(ed25519.Ed25519PrivateKey.generate().public_key().public_bytes_raw())
    service.push_register(
        action_key=action_key,
        action_scopes=["notice.reply"],
        device=phone.device,
        name="Test iPhone",
        platform="ios",
        environment="production",
        topic="team.example.app",
        token=TOKEN,
        public_key=phone.public,
    )
    stored = service.pusher.action_device(phone.device)
    assert stored is not None
    assert (stored.action_key, stored.action_scopes) == (action_key, ["notice.reply"])
    service.post_push()
    assert calls == []

    _switch(service, on=True)
    service.post_push()  # no new registration from the app
    route = f"/v1/routes/{stored.route}"
    assert calls == [("POST", "/v1/installs"), ("PUT", route)]
    service.post_push()
    assert len(calls) == 2, "registered once"

    _switch(service, on=False)
    service.post_push()
    assert calls[2:] == [("DELETE", route)]
    _emit(service)
    service.post_push()
    assert len(calls) == 3
    assert service.pusher.action_device(phone.device) is not None


@pytest.mark.parametrize("feature", [True, False], ids=["push_notices", "countdown_alone"])
def test_countdown_buttons_work_with_the_relay_off(make, monkeypatch, clock, feature):
    calls = _http_calls(monkeypatch)
    service = _real_relay(make, feature=feature, push=False)
    service.actions.parent = lambda: "paired-app"
    service.trust_paired(lambda _device, _since: True)
    pressed: list[str] = []
    service.add_device_action(
        "countdown", "attention", lambda name, _: (pressed.append(name), (200, {}))[1], lambda: True
    )
    phone = Device()
    key = ed25519.Ed25519PrivateKey.generate()
    service.push_register(
        action_key=b64(key.public_key().public_bytes_raw()),
        action_scopes=["attention"],
        device=phone.device,
        name="Test iPhone",
        platform="ios",
        environment="production",
        topic="team.example.app",
        token=TOKEN,
        public_key=phone.public,
    )
    stored = service.pusher.action_device(phone.device)
    assert stored is not None
    assert stored.action_scopes == ["attention"]
    signed = action_headers(
        key, phone.device, "POST", PREFIX + "countdown", b"{}", int(clock.now.timestamp()), "n" * 22
    )
    status, _ = service.device_action("countdown", {k.lower(): v for k, v in signed.items()}, b"{}")
    assert (status, pressed) == (200, [phone.device])
    service.post_push()
    service.push_status()
    assert calls == []


def test_an_existing_installs_routes_are_removed_once_while_push_is_off(make, monkeypatch):
    service = _real_relay(make)
    calls = _http_calls(monkeypatch)
    _register(service, Device())
    with service.pusher.ledger.locked() as state:  # as hz before the switch left it: enrolled, no list of routes
        state["routes"].clear()
        del state["install"]["tracked"]
    route = f"/v1/routes/{service.pusher.devices()[0].route}"
    calls.clear()
    _switch(service, on=False)
    service.post_push()
    service.post_push()
    assert calls == [("DELETE", route)]


def test_a_removal_the_relay_did_not_take_is_tried_again(make, relay):
    service = make()
    _register(service, Device())
    route = next(iter(relay.routes))
    delete = relay.delete_route
    relay.delete_route = lambda _: RelayAnswer.FAILED  # type: ignore[method-assign]
    _switch(service, on=False)
    service.post_push()
    relay.delete_route = delete  # type: ignore[method-assign]
    service.post_push()
    assert relay.deleted == [route]


def test_a_token_rotated_while_off_is_the_one_registered_when_switched_on(make, relay):
    service = make(push=False)
    phone = Device()
    _register(service, phone)
    _register(service, phone, token="cd" * 32)
    _switch(service, on=True)
    service.post_push()
    assert [route["token"] for route in relay.routes.values()] == ["cd" * 32]


def test_push_is_never_used_without_the_preview_feature(make, relay):
    service = make(feature=False)
    assert service.pusher.on() is False


def test_a_removed_device_cannot_register_until_allowed_again(make, relay):
    service = make()
    phone = Device()
    _register(service, phone)
    status = service.push_unregister(phone.device)
    assert status.devices == []
    assert [(d.device, d.name) for d in status.removed] == [(phone.device, "Test iPhone")]
    with pytest.raises(HeinzelError, match="Allow again"):
        _register(service, phone, token="cd" * 32)  # the app's next launch
    assert relay.routes == {}
    assert service.pusher.devices() == []
    service.pusher.allow(phone.device)
    assert service.push_status().removed == []
    assert relay.routes == {}, "allowing sends nothing by itself"
    _register(service, phone)
    assert len(relay.routes) == 1


@pytest.mark.parametrize(
    "entry", [{"name": "Old iPhone", "platform": "ios", "why": {"by": "me"}}, ["me"], {"v": 2}, "v3|me"]
)
def test_a_device_removed_with_a_newer_hz_stays_out_until_allowed_here(make, relay, entry):
    """After a step back its entry can't be read; left out of the refusals, the device would get pushes again."""
    service = make()
    phone, other = Device(), Device("1a2b3c4d-1d2b-4c3a-9e8f-7a6b5c4d3e2f")
    _register(service, other)
    path = service.pusher.ledger.path
    data = json.loads(path.read_text(encoding="utf-8"))
    data["removed"][phone.device] = entry
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(HeinzelError, match="Allow again"):
        _register(service, phone, token="cd" * 32)
    assert len(relay.routes) == 1  # not even the relay is asked
    assert [device.device for device in service.pusher.devices()] == [other.device]
    assert [device.device for device in service.push_status().removed] == [phone.device]  # so that it can be allowed
    assert json.loads(path.read_text(encoding="utf-8"))["removed"] == {phone.device: entry}  # word for word
    service.pusher.allow(phone.device)
    assert json.loads(path.read_text(encoding="utf-8"))["removed"] == {}
    _register(service, phone)
    assert {device.device for device in service.pusher.devices()} == {phone.device, other.device}
    assert len(relay.routes) == 2


def test_a_removed_device_is_refused_while_push_is_off_and_gets_no_action_key(make, relay):
    service = make(push=False)
    service.actions.parent = lambda: "paired-app"
    phone = Device()
    _register(service, phone)
    service.push_unregister(phone.device)
    with pytest.raises(HeinzelError, match="Allow again"):
        service.push_register(
            action_key=b64(ed25519.Ed25519PrivateKey.generate().public_key().public_bytes_raw()),
            action_scopes=["notice.reply"],
            device=phone.device,
            name="Test iPhone",
            platform="ios",
            environment="production",
            topic="team.example.app",
            token=TOKEN,
            public_key=phone.public,
        )
    assert service.pusher.action_device(phone.device) is None


def test_a_device_that_switched_itself_off_is_not_listed_as_removed(make, relay):
    service = make()
    phone = Device()
    _register(service, phone)
    assert service.push_unregister(phone.device, own=True).removed == []
    _register(service, phone)
    assert len(service.push_status().devices) == 1


# The meeting countdown's steps ------------------------------------------------------------------------------------


def countdown_alert(offset: int = 0, name: str = "a1b2c3d4e5f60718", due: int = 1_796_637_600) -> CountdownAlert:
    return CountdownAlert(object=name, offset=offset, due=due, title="Mina", body="Secret line", sound="tap")


def test_a_step_goes_once_to_iphones_only_and_is_readable_only_there(make, relay) -> None:
    service, phone = make(), Device()
    _register(service, phone)
    _register(service, Device(MAC, "macos"))

    assert (service.push_countdown(countdown_alert()), service.push_countdown(countdown_alert())) == (1, 0)

    (sent,) = relay.pushes
    assert sent["kind"] == "alert"
    wire = json.dumps(sent)
    assert not any(word in wire for word in ("Secret", "Mina", "a1b2c3d4e5f60718", "countdown"))
    opened = phone.open(str(sent["ciphertext"]))
    assert opened["body"] == "Secret line"
    assert opened["id"] == "countdown-a1b2c3d4e5f60718-0"
    assert opened["countdown"] == {"object": "a1b2c3d4e5f60718", "offset": 0, "due": 1_796_637_600, "sound": "tap"}
    assert service.recent() == []  # never a notice in the list


def test_the_steps_of_one_countdown_collapse_and_a_moved_target_alerts_again(make, relay) -> None:
    service = make()
    _register(service, Device())
    service.push_countdown(countdown_alert(-5))
    service.push_countdown(countdown_alert(-2))
    service.push_countdown(countdown_alert(-2, due=1_796_637_900))
    service.push_countdown(countdown_alert(-5, name="ffffffffffffffff"))
    first, second, third, other = (push["collapse"] for push in relay.pushes)
    assert first == second == third != other


def test_pushes_are_bounded_per_hour(make, relay) -> None:
    service = make()
    _register(service, Device())
    for number in range(COUNTDOWN_PER_HOUR + 5):
        service.push_countdown(countdown_alert(name=f"{number:016x}"))
    assert len(relay.pushes) == COUNTDOWN_PER_HOUR


@pytest.mark.parametrize(
    "off",
    [{"feature": False}, {"push": False}, {"quiet": True}, {"enabled": False}, {"push_calendar": False}],
)
def test_every_switch_stops_the_countdown_push(make, relay, off: dict[str, bool]) -> None:
    _register(make(), Device())
    relay.pushes.clear()
    service = make(**off)
    assert not service.countdown_push_ready()
    assert service.push_countdown(countdown_alert()) == 0
    assert relay.pushes == []


def test_without_an_iphone_nothing_is_ready(make) -> None:
    service = make()
    assert not service.countdown_push_ready()
    _register(service, Device(MAC, "macos"))
    assert not service.countdown_push_ready()


def test_steps_pushed_by_a_clock_that_was_ahead_go_again_at_their_time(make, relay, clock) -> None:
    service, true = make(), clock.now
    _register(service, Device())
    due = int((true + timedelta(hours=3)).timestamp())
    clock.now = true + timedelta(hours=3)
    assert service.countdown_push_ready()
    assert service.push_countdown(countdown_alert(due=due)) == 1
    for number in range(COUNTDOWN_PER_HOUR):
        service.push_countdown(countdown_alert(name=f"{number:016x}"))
    clock.now = true + timedelta(minutes=1)
    assert service.countdown_push_ready()  # asked at every look
    assert service.push_countdown(countdown_alert(name="ffffffffffffffff")) == 1, "the hour's limit is free again"
    clock.now = true + timedelta(hours=3)
    assert service.countdown_push_ready()
    assert [service.push_countdown(countdown_alert(due=due)) for _ in range(2)] == [1, 0]
