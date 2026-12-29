"""What a change of a file is, and how the list of them is asked: for `_space_record`, which writes it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import hashlib
import json
import os
import sqlite3
import stat
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, Literal, NamedTuple

from heinzel import HeinzelError

if TYPE_CHECKING:
    from collections.abc import Callable

YOU: Final = "you"
"""In place of a Heinzel, where its person brought a file back."""

What = Literal["made", "changed", "removed"]


class Whose(NamedTuple):
    """The command a change came from."""

    session: str
    command: str
    name: str


@dataclass(frozen=True, slots=True)
class Change:
    """One file that is another one now."""

    number: int
    at: float
    what: What
    path: str
    """In the folder, with `/` between the names."""
    size: int | None
    """How large the file is now; None when it is gone."""
    before: bool
    """Whether what it was before can be brought back."""
    outside: int
    """Whose words may be in it: 0, `GIVEN` or `STRANGER`."""
    whose: tuple[Whose, ...]
    """The commands that ran then; none when it was somebody else, such as the person."""


class Runs(NamedTuple):
    """A command that may have written into the folder since the last look: it runs, or nobody has noted its end."""

    whose: Whose
    outside: int
    """Whose words it may have written, as far as is written down of it."""
    since: float
    """When it began. It may also have written what came into the folder after that."""


class Looked(NamedTuple):
    """What a look found."""

    changes: list[Change]
    whole: bool
    """False when there are more files than hz looks at."""


@dataclass(frozen=True, slots=True)
class Page:
    """Which part of the list is wanted, the newest first."""

    most: int = 100
    session: str = ""
    """Only what a command of this Heinzel may have done."""
    holds: "Callable[[str], bool] | None" = None
    """Whether the line of a change is one that is looked for: its path, and the names of the commands."""
    before: tuple[float, int] | None = None
    """Only what is older than this time, and at this very time has a smaller number."""
    command: str = ""
    """Only what this command may have done."""
    path: str = ""
    """Only this file."""


class Newest(NamedTuple):
    """One file, with the newest of the changes that were looked for."""

    change: Change
    made: int
    """How often it was made before that; the same for the next two."""
    changed: int
    removed: int
    later: bool
    """Whether somebody else changed it since."""


class State(NamedTuple):
    """What a file was at one moment."""

    there: bool
    """Whether there was a file."""
    raw: bytes | None
    """What was in it; None when hz has no copy: it was too large, or that is too long ago."""


SINCE: Final = """coalesce(it.since, CASE it.what WHEN 'removed' THEN it.outside ELSE coalesce(
  (SELECT next.outside FROM changes AS next WHERE next.path = it.path AND next.number > it.number
    ORDER BY next.number LIMIT 1),
  (SELECT files.outside FROM files WHERE files.path = it.path), it.outside) END)"""
"""The mark of a file since a change `it`; for one noted before 26 December 2026 what was noted of the file next."""
FITS: Final = (
    "(? = '' OR instr(whose, ?)) AND (? = '' OR instr(whose, ?)) AND (? = '' OR path = ?) AND holds(path, whose)"
)
OLDER: Final = "(at < ? OR (at = ? AND number < ?)) ORDER BY at DESC, number DESC LIMIT ?"


_LINES: Final = f"SELECT number, at, what, path, size, copy, {SINCE}, whose FROM changes AS it"  # noqa: S608 - no word of it comes from outside


def fitting(db: sqlite3.Connection, wanted: Page) -> tuple[str, ...]:
    """What `FITS` asks for."""
    holds = wanted.holds

    def fits(path: str, whose: str) -> bool:
        return holds is None or holds("\n".join([path, *(by.name for by in whose_of(whose))]))

    db.create_function("holds", 2, fits)
    by_session, by_command = f'["{wanted.session}"', f'"{wanted.command}"'
    return wanted.session, by_session, wanted.command, by_command, wanted.path, wanted.path


def older(wanted: Page) -> tuple[float, float, int, int]:
    """What `OLDER` asks for."""
    at, number = wanted.before or (float("inf"), 0)
    return at, at, number, wanted.most


def change_of(row: tuple[Any, ...]) -> Change:
    return Change(row[0], row[1], row[2], row[3], row[4], row[5] is not None, int(row[6]), whose_of(row[7]))


def listed(db: sqlite3.Connection, wanted: Page) -> list[Change]:
    """A part of the list, the newest first."""
    rows = db.execute(f"{_LINES} WHERE {FITS} AND {OLDER}", (*fitting(db, wanted), *older(wanted)))
    return [change_of(row) for row in rows]


def made_at(db: sqlite3.Connection, at: float, size: int) -> list[Change]:
    """The files of this size that the look at this time found new."""
    rows = db.execute(f"{_LINES} WHERE at = ? AND what = 'made' AND size = ? ORDER BY number", (at, size))
    return [change_of(row) for row in rows]


def whose_of(said: str) -> tuple[Whose, ...]:
    try:
        return tuple(Whose(*map(str, each)) for each in json.loads(said))
    except (ValueError, TypeError):
        return ()


def to_replace(folder: int, name: str, over: str) -> int:
    """The rights of a file that may be replaced now, for the new one.

    Raises:
        HeinzelError: If it is another file than the one that was read, or its person locked it.
    """
    try:
        with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder), "rb") as file:
            about = os.fstat(file.fileno())
            same = stat.S_ISREG(about.st_mode) and hashlib.file_digest(file, "sha256").hexdigest() == over
    except FileNotFoundError:
        about = None
        same = False
    if about is None or not same:
        msg = f"“{name}” was changed by somebody else since it was read, so nothing was written; read it again first"
        raise HeinzelError(msg)
    if not about.st_mode & stat.S_IWUSR:
        msg = f"“{name}” is locked against changes, so nothing was written"
        raise HeinzelError(msg)
    return stat.S_IMODE(about.st_mode)


__all__ = [
    "FITS",
    "OLDER",
    "SINCE",
    "YOU",
    "Change",
    "Looked",
    "Newest",
    "Page",
    "Runs",
    "State",
    "What",
    "Whose",
    "change_of",
    "fitting",
    "listed",
    "made_at",
    "older",
    "to_replace",
    "whose_of",
]
