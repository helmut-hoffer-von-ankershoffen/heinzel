"""What stands in the shared files, each with its version, and what of it changed since when (ADR 0246).

Another Mac asks only for what is new since a number. So hz keeps a list: a look compares it with the folder, and only
a file whose number, size or times are others is read again. A file counts as deleted only when the folder it was in
was read to its end and the file was not there. What can't be read, or is only in iCloud, stays as it was last known.

The list has a random name, and changes are counted under it. A list that came back from a backup would count numbers a
second time, and a new text would look older than one the other Macs have. So it takes a new name then. It finds out in
three ways: its file is another one on the disk; the random tag of a number is not the one another Mac remembers; or
another Mac knows of a higher number. Only what was changed here since the last tag both know counts as changed anew.

Nothing here writes into the folder. A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._space_record",
    "heinzel.modules.heinzel._thing_folder",
    "heinzel.modules.heinzel._this_workspace",
]

import contextlib
import fcntl
import hashlib
import json
import os
import sqlite3
import stat
import time
from collections.abc import Callable, Generator, Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from secrets import token_hex
from typing import Final, NamedTuple

from heinzel import HeinzelError
from heinzel.modules.heinzel._file_versions import Entry, changed_here
from heinzel.modules.heinzel._space_record import mark_on
from heinzel.modules.heinzel._thing_folder import DEEPEST, is_here, is_hidden, opened_below
from heinzel.modules.heinzel._this_workspace import same_name

MOST_NAMES: Final = 100_000
EMPTIED: Final = 5
"""When more than this many are all gone at once, somebody moved or emptied the folder; that deletes nothing until they
are back or the person says that they are to be deleted."""
_TABLES: Final = """
CREATE TABLE IF NOT EXISTS list (name TEXT NOT NULL, number INTEGER NOT NULL, ino INTEGER NOT NULL,
  latest REAL NOT NULL, emptied INTEGER NOT NULL) STRICT;
CREATE TABLE IF NOT EXISTS file (key TEXT PRIMARY KEY, path TEXT NOT NULL, version TEXT NOT NULL, sha256 TEXT,
  size INTEGER NOT NULL, at REAL NOT NULL, mac TEXT NOT NULL, by TEXT NOT NULL, mark INTEGER NOT NULL,
  number INTEGER NOT NULL, seen TEXT NOT NULL, noted REAL NOT NULL) STRICT;
CREATE TABLE IF NOT EXISTS tag (number INTEGER PRIMARY KEY, tag TEXT NOT NULL) STRICT;
CREATE INDEX IF NOT EXISTS file_number ON file (number);
"""
_FIELDS: Final = "path, version, sha256, size, at, mac, by, mark"
TAG: Final = 8
"""Letters of the random tag of one number."""
_MOST_TAGS: Final = 20_000
"""Numbers that one page goes on by at most."""
_UNKNOWN: Final = float("inf")
"""In place of a time that can't be right: whatever is asked, it was later."""
_UNREAD: Final = "The list of the shared files can't be used now"

type Print = tuple[int, int, int, int]
"""Number, size and times of a file on the disk: while they are the same, so is what is in it."""


@dataclass(slots=True)
class _Walk:
    """What stands in the folder now."""

    files: dict[str, tuple[str, Print]] = field(default_factory=dict[str, tuple[str, Print]])
    """By the name a Mac takes for the same."""
    unread: set[str] = field(default_factory=set[str])
    """Files and folders, by that name, of which hz can't say what they are now."""
    twice: list[str] = field(default_factory=list[str])
    """Files whose name a Mac takes for that of another one; they stay here."""
    whole: bool = True


@dataclass(frozen=True, slots=True)
class Looked:
    """What a look found."""

    changed: list[Entry]
    whole: bool
    """False with more files than hz names; then nothing counts as deleted."""
    unread: int
    """How many files and folders could not be read, or are only in iCloud."""
    twice: list[str]
    emptied: bool
    """Whether all of them were gone at once: until they are back nothing is noted as deleted."""


class Page(NamedTuple):
    """A part of what changed since a number."""

    name: str
    """Of this list; with another one the numbers mean nothing, and whoever asks begins at 0."""
    entries: list[Entry]
    begins: int
    """The number after which this page begins: the one that was asked for, or 0."""
    tags: str
    """The tag of each number from there on, also of those that were replaced since, in one word."""
    more: bool
    restored: bool = False
    """The tag that was asked with is not the one here: this list came back from a backup (`compare`)."""

    @property
    def number(self) -> int:
        """What to ask from the next time, with the last tag."""
        return self.begins + len(self.tags) // TAG


