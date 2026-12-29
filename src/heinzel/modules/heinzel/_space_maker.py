"""Who made a file of a folder what it is now, as far as a list of changes can tell (ADR 0214, point 10).

A look can miss who that was: the folder has more files than one look takes, hz can't see into a folder, a command gave
a file a second name elsewhere, or hz keeps no copies and a file is as long and as old as before. What a look leaves
open is written down beside the list, for "hz can't tell" is not the same as "no Heinzel did it".

A file of its own, which no published hz has loaded (ADR 0180).
"""

import json
import os
import sqlite3
import stat
import sys
from collections.abc import Iterable
from os import stat_result
from pathlib import Path
from typing import Final, NamedTuple

from heinzel.modules.heinzel._space_changes import SINCE, YOU, Change, change_of

UNSURE: Final = """
-- What a file was until the change `until`: hz can't tell who made it that. 0: what it is now. -1: whoever makes
-- it another one from now on may be a command hz can't see: no look got to the file, or it has a second name elsewhere.
CREATE TABLE IF NOT EXISTS unsure (path TEXT NOT NULL, until INTEGER NOT NULL, PRIMARY KEY (path, until));
"""
NO_LINKS: Final = 0x20000000 if sys.platform == "darwin" else os.O_NOFOLLOW
"""`O_NOFOLLOW_ANY`: no link on the whole way."""
_NOW: Final = 0
_MISSED: Final = -1
_UNSEEN: Final = frozenset({"node_modules", "__pycache__"})


class Maker(NamedTuple):
    """Who made a file what it is now."""

    change: Change | None = None
    """The change by a Heinzel that did."""
    unsure: bool = False
    """Whether hz can't tell. With neither of the two it was no Heinzel."""
    restored: bool = False
    """Whether its person brought back what it was before the first change in this list. Another one may know more."""


class Doubts:
    """What one look leaves open, written down in the same transaction."""

    def __init__(self, db: sqlite3.Connection) -> None:
        """`db`: the list as the look before this one left it."""
        self._db = db
        self._partly = _partly(db)
        self._missed = {str(row[0]) for row in db.execute("SELECT path FROM unsure WHERE until = ?", (_MISSED,))}

    def missed(self, path: str, *, new: bool) -> bool:
        """Whether a command may have changed this file unseen until this look; `new`: the list doesn't have it."""
        return path in self._missed or (new and self._partly)

    def sees(self, path: str) -> None:
        """This look got to it."""
        if path in self._missed:
            self._db.execute("DELETE FROM unsure WHERE path = ? AND until = ?", (path, _MISSED))

    def about(self, path: str, *, so: bool) -> None:
        """If it is `so`: nobody can tell who made this file what it is now."""
        if so:
            self._db.execute("INSERT OR IGNORE INTO unsure VALUES (?, ?)", (path, _NOW))

    def ends(self, change: Change, *, unsure: bool = False) -> None:
        """A file is another one since this change; what was open about it stays so for what it was before.

        `unsure`: whether nobody can tell who made it what it is from then on.
        """
        self._db.execute(
            "UPDATE OR REPLACE unsure SET until = ? WHERE path = ? AND until = ?", (change.number, change.path, _NOW)
        )
        self.about(change.path, so=unsure)

    def misses(self, paths: Iterable[str]) -> None:
        """What commands do to these files this look could not see, or the next one can't."""
        self._db.executemany(
            "INSERT OR IGNORE INTO unsure VALUES (?, ?)", ((path, _MISSED) for path in paths if not is_unlisted(path))
        )


def as_seen(db: sqlite3.Connection, path: str, now: stat_result, file: Path, copies: Path) -> tuple[Maker, bool]:
    """Who made a file what the last look saw, and whether something about it is different by now.

    `file`: where it is. `copies`: where those of this list are.
    """
    row = db.execute("SELECT ino, size, mtime, ctime, copy FROM files WHERE path = ?", (path,)).fetchone()
    is_now = (now.st_ino, now.st_size, now.st_mtime_ns, now.st_ctime_ns)
    if row is not None and row[:4] == is_now:
        return _maker(db, path), False
    if _is_unsure(db, path, _MISSED) or (row is None and (_partly(db) or _is_shut_in(db, path))):
        return Maker(unsure=True), True
    if row is None or (row[:3] != is_now[:3] and not (row[4] and _same_text(file, now, copies / row[4]))):
        return Maker(), True
    return _maker(db, path), True


def _same_text(file: Path, now: stat_result, copy: Path) -> bool:
    """Whether a file still holds what the last look saw, though it was touched, saved again or brought back since."""
    if not stat.S_ISREG(now.st_mode):
        return False
    try:
        if copy.stat().st_size != now.st_size:
            return False
        with os.fdopen(os.open(file, os.O_RDONLY | NO_LINKS | os.O_NONBLOCK | os.O_CLOEXEC), "rb") as text:
            return text.read(now.st_size + 1) == copy.read_bytes()
    except OSError:
        return False


def names_somebody(db: sqlite3.Connection, path: str) -> bool:
    """Whether a Heinzel ever changed this file by what the list says, or nobody can tell."""
    found = db.execute(
        "SELECT 1 FROM changes WHERE path = ? AND whose != '[]' UNION ALL SELECT 1 FROM unsure WHERE path = ? LIMIT 1",
        (path, path),
    )
    return found.fetchone() is not None


def _maker(db: sqlite3.Connection, path: str) -> Maker:
    """By the newest change of it. Where its person brought something back, whoever had made that."""
    until = _NOW
    while not _is_unsure(db, path, until):
        row = db.execute(
            f"SELECT number, at, what, path, size, copy, {SINCE}, whose FROM changes AS it "  # noqa: S608 - no word of it comes from outside
            "WHERE path = ? AND (? = 0 OR number < ?) ORDER BY number DESC LIMIT 1",
            (path, until, until),
        ).fetchone()
        change = change_of(row) if row is not None else None
        if change is None or not change.whose:
            return Maker(restored=until != _NOW)
        if any(each.session != YOU for each in change.whose):
            return Maker(change)
        undone = change.whose[0].command  # the number of the change that was undone
        if not undone.isdecimal() or not 0 < int(undone) < change.number:
            return Maker(unsure=True)
        until = int(undone)
    return Maker(unsure=True)


def _is_unsure(db: sqlite3.Connection, path: str, until: int) -> bool:
    return db.execute("SELECT 1 FROM unsure WHERE path = ? AND until = ?", (path, until)).fetchone() is not None


def _is_shut_in(db: sqlite3.Connection, path: str) -> bool:
    """Whether it is in a folder hz could not see into: such a one stands in the list itself, and no other does."""
    above = json.dumps(above_of(path))
    found = db.execute("SELECT 1 FROM files WHERE path IN (SELECT value FROM json_each(?)) LIMIT 1", (above,))
    return found.fetchone() is not None


def _partly(db: sqlite3.Connection) -> bool:
    """Whether the last look did not get to all files."""
    return bool(db.execute("PRAGMA user_version").fetchone()[0])


def above_of(path: str) -> list[str]:
    """The folders a file is in, the outermost first, without the shared one itself."""
    parts = path.split("/")[:-1]
    return ["/".join(parts[: number + 1]) for number in range(len(parts))]


def is_unlisted(path: str) -> bool:
    """Whether nobody lists it: it lies in a hidden folder, such as git's, or is made anew by a program at will."""
    return any(part.startswith(".") or part in _UNSEEN for part in path.split("/"))


__all__ = ["NO_LINKS", "UNSURE", "Doubts", "Maker", "above_of", "as_seen", "is_unlisted", "names_somebody"]
