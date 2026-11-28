"""Google Chrome's profiles and cookie database, read from a private copy (ADR 0173).

A profile is a folder Chrome lists in its `Local State`, named `Default` or `Profile N`; no other name becomes a
path. Its `Network/Cookies` (older Chrome: `Cookies`) is copied with its write-ahead log into a new folder only the
person can enter, opened read-only there and deleted after the read, so a running Chrome is neither locked nor
changed. Listing sites reads only hosts and attributes; values are read for the chosen sites only.
"""

__lazy_modules__ = ["heinzel.modules.ui.browser.cookie._sites"]

import json
import re
import shutil
import sqlite3
import tempfile
from collections.abc import Generator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, cast

from heinzel.kernel import HeinzelError
from heinzel.modules.ui.browser.cookie._sites import site_of

PROFILE: Final = re.compile(r"(Default|Profile [1-9][0-9]{0,2})")
LOCAL_STATE_LIMIT: Final = 4 * 1024 * 1024
WINDOWS_EPOCH_SECONDS: Final = 11_644_473_600
"""Seconds from 1601-01-01, Chrome's time zero, to 1970-01-01."""
_COLUMNS: Final = (
    "host_key, name, path, expires_utc, is_secure, is_httponly, samesite, has_expires, is_persistent, "
    "top_frame_site_key"
)


@dataclass(frozen=True, slots=True)
class ChromeProfile:
    """One Chrome profile: its folder name and the name the person gave it."""

    id: str
    name: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ChromeCookie:
    """One row of Chrome's cookie table; `encrypted` and `value` are never printed."""

    host: str
    name: str
    path: str
    expires: float | None
    """Unix seconds; None for a cookie that ends with the browser session."""
    secure: bool
    http_only: bool
    same_site: int
    """Chrome's value: -1 unspecified, 0 none, 1 lax, 2 strict."""
    partitioned: bool
    encrypted: bytes = field(default=b"", repr=False)
    value: str = field(default="", repr=False)


def profiles(chrome: Path) -> list[ChromeProfile]:
    """The profiles Chrome lists in `Local State` that have a folder here, in Chrome's order.

    Raises:
        HeinzelError: If Chrome is not installed for this person, or its `Local State` cannot be read.
    """
    state = chrome / "Local State"
    try:
        if state.stat().st_size > LOCAL_STATE_LIMIT:
            msg = "Chrome's Local State is too large to read."
            raise HeinzelError(msg)
        document = json.loads(state.read_text(encoding="utf-8"))
    except FileNotFoundError:
        msg = "Google Chrome is not set up for you on this Mac: there is no Chrome profile to import from."
        raise HeinzelError(msg) from None
    except (OSError, ValueError) as exc:
        msg = f"Chrome's Local State cannot be read: {type(exc).__name__}."
        raise HeinzelError(msg) from None
    cache = _member(_member(document, "profile"), "info_cache")
    found: list[ChromeProfile] = []
    for key, info in cast("dict[str, object]", cache).items() if isinstance(cache, dict) else ():
        if not PROFILE.fullmatch(key) or not (chrome / key).is_dir():
            continue
        name = _member(info, "name")
        label = name.strip()[:80] if isinstance(name, str) and name.strip() else key
        found.append(ChromeProfile(key, label))
    return found


def _member(document: object, key: str) -> object:
    return cast("dict[str, object]", document).get(key) if isinstance(document, dict) else None


def profile_folder(chrome: Path, profile: str) -> Path:
    """The folder of a listed profile.

    Raises:
        HeinzelError: If `profile` is not a profile Chrome lists here.
    """
    if not PROFILE.fullmatch(profile) or profile not in {item.id for item in profiles(chrome)}:
        msg = f"Chrome has no profile {profile!r} here; `hz ui browser cookie profiles` lists them."
        raise HeinzelError(msg)
    return chrome / profile


def _database(folder: Path) -> Path:
    for candidate in (folder / "Network" / "Cookies", folder / "Cookies"):
        if candidate.is_file() and not candidate.is_symlink():
            return candidate
    msg = "This Chrome profile has no cookies to import."
    raise HeinzelError(msg)


@contextmanager
def _copy(folder: Path) -> Generator[Path]:
    """A private copy of the profile's cookie database and its journal, deleted afterwards.

    Yields:
        The copy's path, in a folder only the person can enter.
    """
    source = _database(folder)
    with tempfile.TemporaryDirectory(prefix="hz-chrome-") as directory:  # created 0700
        target = Path(directory) / "Cookies"
        shutil.copyfile(source, target)
        for suffix in ("-wal", "-journal"):
            journal = source.with_name(source.name + suffix)
            if journal.is_file() and not journal.is_symlink():
                shutil.copyfile(journal, target.with_name(target.name + suffix))
        yield target


def _expires(raw: object, persistent: object) -> float | None:
    if not persistent or not isinstance(raw, int) or raw <= 0:
        return None
    return raw / 1_000_000 - WINDOWS_EPOCH_SECONDS


def read(folder: Path, *, sites: frozenset[str] | None = None, values: bool = False) -> tuple[int, list[ChromeCookie]]:
    """The database version and the cookies of a profile; with `values`, also their stored values.

    `sites` filters before any value is read: `site_of(host)` must be in it. Values are read only with `values`.

    Raises:
        HeinzelError: If the database cannot be read.
    """
    columns = _COLUMNS + (", value, encrypted_value" if values else "")
    try:
        with _copy(folder) as copy, closing(sqlite3.connect(f"{copy.as_uri()}?mode=ro", uri=True)) as database:
            row = database.execute("SELECT value FROM meta WHERE key = 'version'").fetchone()
            version = int(row[0]) if row else 0
            rows = database.execute(f"SELECT {columns} FROM cookies").fetchall()  # noqa: S608 - fixed column list
    except (OSError, sqlite3.Error, ValueError) as exc:
        msg = f"Chrome's cookie database cannot be read: {type(exc).__name__}."
        raise HeinzelError(msg) from None
    found: list[ChromeCookie] = []
    for item in rows:
        host = item[0]
        if not isinstance(host, str) or (sites is not None and site_of(host) not in sites):
            continue
        found.append(
            ChromeCookie(
                host=host,
                name=str(item[1]),
                path=str(item[2] or "/"),
                expires=_expires(item[3], item[7] and item[8]),
                secure=bool(item[4]),
                http_only=bool(item[5]),
                same_site=int(item[6]) if isinstance(item[6], int) else -1,
                partitioned=bool(item[9]),
                value=str(item[10] or "") if values else "",
                encrypted=bytes(item[11] or b"") if values else b"",
            )
        )
    return version, found