class SharedList:
    """The list of one shared folder."""

    def __init__(
        self,
        folder: Path,
        file: Path,
        *,
        by: str,
        mark: Callable[[str], int] = lambda _path: 0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        """`by`: what this Mac is called. `mark`: whose words hz knows to be in a file, by its path."""
        self._folder, self._file, self._by, self._mark, self._clock = folder, file, by, mark, clock

    # Looking ----------------------------------------------------------------------------------------------------------

    def look(self, *, deleted: bool = False) -> Looked:
        """Note what is different in the folder since the last time.

        `deleted`: the person says that what was gone all at once is to be deleted.

        Raises:
            HeinzelError: If the folder or the list can't be read: that is not the same as an empty one.
        """
        with self._alone():
            with self._open() as db:
                name = _name(db)
                emptied = bool(db.execute("SELECT emptied FROM list").fetchone()[0])
                rows = db.execute(f"SELECT key, seen, {_FIELDS} FROM file").fetchall()  # noqa: S608 - names of ours
            known = {row[0]: row for row in rows}
            walk = self._walk()
            there = {row[0] for row in rows if row[4] is not None}
            changed, prints = list[Entry](), dict[str, str]()
            for key, (path, now) in walk.files.items():
                row = known.get(key)
                if row is not None and row[1] == str(now) and row[2] == path:
                    continue  # and nothing else is looked at: this is nearly always the case
                before = _entry(row[2:]) if row is not None else None
                if (read := self._read(path, now)) is None:
                    walk.unread.add(key)
                    continue
                digest, mark = read
                prints[key] = str(now)
                if before is not None and (before.path, before.sha256) == (path, digest):
                    if mark > before.mark:
                        changed.append(changed_here(before, name, replace(before, mark=mark, by=self._by)))
                    continue  # it was only touched
                at = max(0.0, min(now[2] / 1e9, self._clock()))  # some files say they are from the year 2099
                entry = Entry(path, {}, digest, now[1], at, name, self._by, mark)
                changed.append(changed_here(before, name, entry))
            gone = [key for key in there - walk.files.keys() if walk.whole and not self._unread(key, walk.unread)]
            emptied = emptied or (len(gone) > EMPTIED and len(gone) == len(there) and not walk.files)
            emptied = emptied and bool(gone or not walk.whole or walk.unread) and not deleted
            for key in [] if emptied else gone:
                before = _entry(known[key][2:])
                now_gone = replace(before, sha256=None, size=0, at=self._clock(), mac=name, by=self._by)
                changed.append(changed_here(before, name, now_gone))
                prints[key] = ""
            self._note(changed, prints, emptied=emptied)
        return Looked(changed, walk.whole, len(walk.unread), walk.twice, emptied)

    @staticmethod
    def _unread(key: str, unread: set[str]) -> bool:
        parts = key.split("/")
        return any("/".join(parts[:many]) in unread for many in range(1, len(parts) + 1))

    def _walk(self) -> _Walk:
        """Every plain file that may go to another Mac.

        Raises:
            HeinzelError: If the folder itself can't be read.
        """
        walk, left = _Walk(), [tuple[str, ...]()]
        while left:
            above = left.pop()
            try:
                with opened_below(self._folder, above) as here, os.scandir(here) as entries:
                    for each in sorted(entries, key=lambda one: one.name):
                        self._seen(walk, left, above, each)
            except OSError as exc:
                if not above:
                    msg = f"The shared files can't be read: {exc.strerror or type(exc).__name__}"
                    raise HeinzelError(msg) from exc
                walk.unread.add(same_name("/".join(above)))
            if not walk.whole:
                break
        return walk

    @staticmethod
    def _seen(walk: _Walk, left: list[tuple[str, ...]], above: tuple[str, ...], each: "os.DirEntry[str]") -> None:
        if is_hidden(each.name):
            return
        path = "/".join((*above, each.name))
        key = same_name(path)
        try:
            info = each.stat(follow_symlinks=False)
        except FileNotFoundError:
            return
        except OSError:
            walk.unread.add(key)
            return
        if stat.S_ISDIR(info.st_mode):
            if len(above) < DEEPEST and each.name.isprintable():
                left.append((*above, each.name))
            else:
                walk.unread.add(key)
        elif stat.S_ISREG(info.st_mode):
            if not each.name.isprintable() or not is_here(info):
                walk.unread.add(key)
            elif key in walk.files:
                walk.twice.append(path)
            elif len(walk.files) >= MOST_NAMES:
                walk.whole = False
            else:
                walk.files[key] = path, (info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    def _read(self, path: str, now: Print) -> tuple[str, int] | None:
        """The hash of a file and its mark; None when it can't be read, or is being written just now."""
        *above, name = path.split("/")
        try:
            with opened_below(self._folder, tuple(above)) as here:
                descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=here)
            with os.fdopen(descriptor, "rb") as file:
                digest = hashlib.file_digest(file, "sha256").hexdigest()
                mark = max(mark_on(file.fileno()), self._mark(path))
                info = os.fstat(file.fileno())
        except OSError:
            return None
        if not stat.S_ISREG(info.st_mode) or (info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns) != now:
            return None
        return digest, mark

    # The list ---------------------------------------------------------------------------------------------------------

    def since(self, name: str, number: int, tag: str = "", most: int = 1_000) -> Page:
        """What changed after `number`, the oldest first; all of it when `name` is not the name of this list.

        `tag`: what this list said the tag of that number is.

        Raises:
            HeinzelError: If the list can't be read.
        """
        with self._open() as db:
            mine = _name(db)
            after = number if name == mine else 0
            if after and _tags(db, after - 1, after) != tag:
                return Page(mine, [], after, "", more=False, restored=True)
            last = int(db.execute("SELECT number FROM list").fetchone()[0])
            end = min(last, after + _MOST_TAGS)
            rows = db.execute(
                f"SELECT number, {_FIELDS} FROM file WHERE number > ? AND number <= ? ORDER BY number LIMIT ?",  # noqa: S608 - names of ours
                (after, end, most + 1),
            ).fetchall()
            if len(rows) > most:
                end = int(rows[most - 1][0])
            return Page(mine, [_entry(row[1:]) for row in rows[:most]], after, _tags(db, after, end), more=end < last)

    def compare(self, name: str, begins: int, tags: str) -> int | None:
        """Find the last number this list and another Mac have in common, and take a new name after it.

        `begins`, `tags`: what that Mac remembers of the list of this name, as in a page. None when they have nothing
        in common in there: then it asks again with older ones. With `begins` 0 there is always an answer.

        Raises:
            HeinzelError: If the list can't be read or written.
        """
        with self._alone(), self._open() as db:
            if name != _name(db):
                return 0  # it has a new name by now
            mine = _tags(db, begins, begins + len(tags) // TAG)
            same = 0
            while (part := tags[same : same + TAG]) and part == mine[same : same + TAG]:
                same += TAG
            if not same and begins:
                return None
            common = begins + same // TAG
            if same < len(tags):
                self._begin_anew(db, "number > ?", common)
            return common

    def heard(self, entries: Iterable[Entry]) -> bool:
        """Look at what another Mac has before any of it is taken; whether this list has to take a new name for it.

        More of this list's own changes than it knows of: then it came back from a backup, also when no tag said so
        because this Mac was never asked; whoever can compare the tags does that first. What was noted here later than
        such a change was changed since, and so was everything while the clock can't be trusted: two files are better
        than a lost one.

        Raises:
            HeinzelError: If the list can't be read or written.
        """
        with self._alone(), self._open() as db:
            name, since, now = _name(db), list[tuple[str, float]](), self._clock()
            for entry in entries:
                if (known := entry.version.get(name)) is None:
                    continue
                key = same_name(entry.path)
                row = db.execute("SELECT version, sha256 FROM file WHERE key = ?", (key,)).fetchone()
                if known > (json.loads(row[0]).get(name, 0) if row is not None else 0):
                    since.append((key, self._after(row, entry, now)))
            if since:
                self._begin_anew(db, "key = ? AND noted > ?", *since[0])
                new = _name(db)
                for each in since[1:]:
                    self._count(db, new, "key = ? AND noted > ?", *each)
        return bool(since)

    @staticmethod
    def _after(row: tuple[str, str | None] | None, entry: Entry, now: float) -> float:
        """The time after which a file that was noted here was changed since `entry`."""
        if row is None or row[1] == entry.sha256:
            return _UNKNOWN  # nothing here can be lost
        return entry.at if now >= entry.at else -1.0

    def _begin_anew(self, db: sqlite3.Connection, which: str, *values: str | float) -> None:
        """Take a new name, and count what fits `which` as changed once more, under that name."""
        name = token_hex(16)
        db.execute("UPDATE list SET name = ?", (name,))
        self._count(db, name, which, *values)

    @staticmethod
    def _count(db: sqlite3.Connection, name: str, which: str, *values: str | float) -> None:
        rows = db.execute(f"SELECT key, version FROM file WHERE {which} ORDER BY number", values).fetchall()  # noqa: S608 - words of ours
        for key, version in rows:
            counted = json.dumps({**json.loads(version), name: 1}, sort_keys=True)
            db.execute(
                "UPDATE file SET version = ?, mac = ?, number = ? WHERE key = ?", (counted, name, _next(db), key)
            )

    def entry(self, path: str) -> Entry | None:
        """What is known of the file with this name, or one a Mac takes for the same; also once it is deleted.

        Raises:
            HeinzelError: If the list can't be read.
        """
        with self._open() as db:
            row = db.execute(f"SELECT {_FIELDS} FROM file WHERE key = ?", (same_name(path),)).fetchone()  # noqa: S608 - names of ours
        return _entry(row) if row is not None else None

    def _note(self, changed: list[Entry], prints: Mapping[str, str], *, emptied: bool) -> None:
        now = self._clock()
        with self._open() as db:
            db.execute("UPDATE list SET emptied = ? WHERE emptied != ?", (emptied, emptied))
            if changed:
                latest = float(db.execute("SELECT latest FROM list").fetchone()[0])
                db.execute("UPDATE list SET latest = ?", (max(now, latest),))
                now = now if now >= latest else _UNKNOWN  # somebody set the clock back
            for entry in changed:
                key = same_name(entry.path)
                db.execute(
                    "INSERT OR REPLACE INTO file VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?)",
                    (
                        key,
                        entry.path,
                        json.dumps(dict(entry.version), sort_keys=True),
                        entry.sha256,
                        entry.size,
                        entry.at,
                        entry.mac,
                        entry.by,
                        entry.mark,
                        _next(db),
                        now,
                    ),
                )
            db.executemany("UPDATE file SET seen = ? WHERE key = ?", [(seen, key) for key, seen in prints.items()])

    @contextlib.contextmanager
    def _alone(self) -> Generator[None]:
        """One look at a time, in whichever process; who only asks the list does not wait for it.

        Yields:
            Nothing.

        Raises:
            HeinzelError: If that can't be made sure.
        """
        try:
            self._file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            how = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW
            handle = os.open(self._file.with_name(f"{self._file.name}.lock"), how, 0o600)
        except OSError as exc:
            raise HeinzelError(_UNREAD) from exc
        try:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield
        finally:
            os.close(handle)

    @contextlib.contextmanager
    def _open(self) -> Generator[sqlite3.Connection]:
        """The list within one transaction.

        Yields:
            The open list; what is written counts once the block ends well.

        Raises:
            HeinzelError: If it can't be read or written.
        """
        try:
            self._file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.close(os.open(self._file, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600))
            with contextlib.closing(sqlite3.connect(self._file, timeout=20, isolation_level=None)) as db:
                db.executescript(_TABLES)
                db.execute("BEGIN IMMEDIATE")
                here = self._file.stat(follow_symlinks=False).st_ino
                if (row := db.execute("SELECT ino FROM list").fetchone()) is None:
                    db.execute("INSERT INTO list VALUES (?, 0, ?, 0, 0)", (token_hex(16), here))
                elif row[0] != here:  # it was copied here: from a backup, or from another Mac
                    db.execute("UPDATE list SET name = ?, ino = ?", (token_hex(16), here))
                yield db
                db.execute("COMMIT")
        except (sqlite3.Error, OSError) as exc:
            raise HeinzelError(_UNREAD) from exc


def _name(db: sqlite3.Connection) -> str:
    return str(db.execute("SELECT name FROM list").fetchone()[0])


def _next(db: sqlite3.Connection) -> int:
    """The number of one more change, with a tag of its own."""
    number = int(db.execute("UPDATE list SET number = number + 1 RETURNING number").fetchone()[0])
    db.execute("INSERT OR REPLACE INTO tag VALUES (?, ?)", (number, token_hex(TAG // 2)))
    return number


def _tags(db: sqlite3.Connection, after: int, last: int) -> str:
    rows = db.execute("SELECT tag FROM tag WHERE number > ? AND number <= ? ORDER BY number", (after, last))
    return "".join(str(row[0]) for row in rows)


def _entry(row: tuple[str, str, str | None, int, float, str, str, int]) -> Entry:
    path, version, sha256, size, at, mac, by, mark = row
    return Entry(path, json.loads(version), sha256, size, at, mac, by, mark)


__all__ = ["EMPTIED", "MOST_NAMES", "TAG", "Looked", "Page", "SharedList"]
