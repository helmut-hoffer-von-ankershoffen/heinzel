"""How far each move has come, in one private file: where a Heinzel leaves, and where it comes to (ADR 0225).

Each side writes down what it is about to do before it does it, so a lost word or a lost power line ends in a question
and never in a guess.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import fcntl
import os
import sqlite3
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal

from heinzel import HeinzelError
from heinzel.services.core._private_control import private_directory

type Leaving = Literal["asked", "packed", "settling", "gone", "stays"]
"""`asked`: it goes once it is free. `packed`: it stands still and its things may be fetched. `settling`: from here on
only the other side knows where it lives. `gone` and `stays` are over."""
type Coming = Literal["fetching", "here", "never"]

FOLDER: Final = "moves"
FILE: Final = "moves.db"
VERSION: Final = 1
_SCHEMA: Final = """
CREATE TABLE leaving (
  move TEXT PRIMARY KEY, heinzel TEXT NOT NULL, connection TEXT NOT NULL, name TEXT NOT NULL, home TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('asked','packed','settling','gone','stays')),
  back INTEGER NOT NULL DEFAULT 0, sealed TEXT, size INTEGER, there TEXT, why TEXT NOT NULL DEFAULT '',
  began REAL NOT NULL, changed REAL NOT NULL
) STRICT;
CREATE UNIQUE INDEX one_move_at_a_time ON leaving(heinzel) WHERE state IN ('asked','packed','settling');
CREATE TABLE coming (
  move TEXT PRIMARY KEY, connection TEXT NOT NULL, heinzel TEXT NOT NULL, name TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('fetching','here','never')),
  sealed TEXT, size INTEGER, here TEXT, begun INTEGER NOT NULL DEFAULT 0, why TEXT NOT NULL DEFAULT '',
  began REAL NOT NULL, changed REAL NOT NULL
) STRICT;
"""
DAMAGED: Final = "What this workspace knows of Heinzels that moved can't be read"


@dataclass(frozen=True, slots=True)
class Leaves:
    """A Heinzel of this workspace on its way to another one."""

    move: str
    heinzel: str
    connection: str
    name: str
    home: str
    """What the workspace is called it goes to; the connection may be gone later."""
    state: Leaving
    back: bool
    """Somebody wants it to stay after all."""
    sealed: str | None
    size: int | None
    there: str | None
    """What it is called where it lives now."""
    why: str
    began: float
    changed: float

    @property
    def over(self) -> bool:
        """Whether the last word on it is said."""
        return self.state in {"gone", "stays"}


@dataclass(frozen=True, slots=True)
class Comes:
    """A Heinzel of another workspace on its way here."""

    move: str
    connection: str
    heinzel: str
    """What it was called there."""
    name: str
    state: Coming
    sealed: str | None
    size: int | None
    here: str | None
    """What it is called here."""
    begun: bool
    """Whether it was started here after the last word."""
    why: str
    began: float
    changed: float


class MoveStore:
    """Reads and writes both lists; every change is one durable transaction."""

    def __init__(self, folder: Path) -> None:
        """Keep it in `folder`, which is made with the first move."""
        self.folder = folder.absolute()
        self.path = self.folder / FILE

    @property
    def begun(self) -> bool:
        """Whether there ever was a move."""
        return self.path.exists()

    @contextlib.contextmanager
    def alone(self, move: str) -> Generator[None]:
        """Let one process and one thread at a time do something about this move.

        Yields:
            Nothing.
        """
        private_directory(self.folder)
        path = self.folder / f"{move}.lock"
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    @contextlib.contextmanager
    def _open(self, *, wipe: bool = False) -> Generator[sqlite3.Connection]:
        """The file within one transaction, which other processes wait for.

        Yields:
            The open file; what is written counts once the block ends well.

        Raises:
            HeinzelError: If it can't be read or written, or is not what this wrote.
        """
        try:
            private_directory(self.folder)
            os.close(os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600))
            with contextlib.closing(sqlite3.connect(self.path, timeout=10, isolation_level=None)) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA synchronous = FULL")
                if wipe:
                    db.execute("PRAGMA secure_delete = ON")  # else the old words stay in the file until written over
                db.execute("PRAGMA fullfsync=ON")  # on a Mac only this waits for the disk itself
                db.execute("BEGIN IMMEDIATE")
                try:
                    _made(db)
                    yield db
                except BaseException:
                    db.execute("ROLLBACK")
                    raise
                db.execute("COMMIT")
        except (sqlite3.Error, OSError, ValueError) as exc:
            msg = f"{DAMAGED}: {type(exc).__name__}"
            raise HeinzelError(msg) from exc

    # Where it leaves --------------------------------------------------------------------------------------------------

    def leave(  # noqa: PLR0913, PLR0917 - who, where to and when
        self, move: str, heinzel: str, connection: str, name: str, home: str, now: float
    ) -> Leaves:
        """Write down that a Heinzel is to go; while one is under way, that one is the answer."""
        with self._open() as db:
            row = db.execute(
                "SELECT * FROM leaving WHERE heinzel=? AND state IN ('asked','packed','settling')", (heinzel,)
            ).fetchone()
            if row is None:
                db.execute(
                    "INSERT INTO leaving (move, heinzel, connection, name, home, state, began, changed)"
                    " VALUES (?,?,?,?,?,'asked',?,?)",
                    (move, heinzel, connection, name, home, now, now),
                )
                row = db.execute("SELECT * FROM leaving WHERE move=?", (move,)).fetchone()
            return _leaves(row)

    def leaving(self, move: str) -> Leaves | None:
        """One that goes or went."""
        if not self.begun:
            return None
        with self._open() as db:
            row = db.execute("SELECT * FROM leaving WHERE move=?", (move,)).fetchone()
            return None if row is None else _leaves(row)

    def all_leaving(self) -> list[Leaves]:
        """All that go or went, the oldest first."""
        if not self.begun:
            return []
        with self._open() as db:
            return [_leaves(row) for row in db.execute("SELECT * FROM leaving ORDER BY began, move")]

    def step(self, move: str, was: Leaving, now: float, **values: str | int | None) -> bool:
        """Go one step on, if it still stands where the caller saw it; whether it did."""
        return self._set("leaving", move, was, now, values)

    def want_back(self, move: str, now: float) -> bool:
        """Somebody wants it to stay; it counts at once, also while the other side is being asked."""
        with self._open() as db:
            done = db.execute(
                "UPDATE leaving SET back=1, changed=? WHERE move=? AND state IN ('asked','packed','settling')",
                (now, move),
            )
            return done.rowcount == 1

    def let_decide(self, move: str, now: float) -> bool:
        """From here on only the other side knows where it lives; not when somebody wanted it back before that."""
        with self._open() as db:
            done = db.execute(
                "UPDATE leaving SET state='settling', changed=? WHERE move=? AND state='packed' AND back=0", (now, move)
            )
            return done.rowcount == 1

    # Where it comes to ------------------------------------------------------------------------------------------------

    def come(self, row: Comes) -> Comes:
        """Write down that one wants to come, or read what is known of this move already."""
        with self._open() as db:
            db.execute(
                "INSERT INTO coming (move, connection, heinzel, name, state, sealed, size, why, began, changed)"
                " VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                (
                    row.move, row.connection, row.heinzel, row.name, row.state, row.sealed, row.size, row.why,
                    row.began, row.changed,
                ),
            )  # fmt: skip
            return _comes(db.execute("SELECT * FROM coming WHERE move=?", (row.move,)).fetchone())

    def coming(self, move: str) -> Comes | None:
        """One that comes, came or never will."""
        if not self.begun:
            return None
        with self._open() as db:
            row = db.execute("SELECT * FROM coming WHERE move=?", (move,)).fetchone()
            return None if row is None else _comes(row)

    def all_coming(self) -> list[Comes]:
        """All of them, the oldest first."""
        if not self.begun:
            return []
        with self._open() as db:
            return [_comes(row) for row in db.execute("SELECT * FROM coming ORDER BY began, move")]

    def decide(self, move: str, state: Coming, now: float, **values: str | int | None) -> bool:
        """Say the last word on a move, once: whether this was it."""
        return self._set("coming", move, "fetching", now, {"state": state, **values})

    def give_up(self, move: str, why: str, now: float) -> None:
        """It never comes, also if that was decided otherwise but not begun; the caller has looked, under `alone`."""
        for state in ("fetching", "here"):
            self._set("coming", move, state, now, {"state": "never", "why": why})

    def started(self, move: str, now: float) -> None:
        """It was started here."""
        self._set("coming", move, "here", now, {"begun": 1})

    # When a Heinzel is deleted for good -------------------------------------------------------------------------------

    def moves_of(self, heinzel: str) -> dict[str, str]:
        """How every move of it from here and to here stands; empty for one whose last word is said and followed."""
        with self._open() as db:
            left = db.execute(
                "SELECT move, CASE WHEN state IN ('gone','stays') THEN '' ELSE state END FROM leaving WHERE heinzel=?",
                (heinzel,),
            ).fetchall()
            came = db.execute(
                "SELECT move, CASE WHEN state='never' OR (state='here' AND begun=1) THEN '' ELSE 'coming' END"
                " FROM coming WHERE heinzel=? OR here=?",
                (heinzel, heinzel),
            ).fetchall()
            return {row[0]: row[1] for row in (*left, *came)}

    def nameless(self, move: str) -> None:
        """Keep of a move only its number and the last word on it."""
        with self._open(wipe=True) as db:
            db.execute("UPDATE leaving SET name='', why='' WHERE move=?", (move,))
            db.execute("UPDATE coming SET name='' WHERE move=?", (move,))

    def _set(self, table: str, move: str, was: str, now: float, values: "dict[str, str | int | None]") -> bool:
        columns = ", ".join(f"{name}=?" for name in values)  # names from this package's code, never from outside
        with self._open() as db:
            done = db.execute(
                f"UPDATE {table} SET {columns}, changed=? WHERE move=? AND state=?",  # noqa: S608 - see above
                (*values.values(), now, move, was),
            )
            return done.rowcount == 1


def _made(db: sqlite3.Connection) -> None:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == VERSION:
        return
    if version > VERSION:
        msg = "a newer hz wrote it"
        raise ValueError(msg)
    for statement in _SCHEMA.split(";\n"):
        if statement.strip():
            db.execute(statement)
    db.execute(f"PRAGMA user_version={VERSION}")


def _leaves(row: sqlite3.Row) -> Leaves:
    values: dict[str, Any] = dict(row)
    values["back"] = bool(values["back"])
    return Leaves(**values)


def _comes(row: sqlite3.Row) -> Comes:
    values: dict[str, Any] = dict(row)
    values["begun"] = bool(values["begun"])
    return Comes(**values)


__all__ = ["Comes", "Coming", "Leaves", "Leaving", "MoveStore"]
