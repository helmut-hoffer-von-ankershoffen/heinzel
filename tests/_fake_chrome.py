"""A synthetic Google Chrome folder for the cookie import (ADR 0172): made-up profiles, sites and a test password.

Nothing here reads a real Chrome profile or the Keychain. Values are encrypted the way Chrome does on macOS
(`v10`, AES-128-CBC, PBKDF2-SHA1 of the password), with macOS CommonCrypto where it exists, else `cryptography`.
"""

import ctypes
import ctypes.util
import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from heinzel.modules.ui.browser.cookies import _crypto

PASSWORD = b"made-up-safe-storage-password"
"""The fake Safe Storage password; never a real one."""
NOW = 1_800_000_000.0
"""The tests' clock: 2027-01-15."""
EPOCH = 11_644_473_600
EXPIRES = NOW + 86_400 * 3650
"""Unix seconds ten years after `NOW`: in the future for the unit tests' clock and the e2e journey's real one."""
FUTURE = int((EXPIRES + EPOCH) * 1_000_000)
"""`EXPIRES` in Chrome time, microseconds since 1601."""
PAST = int((1_600_000_000 + EPOCH) * 1_000_000)
"""September 2020 in Chrome time: expired on every clock."""

COLUMNS = (
    "creation_utc INTEGER, host_key TEXT, top_frame_site_key TEXT, name TEXT, value TEXT, encrypted_value BLOB, "
    "path TEXT, expires_utc INTEGER, is_secure INTEGER, is_httponly INTEGER, last_access_utc INTEGER, "
    "has_expires INTEGER, is_persistent INTEGER, priority INTEGER, samesite INTEGER, source_scheme INTEGER, "
    "source_port INTEGER, last_update_utc INTEGER, source_type INTEGER, has_cross_site_ancestor INTEGER"
)
"""Chrome's cookie table, version 24."""

ROWS = [
    ("mail.example.org", "sid", "secret-mail-session-1", "/", FUTURE, 1, 1, 1, False),
    (".example.org", "pref", "secret-pref-2", "/", FUTURE, 0, 0, -1, False),
    ("example.org", "__Host-token", "secret-host-token-3", "/", FUTURE, 1, 1, 2, False),
    (".example.org", "gone", "secret-expired-4", "/", PAST, 1, 0, 1, False),
    ("shop.example.co.uk", "cart", "secret-cart-5", "/basket", 0, 1, 0, 0, False),
    (".wolpertinger.net", "embed", "secret-partitioned-6", "/", FUTURE, 1, 0, 0, True),
    ("accounts.google.com", "SID", "secret-google-7", "/", FUTURE, 1, 1, 0, False),
    ("www.mybank.de", "session", "secret-bank-8", "/", FUTURE, 1, 1, 2, False),
]
"""Each row: host, name, value, path, expires, secure, http-only, same-site and partitioned."""
SECRETS = [row[2] for row in ROWS]


def _commoncrypto_encrypt(key: bytes, iv: bytes, plain: bytes) -> bytes:
    library = ctypes.CDLL(ctypes.util.find_library("System") or "/usr/lib/libSystem.B.dylib")
    out = ctypes.create_string_buffer(len(plain) + 32)
    moved = ctypes.c_size_t(0)
    status = library.CCCrypt(
        0, 0, 1, key, ctypes.c_size_t(len(key)), iv, plain, ctypes.c_size_t(len(plain)), out,
        ctypes.c_size_t(len(out)), ctypes.byref(moved),
    )  # fmt: skip
    assert status == 0
    return out.raw[: moved.value]


def _cryptography(decrypt: bool):
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    def run(key: bytes, iv: bytes, data: bytes) -> bytes:
        cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
        if decrypt:
            try:
                unpadder = padding.PKCS7(128).unpadder()
                inner = cipher.decryptor()
                return unpadder.update(inner.update(data) + inner.finalize()) + unpadder.finalize()
            except ValueError as exc:
                raise ValueError(str(exc)) from None
        padder = padding.PKCS7(128).padder()
        inner = cipher.encryptor()
        return inner.update(padder.update(data) + padder.finalize()) + inner.finalize()

    return run


def fixture_cipher() -> _crypto.Cipher:
    """A decrypting cipher for this system: CommonCrypto on macOS, `cryptography` elsewhere."""
    return _crypto.common_crypto() if sys.platform == "darwin" else _cryptography(decrypt=True)


def encrypt(password: bytes, host: str, value: str, *, version: int = 24) -> bytes:
    key = hashlib.pbkdf2_hmac("sha1", password, _crypto.SALT, _crypto.ROUNDS, _crypto.KEY_LENGTH)
    plain = (hashlib.sha256(host.encode()).digest() if version >= _crypto.HASHED_FROM else b"") + value.encode()
    seal = _commoncrypto_encrypt if sys.platform == "darwin" else _cryptography(decrypt=False)
    return b"v10" + seal(key, _crypto.IV, plain)


def make_chrome(root: Path, *, rows=ROWS, version: int = 24, password: bytes = PASSWORD) -> Path:
    """A Chrome folder with profiles Default and Profile 1 (no cookies), returned."""
    chrome = root / "Chrome"
    (chrome / "Default" / "Network").mkdir(parents=True)
    (chrome / "Profile 1").mkdir()
    (chrome / "Profile 9").mkdir()  # a folder Chrome does not list is no profile
    state = {"profile": {"info_cache": {"Default": {"name": "Person"}, "Profile 1": {"name": "Work"}, "../x": {}}}}
    (chrome / "Local State").write_text(json.dumps(state))
    with closing(sqlite3.connect(chrome / "Default" / "Network" / "Cookies")) as database:
        database.execute("CREATE TABLE meta (key TEXT, value TEXT)")
        database.execute("INSERT INTO meta VALUES ('version', ?)", (str(version),))
        database.execute(f"CREATE TABLE cookies ({COLUMNS})")
        for host, name, value, path, expires, secure, httponly, samesite, partitioned in rows:
            database.execute(
                "INSERT INTO cookies (host_key, top_frame_site_key, name, value, encrypted_value, path, expires_utc, "
                "is_secure, is_httponly, has_expires, is_persistent, samesite) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    host,
                    "https://other.example" if partitioned else "",
                    name,
                    "",
                    encrypt(password, host, value, version=version),
                    path,
                    expires,
                    secure,
                    httponly,
                    1 if expires else 0,
                    1 if expires else 0,
                    samesite,
                ),
            )
        database.commit()
    return chrome
