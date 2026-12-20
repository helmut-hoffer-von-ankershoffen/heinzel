"""Imported cookies of one site, signed and sealed for one paired device (bead qb6uo): only that device opens them,
and only what its pinned Mac key signed for it."""

import base64
import hashlib
import json
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519

from heinzel import HeinzelError
from heinzel.kernel.ai._features import FEATURES
from heinzel.modules.ui.browser.cookie import _handoff
from heinzel.modules.ui.browser.cookie._handoff import (
    FEATURE,
    MAX_COOKIES,
    _b64,
    belongs,
    handoff_enabled,
    open_batch,
    pin_code,
    seal_batch,
)
from heinzel.modules.ui.browser.cookie._wire import WireCookie

pytestmark = pytest.mark.unit

FIXTURE = Path(__file__).resolve().parents[3] / "apple" / "tests" / "fixtures" / "cookie-handoff-sealed.json"
DEVICE = "3c9d2a71-5b6e-4f80-9a1b-2c3d4e5f6a7b"
SITE = "cookie-fixture.example"


def cookie(url: str = f"https://{SITE}/", value: str = "fixture-value-0001", domain: str | None = None) -> WireCookie:
    return WireCookie(
        url=url, name="hz_test", value=value, path="/", domain=domain, secure=True, httpOnly=True, sameSite="lax"
    )


@pytest.fixture
def key() -> x25519.X25519PrivateKey:
    return x25519.X25519PrivateKey.generate()


@pytest.fixture
def mac() -> ed25519.Ed25519PrivateKey:
    return ed25519.Ed25519PrivateKey.generate()


def public(key: x25519.X25519PrivateKey) -> str:
    return _b64(key.public_key().public_bytes_raw())


def test_the_flag_is_registered_and_off_unless_the_person_names_it(monkeypatch: pytest.MonkeyPatch) -> None:
    assert FEATURE in FEATURES
    monkeypatch.setattr(_handoff, "users_feature_enabled", lambda name: name != FEATURE)
    assert not handoff_enabled()


def test_the_sealed_batch_opens_only_for_its_device_and_its_signer(
    key: x25519.X25519PrivateKey, mac: ed25519.Ed25519PrivateKey
) -> None:
    value = "fixture-value-0001"
    sealed = seal_batch(public(key), DEVICE, SITE, [cookie(value=value)], at=60.0, signing_key=mac, seq=3)
    assert value not in sealed
    assert "hz_test" not in sealed
    opened = open_batch(key, DEVICE, sealed, mac.public_key())
    assert opened["v"] == 2
    assert opened["type"] == "cookies"
    assert opened["site"] == SITE
    assert opened["seq"] == 3
    assert len(base64.urlsafe_b64decode(str(opened["batch"]) + "==")) == 16
    assert opened["cookies"] == [cookie(value=value).model_dump()]
    with pytest.raises(InvalidTag):
        open_batch(key, "00000000-0000-4000-8000-000000000000", sealed, mac.public_key())
    with pytest.raises(InvalidTag):
        open_batch(x25519.X25519PrivateKey.generate(), DEVICE, sealed, mac.public_key())
    with pytest.raises(ValueError, match="another key"):
        open_batch(key, DEVICE, sealed, ed25519.Ed25519PrivateKey.generate().public_key())


def test_a_signature_for_another_device_does_not_verify_here(
    key: x25519.X25519PrivateKey, mac: ed25519.Ed25519PrivateKey
) -> None:
    """A batch signed for one phone and re-sealed for another fails: the signature binds device id and key."""
    payload = b'{"v":2}'
    signature = mac.sign(_handoff.signed_bytes(payload, DEVICE, key.public_key().public_bytes_raw()))
    other = x25519.X25519PrivateKey.generate().public_key().public_bytes_raw()
    with pytest.raises(InvalidSignature):
        mac.public_key().verify(signature, _handoff.signed_bytes(payload, DEVICE, other))
    with pytest.raises(InvalidSignature):
        mac.public_key().verify(
            signature,
            _handoff.signed_bytes(payload, "00000000-0000-4000-8000-000000000000", key.public_key().public_bytes_raw()),
        )


