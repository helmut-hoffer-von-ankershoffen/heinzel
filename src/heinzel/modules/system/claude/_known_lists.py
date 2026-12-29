"""What each MCP server offers, remembered on disk, so that no answer waits for a server to say it again (ADR 0162).

One private file for each server: the names, descriptions and arguments of its tools, without any value its entry has as
a key, and when it said so. The file stands for the program or the address behind the entry: another one has no list
yet. It has a name that says nothing about the server. A file that is damaged, foreign or too large is no list, and the
server is asked again; so is one that hz cannot write.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import hashlib
import hmac
import json
import os
import secrets
import stat
import threading
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any, cast

from heinzel import HeinzelError
from heinzel.services.core._private_control import private_directory, private_read, private_write

LIMIT = 8 * 1024 * 1024
"""A server with a thousand tools needs one or two of these."""
KEEP = 30 * 86400.0
"""Seconds after which the list of a server nobody asked for is removed."""
_KEY = "key"


@dataclass(frozen=True)
class Known:
    """What one server offered, and when, by the clock on the wall."""

    listing: list[dict[str, Any]]
    taken: float
    entry: str = ""
    """Which entry it was asked with, made with the key: a value in it can change what a server offers."""

    @cached_property
    def letters(self) -> int:
        """How long the names, descriptions and forms of its tools are together."""
        return sum(
            len(json.dumps([tool.get(part) for part in ("name", "description", "inputSchema")]))
            for tool in self.listing
        )


class KnownLists:
    """The lists of one person's servers in `folder`; None remembers nothing."""

    def __init__(self, folder: Path | None) -> None:
        """Remember in `folder`."""
        self._folder = folder
        self._key: bytes | None = None
        self._read: dict[str, tuple[int, Known]] = {}
        self._lock = threading.Lock()

    def _stamp(self, what: str) -> str | None:
        """`what` made unreadable with a key that stays in the folder, for an argument may hold a secret."""
        if self._folder is None:
            return None
        if self._key is None:
            path = self._folder / _KEY
            try:
                self._key = private_read(path).encode()
            except (HeinzelError, OSError, ValueError):
                with contextlib.suppress(HeinzelError, OSError):
                    private_write(path, secrets.token_hex(32))
                    self._key = private_read(path).encode()
        return hmac.new(self._key, what.encode(), hashlib.sha256).hexdigest()[:40] if self._key is not None else None

    def _path(self, shape: str) -> Path | None:
        """The file for what `shape` stands for."""
        name = self._stamp(shape)
        return self._folder / f"{name}.json" if self._folder is not None and name is not None else None

    def is_of(self, known: Known, digest: str) -> bool:
        """Whether `known` was asked with the very entry `digest` stands for."""
        with self._lock:
            return known.entry == (self._stamp(digest) or "")

    def get(self, shape: str) -> Known | None:
        """What the server behind `shape` offered the last time it was asked."""
        with self._lock:
            path = self._path(shape)
            if path is None:
                return None
            try:
                changed = path.lstat().st_mtime_ns
                kept = self._read.get(path.name)
                if kept is not None and kept[0] == changed:
                    return kept[1]
                known = _known(_bytes(path))
            except (HeinzelError, OSError, ValueError, KeyError, TypeError):
                self._read.pop(path.name, None)
                return None
            self._read[path.name] = (changed, known)
            return known

    def put(self, shape: str, digest: str, listing: list[dict[str, Any]], taken: float) -> Known:
        """Remember what the server behind `shape` offered at `taken`, when it was asked with the entry of `digest`."""
        with self._lock:
            path, known = self._path(shape), Known(listing, taken, self._stamp(digest) or "")
            if path is not None:
                said = {"taken": taken, "entry": known.entry, "listing": listing}
                text = json.dumps(said, ensure_ascii=False, separators=(",", ":"))
                with contextlib.suppress(HeinzelError, OSError):  # a server also works where hz can't note it
                    _write(path, text.encode())
                    self._read[path.name] = (path.lstat().st_mtime_ns, known)
                _tidy(path.parent, taken)
        return known

    def forget(self, shape: str) -> None:
        """Remove the list of a server that is switched off or gone."""
        with self._lock:
            path = self._path(shape)
            if path is not None:
                self._read.pop(path.name, None)
                with contextlib.suppress(OSError):
                    path.unlink(missing_ok=True)


def _tidy(folder: Path, now: float) -> None:
    """Remove the lists nobody renewed for a month."""
    for path in folder.glob("*.json"):
        with contextlib.suppress(OSError):
            if now - path.lstat().st_mtime > KEEP:
                path.unlink(missing_ok=True)


def _known(data: bytes) -> Known:
    """The list in a file.

    Raises:
        ValueError: If it is none.
    """
    said = cast("dict[str, Any]", json.loads(data))
    rows = [cast("dict[str, Any]", row) for row in cast("list[object]", said["listing"]) if isinstance(row, dict)]
    if any(not isinstance(row.get("name"), str) for row in rows):
        msg = "A tool without a name"
        raise ValueError(msg)
    return Known(rows, float(said["taken"]), str(said["entry"]))


def _bytes(path: Path) -> bytes:
    """The content of an owner-only regular file.

    Raises:
        HeinzelError: If the folder is unsafe.
        ValueError: If the file is somebody else's, open to others, or too large.
    """
    private_directory(path.parent, create=False)
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_size > LIMIT:
            msg = "Not an owned private file"
            raise ValueError(msg)
        return handle.read(LIMIT + 1)


def _write(path: Path, data: bytes) -> None:
    """Replace a private file whole.

    Raises:
        HeinzelError: If the folder is unsafe.
    """
    if len(data) > LIMIT:
        return
    private_directory(path.parent)
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(8)}")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


read_owned, write_owned = _bytes, _write
"""The same for another list of names that is longer than a note."""

__all__ = ["Known", "KnownLists", "read_owned", "write_owned"]
