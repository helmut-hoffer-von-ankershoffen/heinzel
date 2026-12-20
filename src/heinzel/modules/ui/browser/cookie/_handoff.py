"""Imported cookies of one site, sealed for one paired iPhone or iPad (bead qb6uo).

The device registered an X25519 key per workspace over its paired connection (ADR 0176, the push identity). A batch
is the cookies of one site the person chose, sealed with HPKE base mode, DHKEM(X25519, HKDF-SHA256), HKDF-SHA256 and
ChaCha20-Poly1305, `info` = "heinzel-cookies-v1", a zero byte and the device id: the encapsulated key first, then the
ciphertext, base64url. Another device id is another `info`, so a push's key cannot open a batch sealed for another
purpose by accident, and a batch for one device never opens on another. Whoever carries a sealed batch (the bridge,
Core's REST, a log) holds no value; only the device's Keychain key opens it, and the app writes the cookies into its
own browser's store (`IntegratedBrowser.guestStore()`), never into the workspace view's.
"""

import base64
import json
import re
from collections.abc import Sequence
from typing import Final

from cryptography.hazmat.primitives import hpke
from cryptography.hazmat.primitives.asymmetric import x25519

from heinzel import HeinzelError
from heinzel.modules.ui.browser.cookie._wire import SITE, WireCookie

SUITE: Final = hpke.Suite(hpke.KEM.X25519, hpke.KDF.HKDF_SHA256, hpke.AEAD.CHACHA20_POLY1305)
INFO: Final = b"heinzel-cookies-v1"
VERSION: Final = 1
MAX_COOKIES: Final = 100
"""Cookies in one batch: one site's sign-in fits; more is refused, not cut."""
MAX_SEALED: Final = 65536
"""The longest sealed batch, base64url; the app refuses a longer one before it opens it."""
_DEVICE: Final = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_HOST: Final = re.compile(r"^https?://([a-z0-9.-]{1,253})/")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9_-]*", text):
        msg = "not base64url"
        raise ValueError(msg)
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _info(device: str) -> bytes:
    return INFO + b"\x00" + device.encode()


def belongs(site: str, host: str) -> bool:
    """Whether a cookie's host is the site or below it; `domain` is given with or without its leading dot."""
    host = host.removeprefix(".")
    return host == site or host.endswith("." + site)


def seal_batch(public_key: str, device: str, site: str, cookies: Sequence[WireCookie], at: float) -> str:
    """The cookies of `site`, sealed for one device; refused whole if one of them belongs elsewhere.

    Raises:
        HeinzelError: If the device, site or a cookie is not acceptable, or the batch is too large.
    """
    if not _DEVICE.fullmatch(device) or not re.fullmatch(SITE, site) or "." not in site:
        msg = "A cookie hand-off needs a paired device and one site."
        raise HeinzelError(msg)
    if not 1 <= len(cookies) <= MAX_COOKIES:
        msg = f"A cookie hand-off carries 1 to {MAX_COOKIES} cookies of one site."
        raise HeinzelError(msg)
    for cookie in cookies:
        host = _HOST.match(cookie.url)
        if host is None or not belongs(site, host.group(1)) or (cookie.domain and not belongs(site, cookie.domain)):
            msg = f"A cookie of another site is not handed off with {site}."
            raise HeinzelError(msg)
    payload = {
        "v": VERSION,
        "type": "cookies",
        "at": at,
        "site": site,
        "cookies": [cookie.model_dump() for cookie in cookies],
    }
    key = x25519.X25519PublicKey.from_public_bytes(_unb64(public_key))
    sealed = _b64(SUITE.encrypt(json.dumps(payload, separators=(",", ":")).encode(), key, info=_info(device)))
    if len(sealed) > MAX_SEALED:
        msg = "The cookies of this site are too large to hand off at once."
        raise HeinzelError(msg)
    return sealed


def open_batch(private_key: x25519.X25519PrivateKey, device: str, sealed: str) -> dict[str, object]:
    """What `seal_batch` sealed for this device; for tests and fixtures, the app opens it with CryptoKit."""
    opened: dict[str, object] = json.loads(SUITE.decrypt(_unb64(sealed), private_key, info=_info(device)))
    return opened
