"""Google Chrome's profiles and cookie database, read from a private copy (ADR 0173).

The signed Mac app lists them where it can (`_app_list`, ADR 0189); this is hz's own way without it.

A profile is a folder Chrome lists in its `Local State`, named `Default` or `Profile N`; no other name becomes a
path. Its `Network/Cookies` (older Chrome: `Cookies`) is copied with its write-ahead log into a new folder only the
person can enter, opened read-only there and deleted after the read, so a running Chrome is neither locked nor
changed. Listing sites reads only hosts and attributes, never a cookie's name or value.

macOS 27 keeps programs out of this folder until the person allows them. That refusal (`BlockedError`) is never taken
for a missing file: a look at a path that macOS does not allow says so.
"""

__lazy_modules__ = ["heinzel.modules.ui.browser.cookie._app_list", "heinzel.modules.ui.browser.cookie._sites"]

import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
from collections.abc import Generator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Final, cast

from heinzel.kernel import HeinzelError
from heinzel.modules.ui.browser.cookie._app_list import NO_CHROME, NoChromeError
from heinzel.modules.ui.browser.cookie._sites import site_of

PROFILE: Final = re.compile(r"(Default|Profile [1-9][0-9]{0,2})")
LOCAL_STATE_LIMIT: Final = 4 * 1024 * 1024
WINDOWS_EPOCH_SECONDS: Final = 11_644_473_600
"""Seconds from 1601-01-01, Chrome's time zero, to 1970-01-01."""
_COLUMNS: Final = "host_key, expires_utc, has_expires, is_persistent, top_frame_site_key"


class BlockedError(HeinzelError):
    """The system does not let this process at Chrome's data."""

    def __init__(self, message: str = "macOS keeps hz out of Chrome's data.") -> None:
        """Say so; the caller knows what the person can do about it."""
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class ChromeProfile:
    """One Chrome profile: its folder name and the name the person gave it."""

    id: str
    name: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ChromeCookie:
    """That one cookie is there: whose it is and until when, never its name or value."""

    host: str
    expires: float | None
    """Unix seconds; None for a cookie that ends with the browser session."""
    partitioned: bool


def profiles(chrome: Path) -> list[ChromeProfile]:
    """The profiles Chrome lists in `Local State` that have a folder here, in Chrome's order.

    Raises:
        NoChromeError: If Chrome is not set up for this person.
        BlockedError: If the system does not allow reading it.
        HeinzelError: If its `Local State` cannot be read.
    """
    state = chrome / "Local State"
    try:
        if state.stat().st_size > LOCAL_STATE_LIMIT:
            msg = "Chrome's Local State is too large to read."
            raise HeinzelError(msg)
        document = json.loads(state.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise NoChromeError(NO_CHROME) from None
    except PermissionError:
        raise BlockedError from None
    except (OSError, ValueError) as exc:
        msg = f"Chrome's Local State cannot be read: {type(exc).__name__}."
        raise HeinzelError(msg) from None
    cache = _member(_member(document, "profile"), "info_cache")
    found: list[ChromeProfile] = []
    for key, info in cast("dict[str, object]", cache).items() if isinstance(cache, dict) else ():
        if not PROFILE.fullmatch(key) or not stat.S_ISDIR(_mode(chrome / key)):
            continue
        name = _member(info, "name")
        label = name.strip()[:80] if isinstance(name, str) and name.strip() else key
        found.append(ChromeProfile(key, label))
    return found


def _mode(path: Path) -> int:
    """What is at `path`, a link not followed; 0 for nothing.

    Raises:
        BlockedError: If the system does not allow looking.
    """
    try:
        return os.lstat(path).st_mode
    except PermissionError:
        raise BlockedError from None
    except OSError:
        return 0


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
        if stat.S_ISREG(_mode(candidate)) and not stat.S_ISLNK(_mode(candidate.parent)):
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
            if stat.S_ISREG(_mode(journal)):
                shutil.copyfile(journal, target.with_name(target.name + suffix))
        yield target


def _expires(raw: object, persistent: object) -> float | None:
    if not persistent or not isinstance(raw, int) or raw <= 0:
        return None
    return raw / 1_000_000 - WINDOWS_EPOCH_SECONDS


def read(folder: Path) -> list[ChromeCookie]:
    """The cookies of a profile: whose each is and until when, never its name or value.

    Raises:
        BlockedError: If the system does not allow reading it.
        HeinzelError: If the database cannot be read.
    """
    try:
        with _copy(folder) as copy, closing(sqlite3.connect(f"{copy.as_uri()}?mode=ro", uri=True)) as database:
            rows = database.execute(f"SELECT {_COLUMNS} FROM cookies").fetchall()  # noqa: S608 - fixed column list
    except PermissionError:
        raise BlockedError from None
    except (OSError, sqlite3.Error) as exc:
        msg = f"Chrome's cookie database cannot be read: {type(exc).__name__}."
        raise HeinzelError(msg) from None
    return [
        ChromeCookie(host=item[0], expires=_expires(item[1], item[2] and item[3]), partitioned=bool(item[4]))
        for item in rows
        if isinstance(item[0], str)
    ]


def sites(folder: Path, now: float) -> tuple[dict[str, int], int]:
    """How many cookies an import would bring for each site, and how many it never brings; the Keychain is not asked.

    Raises:
        HeinzelError: As `read` does.
    """
    counts: dict[str, int] = {}
    skipped = 0
    for cookie in read(folder):
        site = site_of(cookie.host)
        if site is None or cookie.partitioned or (cookie.expires is not None and cookie.expires <= now):
            skipped += 1
            continue
        counts[site] = counts.get(site, 0) + 1
    return counts, skipped
