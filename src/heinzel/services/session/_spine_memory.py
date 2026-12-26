"""A journal that has not changed since hz verified it is not opened and parsed again (ADR 0049).

One chat turn asks for the same journals dozens of times. What was read holds as long as the file, its folder and the
store are the very ones that were checked: the same inodes, owner and permissions, and for the file the same size and
both its times. The index trusts a spine by such a stat, too. A file that was written a moment ago is read again, for
the clock of some file systems ticks slowly. If a journal went on, what was known counts only for the very bytes it came
from, by their hash, and only the new lines are parsed.

The words beside a journal never change; they are held the same way, as bytes, and whoever asks gets them parsed anew.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import hashlib
import os
import stat
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Final

from heinzel.services.session._session_io import PRIVATE_DIR, PRIVATE_FILE, follow, open_file
from heinzel.spec._session import SessionEvent, SessionRead

if TYPE_CHECKING:
    from hashlib import _Hash  # pyright: ignore[reportPrivateUsage]

type Key = tuple[str, str]
"""The root of a store and a session in it."""
type Stamp = tuple[int, int, int, int, int]
"""Device, inode, size and both times of a journal."""
type Seal = tuple[Stamp | tuple[int, int], ...]
"""The store, the folders in it and the file as they were when all was checked."""

MOST_BYTES: Final = 2 * 1024 * 1024
"""How long all remembered journals may be together; as parsed records they take about five times that."""
MOST_WORDS: Final = 1024 * 1024
"""How long all remembered bodies may be together."""
SETTLED: Final = 20_000_000
"""Nanoseconds after which a further write shows in a file's times, whatever the file system."""


@dataclass(frozen=True, slots=True)
class _Known:
    size: int
    digest: "_Hash"
    events: tuple[SessionEvent, ...]
    hashes: tuple[str, ...]
    confirmed: Stamp | None = None
    """The file about which the index said that nothing is wrong with it."""
    seal: Seal | None = None


@dataclass(frozen=True, slots=True)
class Spine:
    """What stands in a journal, the file it was read from, and whether the index has confirmed exactly this file."""

    read: SessionRead
    stamp: Stamp | None
    confirmed: bool


def _stamp(info: os.stat_result) -> Stamp:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _is_private(info: os.stat_result, kind: int, mode: int) -> bool:
    return (info.st_uid, info.st_mode) == (os.getuid(), kind | mode)


def _seal(*steps: str) -> Seal | None:
    """All that opening the last of `steps` through the ones before would check, asked by name, following no link.

    None if it would fail, or if the file was written so recently that a further write might not show in its times.
    """
    path, seen = "", list[Stamp | tuple[int, int]]()
    try:
        for step in steps[:-1]:
            path = f"{path}/{step}" if path else step
            info = os.lstat(path)
            if not _is_private(info, stat.S_IFDIR, PRIVATE_DIR):
                return None
            seen.append((info.st_dev, info.st_ino))
        info = os.lstat(f"{path}/{steps[-1]}")
    except OSError:
        return None
    if not _is_private(info, stat.S_IFREG, PRIVATE_FILE) or info.st_nlink != 1:
        return None
    if time.time_ns() - max(info.st_mtime_ns, info.st_ctime_ns) <= SETTLED:
        return None
    return (*seen, _stamp(info))


class _Held[Name, Thing]:
    """What was used last, up to `most` bytes of it."""

    def __init__(self, most: int) -> None:
        self._most = most
        self.size = 0
        self.things: OrderedDict[Name, tuple[int, Thing]] = OrderedDict()
        self._guard = threading.Lock()

    def _drop(self, name: Name) -> None:
        if (gone := self.things.pop(name, None)) is not None:
            self.size -= gone[0]

    def drop(self, name: Name) -> None:
        with self._guard:
            self._drop(name)

    def keep(self, name: Name, size: int, thing: Thing) -> None:
        with self._guard:
            self._drop(name)
            if size > self._most:
                return
            self.things[name] = size, thing
            self.size += size
            while self.size > self._most:
                self.size -= self.things.popitem(last=False)[1][0]

    def get(self, name: Name) -> Thing | None:
        with self._guard:
            if (found := self.things.get(name)) is None:
                return None
            self.things.move_to_end(name)
            return found[1]


