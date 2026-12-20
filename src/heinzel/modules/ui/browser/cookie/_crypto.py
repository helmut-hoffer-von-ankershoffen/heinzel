"""Chrome's cookie encryption on macOS, and AES through the system's CommonCrypto (ADR 0173).

Chrome on macOS keeps a random password in the login Keychain as "Chrome Safe Storage". The cookie key is
PBKDF2-HMAC-SHA1 of it with the salt `saltysalt`, 1003 rounds, 16 bytes. A value is `v10` followed by AES-128-CBC
with an IV of 16 spaces and PKCS#7 padding. From cookie database version 24 on, the plain text starts with the
SHA-256 of the cookie's host, which is checked and removed: a value moved to another row does not decrypt.

The cipher is CommonCrypto's `CCCrypt` on macOS, called through ctypes: no new dependency, and the code that holds
the key is the operating system's. Other systems have no cipher here; the import refuses there before this runs.
"""

__lazy_modules__ = ["heinzel.modules.ui.browser.cookie._app_import"]

import ctypes
import hashlib
import hmac
from collections.abc import Callable
from typing import Final

from heinzel.kernel import HeinzelError
from heinzel.modules.ui.browser.cookie._app_import import NO_KEY, app_decrypts

Cipher = Callable[[bytes, bytes, bytes], bytes]
"""`(key, iv, data)` to the plain text, AES-128-CBC with PKCS#7 padding removed; raises `ValueError` on bad input."""

SALT: Final = b"saltysalt"
ROUNDS: Final = 1003
KEY_LENGTH: Final = 16
IV: Final = b" " * 16
PREFIXES: Final = (b"v10", b"v11")
HASHED_FROM: Final = 24
"""The cookie database version from which a value starts with the SHA-256 of its host."""
_HASH: Final = 32
_DECRYPT: Final = 1
_AES: Final = 0
_PKCS7: Final = 1
SYSTEM: Final = "/usr/lib/libSystem.B.dylib"


class UnreadableValueError(ValueError):
    """A cookie value that does not decrypt with this key, or belongs to another row; it is skipped."""


def derive_key(password: bytearray) -> bytearray:
    """The 16-byte cookie key from Chrome's Keychain password; the caller wipes both when done.

    Raises:
        HeinzelError: With the flag `app_cookie_import`: the signed Mac app derives the key, no program of hz.
    """
    if app_decrypts():
        raise HeinzelError(NO_KEY)
    return bytearray(hashlib.pbkdf2_hmac("sha1", bytes(password), SALT, ROUNDS, KEY_LENGTH))


def decrypt_value(cipher: Cipher, key: bytearray, encrypted: bytes, host: str, version: int) -> str:
    """The plain value of one cookie.

    Raises:
        UnreadableValueError: If the value is not Chrome's macOS format, does not decrypt, belongs to another host or is
            no text.
    """
    if encrypted[:3] not in PREFIXES:
        msg = "not an encrypted Chrome value"
        raise UnreadableValueError(msg)
    try:
        plain = cipher(bytes(key), IV, encrypted[3:])
    except ValueError as exc:
        raise UnreadableValueError(str(exc)) from None
    if version >= HASHED_FROM:
        digest, plain = plain[:_HASH], plain[_HASH:]
        if not hmac.compare_digest(digest, hashlib.sha256(host.encode()).digest()):
            msg = "the value belongs to another host"
            raise UnreadableValueError(msg)
    try:
        return plain.decode()
    except UnicodeDecodeError:
        msg = "the value is no text"
        raise UnreadableValueError(msg) from None


def wipe(*buffers: bytearray) -> None:
    """Overwrite key material in place; Python may still hold copies it made, which are dropped with the call."""
    for buffer in buffers:
        buffer[:] = bytes(len(buffer))


def common_crypto() -> Cipher:
    """AES-128-CBC decryption through macOS CommonCrypto.

    Raises:
        OSError: If this system has no CommonCrypto (any system but macOS).
    """
    library = ctypes.CDLL(SYSTEM)  # a fixed path: no search a changed environment could redirect
    crypt = library.CCCrypt
    crypt.restype = ctypes.c_int32
    crypt.argtypes = [
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_size_t),
    ]

    def decrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
        if len(key) != KEY_LENGTH or len(iv) != len(IV) or not data or len(data) % len(IV):
            msg = "not an AES-128-CBC value"
            raise ValueError(msg)
        out = ctypes.create_string_buffer(len(data) + len(IV))
        moved = ctypes.c_size_t(0)
        status = crypt(_DECRYPT, _AES, _PKCS7, key, len(key), iv, data, len(data), out, len(out), ctypes.byref(moved))
        try:
            if status != 0:
                msg = "the value does not decrypt with this key"
                raise ValueError(msg)
            return out.raw[: moved.value]
        finally:
            ctypes.memset(out, 0, len(out))

    return decrypt
