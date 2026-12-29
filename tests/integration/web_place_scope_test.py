"""Named places have a scope of their own on a device's action key, through the whole web head (ADR 0181, ADR 0264)."""

import json
import lzma
import secrets
import time

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519

from heinzel.modules.system.notify import _push
from heinzel.modules.system.notify._device_action import signed_headers
from heinzel.modules.system.notify._push import FEATURE, b64
from heinzel.modules.system.place._towns import Towns
from heinzel.spec._named_places import NamedPlaces
from heinzel.testing.transports import WebHarness
from tests.unit.modules.made_up_devices import TOWNS

pytestmark = pytest.mark.integration
TOKEN = "place-scope-test-session"
DEVICE = "0f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f"
SAID = {"v": 1, "own": "a1b2c3d4e5f6a7b8", "screen": "iphone-app", "zone": "Europe/Lisbon", "may": "always"}
OTHERS = ("attention", "reply", "decide", "share", "widget-press")


class Relay:
    def __init__(self, *_: object) -> None:
        pytest.fail("a key alone asks no relay")


class Phone:
    """One paired phone at a whole hz, with the switches of the person's environment."""

    def __init__(self, make_kernel, monkeypatch, tmp_path, *, countdown: bool = False, push: bool = False) -> None:
        self.env = monkeypatch
        self.switch("ATTENTION_COUNTDOWN", on=countdown)
        self.switch("HOME_AND_WORK", on=True)
        monkeypatch.setenv("HZ_FEATURES", FEATURE if push else "")
        self.kernel = make_kernel(builtins=True)
        self.places = self.kernel.resolve(NamedPlaces)
        towns = tmp_path / "towns.tsv.xz"
        towns.write_bytes(lzma.compress(TOWNS.encode()))
        monkeypatch.setattr(self.places, "towns", Towns(towns))
        self.client = WebHarness(self.kernel, token=TOKEN, port=8000).client()
        self.key = ed25519.Ed25519PrivateKey.generate()
        session = {"Authorization": f"Bearer {TOKEN}"}
        paired = self.client.post("/api/_web/device", headers=session, json={"name": "phone"}).json()
        self.bearer = {"Authorization": f"Bearer {paired['token']}"}

    def switch(self, name: str, *, on: bool) -> None:
        self.env.setenv(f"HZ_{name}", str(on).lower())

    def register(self, scopes=("attention",), **more: object) -> int:
        """As the page does it with what the app gives; `more`: what a newer page or a push adds."""
        said = {
            "device": DEVICE,
            "name": "iPhone",
            "platform": "ios",
            "action_key": b64(self.key.public_key().public_bytes_raw()),
            "action_scopes": list(scopes),
            **more,
        }
        return self.client.post("/api/system/notify/push-register", headers=self.bearer, json=said).status_code

    def act(self, action: str, body: object = SAID):
        path, sent = f"/api/_web/device-action/{action}", json.dumps(body).encode()
        signed = signed_headers(self.key, DEVICE, "POST", path, sent, int(time.time()), secrets.token_urlsafe(16))
        return self.client.post(path, content=sent, headers=signed)

    def tells(self) -> int:
        return self.act("place").status_code


@pytest.fixture
def phone(make_kernel, monkeypatch, tmp_path) -> Phone:
    monkeypatch.setattr(_push, "HttpRelay", Relay)
    return Phone(make_kernel, monkeypatch, tmp_path)


def test_with_countdown_and_push_off_a_phone_tells_of_places_and_of_nothing_else(phone) -> None:
    home = phone.places.set_town("home", "Lisbon")
    assert phone.register(("attention", "notice.reply", "notice.decide"), places=True) == 200
    answer = phone.act("place")
    assert (answer.status_code, [each["id"] for each in answer.json()["places"]]) == (200, [home.id])
    phone.switch("ATTENTION_COUNTDOWN", on=True)
    phone.env.setenv("HZ_FEATURES", f"{FEATURE},share_to_heinzel,native_widgets")
    said = {action: phone.act(action, {}).status_code for action in OTHERS}
    assert set(said.values()) <= {403, 404}, said
    assert said["attention"] == 403, "the countdown is there, and closed to this key"


def test_a_key_of_the_countdown_or_of_pushes_tells_of_places_only_when_asked(
    make_kernel, monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr(_push, "HttpRelay", Relay)
    phone = Phone(make_kernel, monkeypatch, tmp_path, countdown=True, push=True)
    phone.places.set_town("home", "Lisbon")
    push = {
        "environment": "production",
        "topic": "team.example.app",
        "token": "ab" * 32,
        "public_key": b64(x25519.X25519PrivateKey.generate().public_key().public_bytes_raw()),
    }
    assert phone.register(places=False) == 200
    assert phone.tells() == 404
    assert phone.register(("notice.reply",), **push) == 200
    assert phone.tells() == 404, "a push key from before this lends nothing"
    assert phone.register(("attention", "notice.reply"), places=False, **push) == 200
    assert phone.tells() == 404
    assert phone.register(("attention", "notice.reply"), places=True, **push) == 200
    assert phone.tells() == 200


def test_the_switch_closes_an_old_key_at_once_and_gives_no_new_one(phone) -> None:
    phone.places.set_town("home", "Lisbon")
    assert phone.register(places=True) == 200
    phone.switch("HOME_AND_WORK", on=False)
    assert phone.tells() == 404
    assert phone.register(places=True) >= 400
    phone.switch("HOME_AND_WORK", on=True)
    assert phone.tells() == 404, "what was given is gone"
    assert phone.register(places=True) == 200
    assert phone.tells() == 200


def test_the_scope_comes_with_the_first_place_and_goes_with_the_last(phone) -> None:
    assert phone.register(places=True) >= 400
    home = phone.places.set_town("home", "Lisbon")
    assert phone.register(places=True) == 200
    phone.places.forget(home.id)
    assert phone.register(places=True) == 200, "opened again: the app still has to hear that it is forgotten"
    last = phone.act("place")
    assert (last.status_code, last.json()["places"]) == (200, [])
    assert phone.tells() == 404
    phone.places.set_town("work", "Porto")
    assert phone.tells() == 404
    assert phone.register(places=True) == 200
    assert phone.tells() == 200


def test_an_app_or_page_from_before_tells_while_the_countdown_is_on(phone) -> None:
    phone.places.set_town("home", "Lisbon")
    assert phone.register() >= 400, "with both off it gets no key, as before"
    phone.switch("ATTENTION_COUNTDOWN", on=True)
    assert phone.register() == 200
    assert phone.tells() == 200
    phone.switch("ATTENTION_COUNTDOWN", on=False)
    assert phone.tells() == 404