class SpineMemory:
    """The journals this process read last, up to `most` bytes of them."""

    def __init__(self, most: int = MOST_BYTES) -> None:
        """Remember nothing yet."""
        self.held = _Held[Key, _Known](most)

    def unchanged(self, root: Path, session: str) -> SessionRead | None:
        """The journal, if it is still what was verified and confirmed; else None, and it has to be read."""
        known = self.held.get((str(root), session))
        if known is None or known.seal is None or _seal(str(root), session, "session.jsonl") != known.seal:
            return None
        return SessionRead(events=list(known.events), hashes=list(known.hashes))

    def scan(self, root: Path, session: str, folder: int) -> Spine:
        """Verify the chain in an open session folder as `_session_io.scan` does, parsing only lines not known yet.

        Raises:
            HeinzelError: If the journal is not a private regular file owned by this user.
        """
        key = str(root), session
        try:
            descriptor = open_file(folder, "session.jsonl", os.O_RDONLY)
        except FileNotFoundError:
            self.held.drop(key)
            return Spine(SessionRead(), None, confirmed=False)
        with os.fdopen(descriptor, "rb") as handle:
            stamp, known = _stamp(os.fstat(descriptor)), self.held.get(key)
            digest = hashlib.sha256()
            if known is not None:
                digest.update(handle.read(known.size))
                if digest.digest() != known.digest.digest():
                    handle.seek(0)
                    known, digest = None, hashlib.sha256()
            read, size = SessionRead(), 0
            if known is not None:
                read.events, read.hashes, size = list(known.events), list(known.hashes), known.size
            for line in follow(handle, read):
                digest.update(line)
                size += len(line)
        if known is None or size != known.size:
            known = _Known(size, digest, tuple(read.events), tuple(read.hashes))
            self.held.keep(key, size, known)
        spine = Spine(read, stamp, confirmed=read.problem is None and stamp == known.confirmed)
        if spine.confirmed:
            self.confirm(root, session, spine)
        return spine

    def confirm(self, root: Path, session: str, spine: Spine) -> None:
        """The index knows this file up to its last byte and finds nothing wrong with it."""
        key = str(root), session
        known = self.held.get(key)
        if known is None or spine.stamp is None or known.size != spine.stamp[2]:
            return
        seal = _seal(str(root), session, "session.jsonl")
        if seal is not None and seal[-1] != spine.stamp:
            seal = None
        self.held.keep(key, known.size, replace(known, confirmed=spine.stamp, seal=seal))

    def appended(self, root: Path, session: str, line: bytes, info: os.stat_result) -> None:
        """The index knows this further line, with which the file is as `info` says."""
        key = str(root), session
        known = self.held.get(key)
        if known is None or known.confirmed is None or known.size + len(line) != info.st_size:
            return
        event = SessionEvent.model_validate_json(line)
        if event.prev != (known.hashes[-1] if known.hashes else None):
            return
        digest = known.digest.copy()
        digest.update(line)
        events, hashes = (*known.events, event), (*known.hashes, hashlib.sha256(line).hexdigest())
        self.held.keep(key, info.st_size, _Known(info.st_size, digest, events, hashes, _stamp(info)))


type Body = tuple[str, str, str, str]
"""The store, the session, the name of the body and the hash it must have."""


@dataclass(frozen=True, slots=True)
class _Words:
    lines: tuple[bytes, ...]
    seal: Seal


class BodyMemory:
    """The immutable bodies this process read last, each for the one hash it was verified against."""

    def __init__(self, most: int = MOST_WORDS) -> None:
        """Remember nothing yet."""
        self.held = _Held[Body, _Words](most)

    @staticmethod
    def seal(body: Body) -> Seal | None:
        """The file as it is now: asked before it is read, for `keep`."""
        root, session, turn, _hash = body
        return _seal(root, session, "turns", f"{turn}.jsonl")

    def unchanged(self, body: Body) -> tuple[bytes, ...] | None:
        """The lines of a body, if its file is still the one that had this hash."""
        if (words := self.held.get(body)) is None:
            return None
        if self.seal(body) != words.seal:
            self.held.drop(body)  # expired, or no longer what it was: opening it says which
            return None
        return words.lines

    def keep(self, body: Body, lines: tuple[bytes, ...], seal: Seal | None) -> None:
        """Remember lines that had this hash, if the file is the same as before they were read."""
        if seal is not None and self.seal(body) == seal:
            self.held.keep(body, sum(map(len, lines)), _Words(lines, seal))
