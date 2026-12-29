"""What hz knows of the files of a folder that Heinzels change by commands: who changed which, and what it was before.

A command does not say what it changes. So hz looks at the folder before the first one starts and after each one ends,
and keeps a copy of every file it finds new or changed; on a Mac's disk a copy takes no room until one of the two is
written. What a file was before a change stays for 30 days, and its person can bring it back (ADR 0224). That it was
changed, when and by whom stays in the list for good (ADR 0242).

A file also carries whose words may be in it. `GIVEN`: a command wrote it that had seen what its person gave this
Heinzel, such as a folder of theirs. `STRANGER`: one that had read a stranger's words or had the network, or the file
came from the web. The mark stays with the file when it is moved, and with a copy the Finder makes.

hz never follows a link in here, for a command could have made it: each folder and file is opened from the one above
it, without links on the way.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import errno
import hashlib
import json
import os
import sqlite3
import stat
import sys
import time
from collections.abc import Callable, Collection, Generator, Iterable, Iterator, Sequence
from pathlib import Path
from secrets import token_hex
from typing import Final, NamedTuple

from heinzel import HeinzelError
from heinzel.modules.heinzel._space_changes import (
    FITS,
    OLDER,
    SINCE,
    YOU,
    Change,
    Looked,
    Newest,
    Page,
    Runs,
    State,
    What,
    Whose,
    change_of,
    fitting,
    older,
    to_replace,
    whose_of,
)
from heinzel.modules.heinzel._space_maker import NO_LINKS as _NO_LINKS
from heinzel.modules.heinzel._space_maker import UNSURE, Doubts, Maker, above_of, as_seen, is_unlisted, names_somebody

KEPT_DAYS: Final = 30
LARGE: Final = 10 * 1024 * 1024
"""A larger file is only noted."""
MOST_KEPT: Final = 20_000
"""With more files than this hz notes what changed and keeps no copies."""
MOST_SEEN: Final = 100_000
"""With more than this it doesn't look any further, and says so."""
_COPIED: Final = 200 * 1024 * 1024
"""The most bytes one look copies where a disk can't share them between two files."""
_LONGEST: Final = 1000
"""Bytes of a whole path; macOS opens none of 1,024."""
_NAMED: Final = 300
"""The most places one fence closes one by one; then the folders they are in are closed."""
RECORDS: Final = "heinzel-space"
"""In hz's state folder: one folder for each folder it looks at."""
NOBODY: Final = ("", "", "")
"""In place of a command whose chat was deleted."""
GIVEN: Final = 1
STRANGER: Final = 2
_MARK: Final = b"dev.heinzel.outside"
_FROM_THE_WEB: Final = b"com.apple.quarantine"
"""What a browser or a mail program leaves on a file it saved."""
_NO_COPIES: Final = 2
"""In a list whose last look kept no copies."""
_TABLES: Final = """
-- Of a change, `outside` is the mark of what the file was before, and `since` the one it has from then on.
CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, ino INTEGER, size INTEGER, mtime INTEGER, ctime INTEGER,
  copy TEXT, outside INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS changes (number INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, what TEXT NOT NULL,
  path TEXT NOT NULL, size INTEGER, copy TEXT, outside INTEGER NOT NULL, whose TEXT NOT NULL, since INTEGER);
CREATE INDEX IF NOT EXISTS changes_at ON changes (at);
CREATE TABLE IF NOT EXISTS came (at REAL NOT NULL, outside INTEGER NOT NULL);
"""


class _Row(NamedTuple):
    ino: int
    size: int
    mtime: int
    ctime: int
    copy: str | None
    outside: int


class _By(NamedTuple):
    """Whose a change is, and when a look found it."""

    db: sqlite3.Connection
    at: float
    whose: Sequence[Whose]
    said: str


_SHUT: Final = _Row(0, 0, 0, 0, None, STRANGER)
"""How a folder stands in the list that hz can't see into: as one with a stranger's words."""


def _came_since(db: sqlite3.Connection, at: float) -> int:
    """The mark of what has come into the folder since then, at worst."""
    return int(db.execute("SELECT max(outside) FROM came WHERE at >= ?", (at,)).fetchone()[0] or 0)


