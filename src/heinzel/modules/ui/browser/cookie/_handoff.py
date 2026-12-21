"""Imported cookies of one site, signed and sealed for one paired iPhone or iPad (bead qb6uo); dark behind a flag.

The product end is the signed Swift Mac app (`apple/Shared/CookieHandoffTrust.swift`): it pins the phone's hand-off
key on first enable (trust on first use, owner 2026-12-20), signs with its own Ed25519 key and seals; the phone pins
that key the same way and opens only what its pinned Mac signed. This module is that
format's Python counterpart for tests and fixtures, as `open_batch` always was: Core never holds a signing key that
the phone trusts, because a key Core can use is a key any program of the same user can use (bead ei58y).

The layout: HPKE base mode, DHKEM(X25519, HKDF-SHA256), HKDF-SHA256 and ChaCha20-Poly1305, `info` =
"heinzel-cookies-v1", a zero byte and the device id; the encapsulated key first, then the ciphertext, base64url. The
plaintext is a fixed layout, so the phone parses nothing before the signature: the signer's key id (12 bytes), an
Ed25519 signature (64 bytes) over "heinzel-cookies-sig-v1", the device id and the SHA-256 of the recipient key (each
after a zero byte) and the payload, then the exact payload bytes. The payload holds `v`, `type`, `site`, `kind`,
`batch` (16 random bytes), `seq` (rising per device and site), `at` and the cookies; the phone refuses a batch id it
saw or a `seq` not above the last.
"""

__lazy_modules__ = ["heinzel.modules.ui.browser.cookie._sites"]

import base64
import hashlib
import json
import re
import secrets
from collections.abc import Sequence
from typing import Final

from cryptography.hazmat.primitives import hpke
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519

from heinzel import HeinzelError
from heinzel.modules.ui.browser.cookie._sites import category_of, site_of
from heinzel.modules.ui.browser.cookie._wire import WireCookie
from heinzel.services.core._user_features import users_feature_enabled

FEATURE: Final = "cookie_handoff"
"""The flag (ADR 0115): off until the Mac side reads Chrome's cookies in the signed Swift app (bead ei58y)."""
SUITE: Final = hpke.Suite(hpke.KEM.X25519, hpke.KDF.HKDF_SHA256, hpke.AEAD.CHACHA20_POLY1305)
INFO: Final = b"heinzel-cookies-v1"
SIGNATURE: Final = b"heinzel-cookies-sig-v1"
VERSION: Final = 2
MAX_COOKIES: Final = 100
"""Cookies in one batch: one site's sign-in fits; more is refused, not cut."""
MAX_SEALED: Final = 65536
"""The longest sealed batch, base64url; the app refuses a longer one before it opens it."""
_DEVICE: Final = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_HOST: Final = re.compile(r"^https://([a-z0-9.-]{1,253})/")


def handoff_enabled() -> bool:
    """Whether the person's own files switch the hand-off on; a project's hz.toml can't, and it is off by default."""
    return users_feature_enabled(FEATURE)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9_-]*", text):
        msg = "not base64url"
        raise ValueError(msg)
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _info(device: str) -> bytes:
    return INFO + b"\x00" + device.encode()


KEY_ID_LENGTH: Final = 12
SIGNATURE_LENGTH: Final = 64


def key_id(public_key: ed25519.Ed25519PublicKey) -> bytes:
    """A signing key's id: the first 12 bytes of its SHA-256."""
    return hashlib.sha256(public_key.public_bytes_raw()).digest()[:KEY_ID_LENGTH]


def signed_bytes(payload: bytes, device: str, recipient: bytes) -> bytes:
    """What the Mac signs: bound to the device and its key, so a batch for one phone is not re-sealed for another."""
    return SIGNATURE + b"\x00" + device.encode() + b"\x00" + hashlib.sha256(recipient).digest() + b"\x00" + payload


def belongs(site: str, host: str) -> bool:
    """Whether a cookie's host is the site or below it; `domain` is given with or without its leading dot."""
    host = host.removeprefix(".")
    return host == site or host.endswith("." + site)


def seal_batch(  # noqa: PLR0913 - the format's fields, all named
    public_key: str,
    device: str,
    site: str,
    cookies: Sequence[WireCookie],
    at: float,
    *,
    signing_key: ed25519.Ed25519PrivateKey,
    seq: int,
    batch: bytes | None = None,
) -> str:
    """The cookies of `site`, signed and sealed for one device; refused whole if one of them belongs elsewhere.

    Raises:
        HeinzelError: If the device, site, order or a cookie is not acceptable, or the batch is too large.
    """
    if not _DEVICE.fullmatch(device) or site_of(site) != site or "." not in site:
        msg = "A cookie hand-off needs a paired device and one registrable site."
        raise HeinzelError(msg)
    if not 1 <= len(cookies) <= MAX_COOKIES or seq < 1:
        msg = f"A cookie hand-off carries 1 to {MAX_COOKIES} cookies of one site, in order."
        raise HeinzelError(msg)
    for cookie in cookies:
        host = _HOST.match(cookie.url)
        if host is None or not belongs(site, host.group(1)) or (cookie.domain and not belongs(site, cookie.domain)):
            msg = f"A cookie of another site, or one sent without HTTPS, is not handed off with {site}."
            raise HeinzelError(msg)
    nonce = secrets.token_bytes(16) if batch is None else batch
    content = {
        "v": VERSION,
        "type": "cookies",
        "at": at,
        "site": site,
        "kind": category_of(site),
        "batch": _b64(nonce),
        "seq": seq,
        "cookies": [cookie.model_dump() for cookie in cookies],
    }
    payload = json.dumps(content, separators=(",", ":"), sort_keys=True).encode()
    recipient = _unb64(public_key)
    envelope = key_id(signing_key.public_key()) + signing_key.sign(signed_bytes(payload, device, recipient)) + payload
    key = x25519.X25519PublicKey.from_public_bytes(recipient)
    sealed = _b64(SUITE.encrypt(envelope, key, info=_info(device)))
    if len(sealed) > MAX_SEALED:
        msg = "The cookies of this site are too large to hand off at once."
        raise HeinzelError(msg)
    return sealed


def open_batch(
    private_key: x25519.X25519PrivateKey, device: str, sealed: str, signer: ed25519.Ed25519PublicKey
) -> dict[str, object]:
    """What `seal_batch` sealed for this device, its signature checked against `signer`; the app does it in Swift.

    Raises:
        cryptography.exceptions.InvalidSignature: If `signer` did not sign it for this device and key.
        ValueError: If the envelope names another signer.
    """
    envelope = SUITE.decrypt(_unb64(sealed), private_key, info=_info(device))
    if envelope[:KEY_ID_LENGTH] != key_id(signer):
        msg = "signed by another key"
        raise ValueError(msg)
    signature = envelope[KEY_ID_LENGTH : KEY_ID_LENGTH + SIGNATURE_LENGTH]
    payload = envelope[KEY_ID_LENGTH + SIGNATURE_LENGTH :]
    signer.verify(signature, signed_bytes(payload, device, private_key.public_key().public_bytes_raw()))
    opened: dict[str, object] = json.loads(payload)
    return opened
