"""Sealing a push for one device with HPKE (ADR 0176); the cipher loads with the first push, not with the module."""

import base64
import functools
import importlib
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cryptography.hazmat.primitives import hpke
    from cryptography.hazmat.primitives.asymmetric import x25519

type Unsealer = x25519.X25519PrivateKey

INFO = b"heinzel-push-v1"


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


@functools.cache
def _suite() -> "hpke.Suite":
    from cryptography.hazmat.primitives import hpke  # noqa: PLC0415 - most processes never push: 2 MB less in each

    return hpke.Suite(hpke.KEM.X25519, hpke.KDF.HKDF_SHA256, hpke.AEAD.CHACHA20_POLY1305)


def load_cipher() -> None:
    """Import everything a push needs, so that sending one no longer reads hz's files, which an update replaces.

    Call it before a notice is marked as sent: a mark is never taken back.

    Raises:
        ImportError: If the files are being replaced at this moment; the next call tries again.
    """
    for name in ("ed25519", "x25519"):
        importlib.import_module(f"cryptography.hazmat.primitives.asymmetric.{name}")
    _suite()


def seal(public_key: str, device: str, plaintext: bytes) -> str:
    """`plaintext` sealed for one device: HPKE's encapsulated key, then the ciphertext, base64url."""
    from cryptography.hazmat.primitives.asymmetric import x25519  # noqa: PLC0415 - as in _suite

    key = x25519.X25519PublicKey.from_public_bytes(unb64(public_key))
    return b64(_suite().encrypt(plaintext, key, info=_info(device)))


def open_sealed(private_key: Unsealer, device: str, sealed: str) -> bytes:
    """What `seal` sealed for this device; for tests and fixtures, the apps open it with CryptoKit."""
    return _suite().decrypt(unb64(sealed), private_key, info=_info(device))