class _Mac:
    """Two calls Python has no name for; elsewhere files are copied and carry no mark of their own."""

    def __init__(self) -> None:
        self._lib = None
        if str(sys.platform) == "darwin":
            import ctypes  # noqa: PLC0415 - only for a folder with commands

            lib = ctypes.CDLL(None, use_errno=True)
            number, text, many = ctypes.c_int, ctypes.c_char_p, ctypes.c_size_t
            lib.fclonefileat.argtypes = [number, number, text, ctypes.c_uint32]
            lib.fgetxattr.argtypes = [number, text, ctypes.c_void_p, many, ctypes.c_uint32, number]
            lib.fgetxattr.restype = ctypes.c_ssize_t
            lib.fsetxattr.argtypes = [number, text, text, many, ctypes.c_uint32, number]
            self._lib, self._byte = lib, ctypes.c_char

    def clone(self, file: int, place: Path) -> bool:
        if self._lib is None or self._lib.fclonefileat(file, -2, os.fsencode(place), 0) != 0:
            return False
        if sys.platform == "darwin":
            os.chflags(place, 0)  # a copy of a locked file is locked as well, and hz could never remove it
        return True

    def marked(self, file: int) -> int:
        """The mark a file carries itself; whatever hz can't read counts as a stranger's."""
        lib, said = self._lib, bytearray(1)
        if lib is None:
            return 0
        if lib.fgetxattr(file, _FROM_THE_WEB, None, 0, 0, 0) >= 0:
            return STRANGER
        if lib.fgetxattr(file, _MARK, None, 0, 0, 0) < 0:
            return 0
        lib.fgetxattr(file, _MARK, (self._byte * 1).from_buffer(said), 1, 0, 0)
        return GIVEN if bytes(said) == b"1" else STRANGER

    def mark(self, file: int, how: int) -> None:
        if self._lib is not None:
            self._lib.fsetxattr(file, _MARK, str(how).encode(), 1, 0, 0)

    def from_the_web(self, file: int) -> bool:
        """Leave the sign a browser leaves on a file it saved; whether it is there now."""
        if self._lib is None:
            return False
        sign = f"0081;{int(time.time()):x};Heinzel;".encode()
        return self._lib.fsetxattr(file, _FROM_THE_WEB, sign, len(sign), 0, 0) == 0 and self.marked(file) == STRANGER


def mark_on(file: int) -> int:
    """Whose words an open file says itself that it holds."""
    return _Mac().marked(file)


def from_the_web(file: int) -> bool:
    """Mark an open file as one from the web, for macOS and for hz; False where that can't be done."""
    return _Mac().from_the_web(file)


def from_outside(file: int) -> bool:
    """Whether an open file says that it came from the web, or from a command that had read a stranger's words."""
    return _Mac().marked(file) == STRANGER