def test_each_batch_has_its_own_id(key: x25519.X25519PrivateKey, mac: ed25519.Ed25519PrivateKey) -> None:
    ids = {
        open_batch(
            key,
            DEVICE,
            seal_batch(public(key), DEVICE, SITE, [cookie()], 60.0, signing_key=mac, seq=1),
            mac.public_key(),
        )["batch"]
        for _ in range(3)
    }
    assert len(ids) == 3


@pytest.mark.parametrize(
    "stranger",
    [
        cookie(url="https://other.example/"),
        cookie(url=f"https://evil{SITE}/"),
        cookie(domain=".example"),
        cookie(url=f"https://www.{SITE}/", domain=".other.example"),
        cookie(url=f"http://{SITE}/"),
    ],
)
def test_a_cookie_of_another_site_or_without_https_refuses_the_whole_batch(
    key: x25519.X25519PrivateKey, mac: ed25519.Ed25519PrivateKey, stranger: WireCookie
) -> None:
    with pytest.raises(HeinzelError, match="another site"):
        seal_batch(public(key), DEVICE, SITE, [cookie(), stranger], at=60.0, signing_key=mac, seq=1)


def test_subdomains_belong_and_lookalikes_do_not() -> None:
    assert belongs(SITE, f"www.{SITE}")
    assert belongs(SITE, f".{SITE}")
    assert not belongs(SITE, f"x{SITE}")
    assert not belongs(SITE, "example")


@pytest.mark.parametrize(
    "case",
    [
        ("not-a-device", SITE, 1, 1),
        (DEVICE, "localhost", 1, 1),
        (DEVICE, "co.uk", 1, 1),
        (DEVICE, "github.io", 1, 1),
        (DEVICE, f"www.{SITE}", 1, 1),
        (DEVICE, SITE, 0, 1),
        (DEVICE, SITE, MAX_COOKIES + 1, 1),
        (DEVICE, SITE, 1, 0),
    ],
)
def test_a_batch_needs_one_device_one_registrable_site_a_bounded_count_and_an_order(
    key: x25519.X25519PrivateKey, mac: ed25519.Ed25519PrivateKey, case: tuple[str, str, int, int]
) -> None:
    device, site, count, seq = case
    with pytest.raises(HeinzelError):
        seal_batch(public(key), device, site, [cookie()] * count, at=60.0, signing_key=mac, seq=seq)


def test_the_pin_code_is_six_digits_and_changes_with_any_key() -> None:
    mac, phone = b"\x01" * 32, b"\x02" * 32
    code = pin_code(mac, phone, DEVICE)
    assert len(code) == 6
    assert code.isdigit()
    assert pin_code(b"\x03" * 32, phone, DEVICE) != code
    assert pin_code(mac, b"\x03" * 32, DEVICE) != code


def test_the_shared_fixture_opens_here_as_the_app_opens_it() -> None:
    """The Swift probe opens the same fixture with CryptoKit: one suite, one `info`, one signature, one pin code."""
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    key = x25519.X25519PrivateKey.from_private_bytes(hashlib.sha256(fixture["label"].encode()).digest())
    mac = ed25519.Ed25519PrivateKey.from_private_bytes(hashlib.sha256(fixture["mac_label"].encode()).digest())
    assert public(key) == fixture["public_key"]
    assert _b64(mac.public_key().public_bytes_raw()) == fixture["mac_public_key"]
    raw = (mac.public_key().public_bytes_raw(), key.public_key().public_bytes_raw())
    assert pin_code(*raw, fixture["device"]) == fixture["code"]
    opened = open_batch(key, fixture["device"], fixture["sealed"], mac.public_key())
    assert opened == {
        "v": 2,
        "type": "cookies",
        "at": fixture["at"],
        "site": fixture["site"],
        "kind": None,
        "batch": fixture["batch"],
        "seq": fixture["seq"],
        "cookies": fixture["cookies"],
    }
