"""Imported cookies of one site, sealed for one paired device (bead qb6uo): only that device's key opens them."""

import hashlib
import json
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric import x25519

from heinzel import HeinzelError
from heinzel.modules.ui.browser.cookie._handoff import MAX_COOKIES, _b64, belongs, open_batch, seal_batch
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


def public(key: x25519.X25519PrivateKey) -> str:
    return _b64(key.public_key().public_bytes_raw())


def test_the_sealed_batch_opens_only_for_its_device_and_carries_no_value_in_clear(key: x25519.X25519PrivateKey) -> None:
    value = "fixture-value-0001"
    sealed = seal_batch(public(key), DEVICE, SITE, [cookie(value=value)], at=60.0)
    assert value not in sealed
    assert "hz_test" not in sealed
    opened = open_batch(key, DEVICE, sealed)
    assert opened["v"] == 1
    assert opened["type"] == "cookies"
    assert opened["site"] == SITE
    assert opened["cookies"] == [cookie(value=value).model_dump()]
    with pytest.raises(InvalidTag):
        open_batch(key, "00000000-0000-4000-8000-000000000000", sealed)
    with pytest.raises(InvalidTag):
        open_batch(x25519.X25519PrivateKey.generate(), DEVICE, sealed)


@pytest.mark.parametrize(
    "stranger",
    [
        cookie(url="https://other.example/"),
        cookie(url=f"https://evil{SITE}/"),
        cookie(domain=".example"),
        cookie(url=f"https://www.{SITE}/", domain=".other.example"),
    ],
)
def test_a_cookie_of_another_site_refuses_the_whole_batch(key: x25519.X25519PrivateKey, stranger: WireCookie) -> None:
    with pytest.raises(HeinzelError, match="another site"):
        seal_batch(public(key), DEVICE, SITE, [cookie(), stranger], at=60.0)


def test_subdomains_belong_and_lookalikes_do_not() -> None:
    assert belongs(SITE, f"www.{SITE}")
    assert belongs(SITE, f".{SITE}")
    assert not belongs(SITE, f"x{SITE}")
    assert not belongs(SITE, "example")


@pytest.mark.parametrize(
    ("device", "site", "count"),
    [("not-a-device", SITE, 1), (DEVICE, "localhost", 1), (DEVICE, SITE, 0), (DEVICE, SITE, MAX_COOKIES + 1)],
)
def test_a_batch_needs_one_device_one_site_and_a_bounded_count(
    key: x25519.X25519PrivateKey, device: str, site: str, count: int
) -> None:
    with pytest.raises(HeinzelError):
        seal_batch(public(key), device, site, [cookie()] * count, at=60.0)


def test_the_shared_fixture_opens_here_as_the_app_opens_it() -> None:
    """The Swift probe opens the same fixture with CryptoKit: one suite, one `info`, one layout across both."""
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    key = x25519.X25519PrivateKey.from_private_bytes(hashlib.sha256(fixture["label"].encode()).digest())
    assert public(key) == fixture["public_key"]
    opened = open_batch(key, fixture["device"], fixture["sealed"])
    assert opened == {
        "v": 1,
        "type": "cookies",
        "at": fixture["at"],
        "site": fixture["site"],
        "cookies": fixture["cookies"],
    }