class SpaceRecord:
    """The files of one folder, as hz saw them last, and every change since."""

    def __init__(
        self, folder: Path, own: Path, runs: Callable[[], Iterable[Runs]] = tuple, *, copies: bool = True
    ) -> None:
        """`folder`: where Heinzels work, with links followed. `own`: a folder of hz for its copies and its list.

        `runs`: the commands that may write into it now. Every look asks, whoever looks and why: else what such a
        command wrote so far would be noted as nobody's and without a mark.
        `copies`: whether to keep what a file was. Not in a folder that a person gave only to be read: nothing is
        changed there, and a file they delete must not live on with hz.
        """
        self._keeps = copies
        self.folder, self._own, self._copies, self._runs = folder, own, own / "copies", runs
        self._mac = _Mac()

    # Looking ----------------------------------------------------------------------------------------------------------

    def look(self, whose: Sequence[Whose] = (), *, outside: int = 0) -> Looked:
        """Find what is different since the last look, and note it as done by `whose` and by the commands that run.

        `outside`: whose words they may have written; whatever they made or changed gets that mark. So does what they
        wrote while a marked file came in from somewhere else, for they may have read it.
        """
        with self._list() as db:
            known = {str(row[0]): _Row(*row[1:7]) for row in db.execute("SELECT * FROM files")}
            by_a_tool = outside if any(not each.command for each in whose) else 0  # commands tell each other (`beside`)
            state = db.execute("PRAGMA application_id").fetchone()[0]
            first = not state  # an empty folder is a first look too
            seen, whole, shut, twice = self._walk()
            running = list(self._runs())  # after the walk: one is written down before it starts
            whose = [*whose, *(each.whose for each in running if each.whose not in whose)]
            outside = max([outside, *(max(each.outside, _came_since(db, each.since)) for each in running)])
            by_number = {row.ino: path for path, row in known.items()}
            if any(row == _SHUT and path not in shut for path, row in known.items()):
                outside = by_a_tool = STRANGER  # hz sees now what somebody had kept from it
            now, room = time.time(), _COPIED
            came = 0 if first else max(self._came(seen, known), STRANGER if shut - known.keys() else 0)
            outside = max(outside, came if whose else 0)
            if came or (
                by_a_tool and not first and any(known.get(path, ())[:4] != found for path, found in seen.items())
            ):
                db.execute("INSERT INTO came VALUES (?, ?)", (now, max(came, by_a_tool)))
            changes, doubts = list[Change](), Doubts(db)
            by = _By(db, now, whose, json.dumps(whose))
            for path, found in seen.items():
                before, keep = known.get(path), self._keeps and len(seen) <= MOST_KEPT and not is_unlisted(path)
                still = before is not None and before[:4] == found
                missed = doubts.missed(path, new=before is None and not first)
                if still and not (keep and state == _NO_COPIES):  # else a command may change it from now on
                    doubts.sees(path)
                    continue
                moved, had = known.get(by_number.get(found[0], "")), before.outside if before else 0
                marked = had if still else max(outside, had, moved.outside if moved else 0)
                row, room = self._taken(path, found, marked, room, keep=keep)
                if row is None:
                    continue  # it is gone again, or no plain file any more
                db.execute("INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?, ?, ?, ?)", (path, *row))
                doubts.sees(path)
                if first or still or is_unlisted(path):
                    continue
                if before is not None and self._same(before, row):
                    # As long and as old as before: without two copies to compare it may be another one all the same.
                    doubts.about(path, so=bool(whose or missed) and None in {before.copy, row.copy})
                    continue
                what: What = "made" if before is None else "changed"
                changes.append(self._note(by, what, path, row.size, before, row.outside))
                doubts.ends(changes[-1], unsure=missed and not whose)
            db.executemany(
                "INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?, ?, ?, ?)", ((path, *_SHUT) for path in shut)
            )
            away = known.keys() - seen.keys() - shut
            left = {path for path in away if not whole or any(above in shut for above in above_of(path))}
            doubts.misses(left | twice if whose else twice)
            changes += self._gone(by, {path: known[path] for path in away - left}, doubts)
            db.execute(f"PRAGMA user_version = {int(not whole)}")
            db.execute(f"PRAGMA application_id = {1 if self._keeps else _NO_COPIES}")
            if changes or first:
                self._tidy(db, now)
        return Looked(sorted(changes, key=lambda each: each.path), whole)

    def _gone(self, by: _By, files: dict[str, _Row], doubts: Doubts) -> list[Change]:
        """Note that these are no longer there."""
        found = list[Change]()
        for path, was in files.items():
            doubts.sees(path)
            by.db.execute("DELETE FROM files WHERE path = ?", (path,))
            if not is_unlisted(path) and was != _SHUT:
                found.append(self._note(by, "removed", path, None, was, was.outside))
                doubts.ends(found[-1])
        return found

    def _came(self, seen: dict[str, tuple[int, int, int, int]], known: dict[str, _Row]) -> int:
        """The mark of the files that carry one and were not known to do so: whose words came in since the last look."""
        worst = 0
        for path, found in seen.items():
            before = known.get(path)
            if before is not None and (before[:4] == found or before.outside == STRANGER):
                continue
            with contextlib.suppress(OSError):
                file = os.open(self.folder / path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC | _NO_LINKS)
                try:
                    had = self._mac.marked(file)
                finally:
                    os.close(file)
                worst = max(worst, had if before is None or had > before.outside else 0)
        return worst

    @staticmethod
    def _note(  # noqa: PLR0913, PLR0917 - one line of the list
        by: _By, what: What, path: str, size: int | None, before: _Row | None, outside: int
    ) -> Change:
        copy = before.copy if before is not None else None
        made = by.db.execute(
            "INSERT INTO changes (at, what, path, size, copy, outside, whose, since) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (by.at, what, path, size, copy, before.outside if before is not None else 0, by.said, outside),
        )
        return Change(made.lastrowid or 0, by.at, what, path, size, copy is not None, outside, tuple(by.whose))

    def _same(self, before: _Row, now: _Row) -> bool:
        """Whether only something about the file is different, such as when it was touched, and not what is in it."""
        if before.size != now.size:
            return False
        if before.copy is None or now.copy is None:
            return before.mtime == now.mtime and before.ino == now.ino
        try:
            with (self._copies / before.copy).open("rb") as old, (self._copies / now.copy).open("rb") as new:
                while (part := old.read(1 << 16)) == new.read(1 << 16):
                    if not part:
                        return True
        except OSError:
            pass
        return False

    def _walk(self) -> tuple[dict[str, tuple[int, int, int, int]], bool, set[str], set[str]]:
        """Every plain file with its number, size and times; whether that is all; the folders hz can't see into.

        Such a folder is one that nobody may open, or one so deep that its files have no name macOS takes. Last the
        files with a second name (`ln`): whoever has that one changes them from elsewhere.
        """
        found, left = dict[str, tuple[int, int, int, int]](), [""]
        shut, twice = set[str](), set[str]()
        while left:
            above = left.pop()
            try:
                opened = os.open(self.folder / above, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | _NO_LINKS)
            except OSError as exc:
                if above and exc.errno not in {errno.ENOENT, errno.ENOTDIR, errno.ELOOP}:
                    shut.add(above)
                continue
            try:
                with os.scandir(opened) as entries:
                    for entry in entries:
                        path = f"{above}/{entry.name}" if above else entry.name
                        if len(os.fsencode(self.folder / path)) > _LONGEST:
                            shut.add(above)
                            continue
                        try:
                            about = entry.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        if stat.S_ISDIR(about.st_mode):
                            left.append(path)
                        elif stat.S_ISREG(about.st_mode):
                            if len(found) >= MOST_SEEN:
                                return found, False, shut, twice
                            twice |= {path} if about.st_nlink > 1 else set()
                            found[path] = (about.st_ino, about.st_size, about.st_mtime_ns, about.st_ctime_ns)
            finally:
                os.close(opened)
        return found, True, shut, twice

    def _taken(
        self, path: str, found: tuple[int, int, int, int], marked: int, room: int, *, keep: bool
    ) -> tuple[_Row | None, int]:
        """The file as it is now, with a copy if there is to be one; and how many bytes may still be copied."""
        try:
            file = os.open(self.folder / path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC | _NO_LINKS)
        except PermissionError:
            return _Row(*found, None, marked), room  # nobody may read it, so hz can't keep it either
        except OSError:
            return None, room
        try:
            about = os.fstat(file)
            if not stat.S_ISREG(about.st_mode):
                return None, room
            had = self._mac.marked(file)
            if marked > had:
                self._mac.mark(file, marked)
            copy: str | None = None
            if keep and about.st_size <= LARGE:
                copy = token_hex(12)
                if not self._mac.clone(file, self._copies / copy):
                    if about.st_size <= room and self._copied(file, copy):
                        room -= about.st_size
                    else:
                        copy = None
            about = os.fstat(file)
        finally:
            os.close(file)
        return _Row(about.st_ino, about.st_size, about.st_mtime_ns, about.st_ctime_ns, copy, max(marked, had)), room

    def _copied(self, file: int, copy: str) -> bool:
        place = self._copies / copy
        try:
            with os.fdopen(os.dup(file), "rb") as old, place.open("xb") as new:
                left = LARGE
                while left > 0 and (part := old.read(1 << 20)):
                    new.write(part)
                    left -= len(part)
        except OSError:
            place.unlink(missing_ok=True)
            return False
        return True

    # What is known ----------------------------------------------------------------------------------------------------

    def made_by(self, session: str, commands: Collection[str], heard: int) -> frozenset[str]:
        """The files that these commands of one Heinzel made, and nobody else has changed or could have by now.

        `heard`: only those with a mark up to this one. A page it saved is new to it until it has heard such words.
        """
        with self._list() as db:
            rows = db.execute("SELECT path, what, whose FROM changes ORDER BY number").fetchall()
            known = {str(row[0]) for row in db.execute("SELECT path FROM files WHERE outside <= ?", (heard,))}
        theirs = dict[str, bool]()
        for path, what, said in rows:
            whose = whose_of(said)
            did = bool(whose) and all(each.session == session and each.command in commands for each in whose)
            theirs[path] = did and (what == "made" or (what == "changed" and theirs.get(path, False)))
        return frozenset(path for path, all_theirs in theirs.items() if all_theirs and path in known)

    def closed(self, above: int = 0, but: Collection[str] = ()) -> tuple[Path, ...] | None:
        """The places with a mark higher than `above`, as few as they can be said in; None when it is nearly all.

        `but`: files that stay open all the same.

        A folder in which every file is marked is named as a whole, but never the folder itself.
        """
        with self._list() as db:
            if db.execute("PRAGMA user_version").fetchone()[0]:
                return None  # hz has not seen all of them
            rows = [
                (str(path), int(outside) > above and path not in but)
                for path, outside in db.execute("SELECT path, outside FROM files")
            ]
        clean = {up for path, outside in rows if not outside for up in above_of(path)}
        places = set[str]()
        for path, outside in rows:
            if outside:
                places.add(next((up for up in above_of(path) if up not in clean), path))
        if len(places) > _NAMED:
            places = {place.rpartition("/")[0] for place in places}
            places = {place for place in places if not any(up in places for up in above_of(place))}
        if "" in places or len(places) > _NAMED:
            return None
        return tuple(self.folder / place for place in sorted(places))

    def mark_of(self, path: str) -> int:
        """Whose words may be in this file."""
        with self._list() as db:
            row = db.execute("SELECT outside FROM files WHERE path = ?", (path,)).fetchone()
        return int(row[0]) if row else 0

    def marks_of(self, paths: Sequence[str]) -> dict[str, int]:
        """Whose words may be in each of these files that hz has noted."""
        with self._list() as db:
            rows = db.execute(
                "SELECT path, outside FROM files WHERE path IN (SELECT value FROM json_each(?))",
                (json.dumps([*paths]),),
            ).fetchall()
        return {str(path): int(mark) for path, mark in rows}

    def changes(self, most: int = 100) -> list[Change]:
        """What was changed in here, the newest first."""
        return self.page(Page(most))

    def page(self, wanted: Page) -> list[Change]:
        """A part of what was changed in here, the newest first."""
        with self._list() as db:
            rows = db.execute(
                f"SELECT number, at, what, path, size, copy, {SINCE}, whose FROM changes AS it "  # noqa: S608 - no word of it comes from outside
                f"WHERE {FITS} AND {OLDER}",
                (*fitting(db, wanted), *older(wanted)),
            ).fetchall()
        return [change_of(row) for row in rows]

    def made_with(self, gone: Change, size: int) -> list[Change]:
        """The files of this size that came in the very look that missed `gone`: one may be that file, moved."""
        with self._list() as db:
            rows = db.execute(
                f"SELECT number, at, what, path, size, copy, {SINCE}, whose FROM changes AS it "  # noqa: S608 - as above
                "WHERE at = ? AND what = 'made' AND size = ? ORDER BY number",
                (gone.at, size),
            ).fetchall()
        return [change_of(row) for row in rows]

    def looked(self) -> bool:
        """Whether hz ever looked at the files in here, as it does before the first command."""
        with self._list() as db:
            return db.execute("SELECT 1 FROM files LIMIT 1").fetchone() is not None

    def maker(self, path: str) -> Maker:
        """Who made this file what it is now.

        No Heinzel, where its person or another program changed it since. While a command may write in here, whatever
        no look has seen yet counts as its work.
        """
        try:
            now = (self.folder / path).stat(follow_symlinks=False)
        except OSError:
            return Maker()
        with self._list() as db:
            found, other = as_seen(db, path, now, self.folder / path, self._copies)
        if other and (whose := tuple(each.whose for each in self._runs())):
            return Maker(Change(0, now.st_mtime, "changed", path, now.st_size, False, GIVEN, whose))  # noqa: FBT003
        return found

    def names_somebody(self, path: str) -> bool:
        """Whether a Heinzel ever changed this file as far as hz knows here, or hz can't tell."""
        with self._list() as db:
            return names_somebody(db, path)

    def files(self, wanted: Page) -> list[Newest]:
        """The files something was done to, each once: by its newest change, the newest first."""
        with self._list() as db:
            rows = db.execute(
                # SQLite takes the other columns from the row that has the MAX.
                f"SELECT number, at, what, path, size, copy, {SINCE}, whose, made, changed, removed, "  # noqa: S608 - as above
                "EXISTS (SELECT 1 FROM changes AS other WHERE other.path = it.path AND other.number > it.number) "
                "FROM (SELECT MAX(number) AS number, at, what, path, size, copy, outside, since, whose, "
                "SUM(what = 'made') AS made, SUM(what = 'changed') AS changed, SUM(what = 'removed') AS removed "
                f"FROM changes WHERE {FITS} GROUP BY path) AS it WHERE {OLDER}",
                (*fitting(db, wanted), *older(wanted)),
            ).fetchall()
        return [
            Newest(
                change_of(row[:8]),
                made=row[8] - (row[2] == "made"),
                changed=row[9] - (row[2] == "changed"),
                removed=row[10] - (row[2] == "removed"),
                later=bool(row[11]),
            )
            for row in rows
        ]

    def brought_back(self, numbers: Sequence[int]) -> set[int]:
        """Which of these changes their person has undone."""
        with self._list() as db:
            rows = db.execute("SELECT whose FROM changes WHERE instr(whose, ?)", (f'["{YOU}"',)).fetchall()
        undone = {by.command for row in rows for by in whose_of(row[0]) if by.session == YOU}
        return {number for number in numbers if str(number) in undone}

    def states(self, number: int) -> tuple[Change, State, State]:
        """One change, and what the file was before and after it. Only copies are opened, never the folder.

        Raises:
            HeinzelError: If there is no such change.
        """
        fields = f"number, at, what, path, size, copy, {SINCE}, whose"
        with self._list() as db:
            row = db.execute(f"SELECT {fields} FROM changes AS it WHERE number = ?", (number,)).fetchone()  # noqa: S608 - no word of it comes from outside
            if row is None:
                msg = "hz knows of no such change"
                raise HeinzelError(msg)
            after = (
                db.execute(
                    "SELECT copy FROM changes WHERE path = ? AND number > ? ORDER BY number LIMIT 1", (row[3], number)
                ).fetchone()
                or db.execute("SELECT copy FROM files WHERE path = ?", (row[3],)).fetchone()
            )
            found = change_of(row)
            return (
                found,
                State(found.what != "made", self._kept(row[5]) if found.what != "made" else None),
                State(found.what != "removed", self._kept(after and after[0]) if found.what != "removed" else None),
            )

    def _kept(self, copy: str | None) -> bytes | None:
        try:
            return (self._copies / copy).read_bytes() if copy else None
        except OSError:
            return None

    def worst_since(self, at: float) -> int:
        """Whose words may be in what has come into the folder since then, at worst; hidden files count as well."""
        with self._list() as db:
            return _came_since(db, at)

    def comes(self, at: float) -> int:
        """The same with what no look has seen yet. It notes nothing and holds nobody up, so a look elsewhere may ask.

        Where hz can't tell, it is a stranger's.
        """
        try:
            there = f"{(self._own / 'space.sqlite').as_uri()}?mode=ro"
            with contextlib.closing(sqlite3.connect(there, uri=True)) as db:
                known = {str(row[0]): _Row(*row[1:7]) for row in db.execute("SELECT * FROM files")}
                if not db.execute("PRAGMA application_id").fetchone()[0]:
                    return STRANGER
                worst = _came_since(db, at)
        except (sqlite3.Error, OSError):
            return STRANGER
        seen, _, shut, _ = self._walk()
        return max(worst, self._came(seen, known), STRANGER if shut - known.keys() else 0)

    def mark_before(self, number: int) -> int:
        """The mark of what a file was before this change; 0 if hz knows of no such change."""
        with self._list() as db:
            row = db.execute("SELECT outside FROM changes WHERE number = ?", (number,)).fetchone()
        return int(row[0]) if row is not None else 0

    def restore(self, number: int) -> Change:
        """Bring back what a file was before this change; what stands there now is kept the same way.

        Raises:
            HeinzelError: If that is not kept, or something else has its place.
        """
        self.look()
        with self._list() as db:
            row = db.execute("SELECT path, copy, outside FROM changes WHERE number = ?", (number,)).fetchone()
        if row is None or row[1] is None:
            msg = f"What it was before is not kept; hz keeps it for {KEPT_DAYS} days, and only of files up to 10 MB"
            raise HeinzelError(msg)
        path, copy, outside = str(row[0]), str(row[1]), int(row[2])
        above, _, name = path.rpartition("/")
        try:
            self._folders(above)
            opened = os.open(self.folder / above, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | _NO_LINKS)
            try:
                new = f".{token_hex(6)}.heinzel"
                file = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=opened)
                with os.fdopen(file, "wb") as put:
                    put.write((self._copies / copy).read_bytes())
                    put.flush()
                    if outside:
                        self._mac.mark(file, outside)
                os.rename(new, name, src_dir_fd=opened, dst_dir_fd=opened)
            finally:
                os.close(opened)
        except OSError as exc:
            msg = f"“{path}” can't be brought back: {exc.strerror}"
            raise HeinzelError(msg) from exc
        mine = Whose(YOU, str(number), "brought back")
        found = [each for each in self.look([mine]).changes if each.path == path]
        return (
            found[0]
            if found
            else Change(number, time.time(), "changed", path, None, before=False, outside=outside, whose=())
        )

    def put(self, name: str, raw: bytes, whose: Whose, *, outside: int, over: str | None = None) -> str:
        """The same as `placed`; only where the file is now, in the folder.

        Raises:
            HeinzelError: If it can't be written, or somebody else changed what it is to replace.
        """
        return self.placed(name, raw, whose, outside=outside, over=over).path

    def placed(self, name: str, raw: bytes, whose: Whose, *, outside: int, over: str | None = None) -> Change:
        """Put a file into the folder and note it. It is there whole or not at all.

        `name`: with `/` for one in a folder below. If a file has that name, this one gets another.
        `outside`: whose words may be in it.
        `over`: the SHA-256 of the file it takes the place of, as it was last read; what that was is kept.

        Raises:
            HeinzelError: If it can't be written, or somebody else changed what it is to replace.
        """
        above, _, last = name.strip("/").rpartition("/")
        last = last if over is not None else last.lstrip(".") or "file"
        if any(part in {"", ".", ".."} or is_unlisted(part) for part in [*(above.split("/") if above else []), last]):
            msg = f"“{name}” is no name for a file here"
            raise HeinzelError(msg)
        self.look()  # what somebody else did since is noted as theirs, and kept; and a first look notes nothing
        try:
            self._folders(above)
            opened = os.open(self.folder / above, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | _NO_LINKS)
            try:
                last = self._written(opened, last, raw, outside, over)
            finally:
                os.close(opened)
        except OSError as exc:
            raise HeinzelError(not_written(name, exc)) from exc
        path = f"{above}/{last}" if above else last
        found = next((each for each in self.look([whose], outside=outside).changes if each.path == path), None)
        what: What = "made" if over is None else "changed"
        return found or Change(0, time.time(), what, path, len(raw), before=False, outside=outside, whose=(whose,))

    def _written(self, folder: int, name: str, raw: bytes, outside: int, over: str | None) -> str:
        """Write it beside its place under a hidden name, then give it its own in one step; that name.

        Raises:
            HeinzelError: If what it is to replace is another file now, or no name is free.
        """
        new = f".{token_hex(6)}.heinzel"
        how = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        try:
            with os.fdopen(os.open(new, how, 0o600, dir_fd=folder), "wb") as file:
                if outside:
                    self._mac.mark(file.fileno(), outside)
                file.write(raw)
                file.flush()
                if over is not None:
                    os.fchmod(file.fileno(), to_replace(folder, name, over))
            if over is not None:
                os.rename(new, name, src_dir_fd=folder, dst_dir_fd=folder)
                return name
            stem, dot, ending = name.rpartition(".")
            stem, ending = (stem, dot + ending) if stem else (name, "")
            for number in range(1, 1000):
                free = f"{stem}{ending}" if number == 1 else f"{stem} {number}{ending}"
                with contextlib.suppress(FileExistsError):
                    os.link(new, free, src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)
                    return free
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(new, dir_fd=folder)
        msg = f"There are too many files called “{name}” in this folder"
        raise HeinzelError(msg)

    def digest(self, path: str) -> str:
        """The SHA-256 of a file in the folder, for `over`; no link is followed.

        Raises:
            FileNotFoundError: If there is none.
            HeinzelError: If it can't be read.
        """
        try:
            with os.fdopen(os.open(self.folder / path, os.O_RDONLY | os.O_NONBLOCK | _NO_LINKS), "rb") as file:
                return hashlib.file_digest(file, "sha256").hexdigest()
        except FileNotFoundError:
            raise
        except OSError as exc:
            msg = f"“{path}” can't be read: {exc.strerror}"
            raise HeinzelError(msg) from exc

    def keeps(self, path: str) -> bool:
        """Whether hz has a copy of what this file is now, so that it can be brought back."""
        self.look()
        with self._list() as db:
            row = db.execute("SELECT copy FROM files WHERE path = ?", (path,)).fetchone()
        return row is not None and row[0] is not None

    def _folders(self, path: str) -> None:
        """Make the folders on the way to a file that went away with them."""
        made = ""
        for part in filter(None, path.split("/")):
            opened = os.open(self.folder / made, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | _NO_LINKS)
            try:
                with contextlib.suppress(FileExistsError):
                    os.mkdir(part, 0o700, dir_fd=opened)
            finally:
                os.close(opened)
            made = f"{made}/{part}" if made else part

    # Its own files ----------------------------------------------------------------------------------------------------

    @contextlib.contextmanager
    def _list(self) -> Generator[sqlite3.Connection]:
        """The list, for one at a time.

        Yields:
            An open transaction; it is kept when the block ends well.

        Raises:
            HeinzelError: If the list can't be read or written.
        """
        self._copies.mkdir(mode=0o700, parents=True, exist_ok=True)
        db: sqlite3.Connection | None = None
        try:
            db = sqlite3.connect(self._own / "space.sqlite", timeout=20, isolation_level=None)
            os.chmod(self._own / "space.sqlite", 0o600)  # noqa: PTH101 - beside the line that makes it
            db.executescript(_TABLES + UNSURE)
            db.execute("BEGIN IMMEDIATE")
            if "since" not in {str(row[1]) for row in db.execute("PRAGMA table_info(changes)")}:
                db.execute("ALTER TABLE changes ADD COLUMN since INTEGER")  # a list from before 26 December 2026
            yield db
            db.execute("COMMIT")
        except (sqlite3.Error, OSError) as exc:
            msg = "The list of what changed in the shared files can't be used now"
            raise HeinzelError(msg) from exc
        finally:
            if db is not None:
                db.close()

    def _tidy(self, db: sqlite3.Connection, now: float) -> None:
        """Forget what a file was longer ago than that is kept, and delete each copy nothing names any more."""
        db.execute("UPDATE changes SET copy = NULL WHERE at < ? AND copy NOT NULL", (now - KEPT_DAYS * 86_400,))
        db.execute("DELETE FROM came WHERE at < ?", (now - 86_400,))  # no command runs that long
        named = {row[0] for row in db.execute("SELECT copy FROM files UNION SELECT copy FROM changes")}
        for name in self._names():
            if name not in named:
                (self._copies / name).unlink(missing_ok=True)

    def _names(self) -> Iterator[str]:
        with contextlib.suppress(OSError), os.scandir(self._copies) as entries:
            yield from [entry.name for entry in entries]


def not_written(name: str, exc: OSError) -> str:
    """Why a file could not be written, for a person."""
    if exc.errno in {errno.ENOSPC, errno.EDQUOT}:
        return f"The disk is full, so “{name}” was not saved. Make some room and try again"
    return f"“{name}” can't be written: {exc.strerror}"


__all__ = [
    "GIVEN",
    "KEPT_DAYS",
    "LARGE",
    "NOBODY",
    "RECORDS",
    "STRANGER",
    "YOU",
    "Change",
    "Looked",
    "Newest",
    "Page",
    "Runs",
    "SpaceRecord",
    "State",
    "Whose",
    "from_outside",
    "not_written",
]
