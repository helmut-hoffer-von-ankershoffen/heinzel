"""The list of the skills on the disk: one file, and one writer at a time in any process (ADR 0237).

What stands in it and what it means is for `_skill_shelf`. A file of its own, which no published hz has loaded (ADR
0180).
"""

import contextlib
import fcntl
import os
import sqlite3
import time
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Final

from heinzel import HeinzelError
from heinzel.services.core._private_control import private_directory

_WAIT: Final = 15.0
_TABLES: Final = """
CREATE TABLE IF NOT EXISTS skills (id TEXT PRIMARY KEY, name TEXT NOT NULL, state TEXT NOT NULL,
  version INTEGER NOT NULL, print TEXT NOT NULL, seen TEXT NOT NULL, about TEXT NOT NULL, writer TEXT NOT NULL,
  at TEXT NOT NULL, source TEXT NOT NULL, gone TEXT, was TEXT NOT NULL DEFAULT 'on');
CREATE TABLE IF NOT EXISTS off (skill TEXT NOT NULL, heinzel TEXT NOT NULL, PRIMARY KEY (skill, heinzel));
CREATE TABLE IF NOT EXISTS uses (number INTEGER PRIMARY KEY AUTOINCREMENT, skill TEXT NOT NULL, heinzel TEXT NOT NULL,
  name TEXT NOT NULL, at TEXT NOT NULL, version INTEGER NOT NULL, turn TEXT NOT NULL, job TEXT NOT NULL,
  run TEXT NOT NULL, went TEXT NOT NULL, why TEXT NOT NULL, UNIQUE (skill, turn));
CREATE TABLE IF NOT EXISTS once_called (name TEXT PRIMARY KEY, skill TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS uses_of ON uses (skill, number);
"""


@contextlib.contextmanager
def alone(own: Path, settle: Callable[[sqlite3.Connection], None]) -> Generator[sqlite3.Connection]:
    """Let one in at a time, in any process.

    `settle` brings the list up to date with the folder first; that counts, whatever comes of the block.

    Yields:
        The list; what is written into it counts when the block ends well.

    Raises:
        HeinzelError: If somebody else is in there for too long, or the list can't be read.
    """
    private_directory(own)
    lock = os.open(own / "lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        until = time.monotonic() + _WAIT
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > until:
                    msg = "Somebody else is writing skills right now; try again"
                    raise HeinzelError(msg) from None
                time.sleep(0.02)
        db = sqlite3.connect(own / "shelf.sqlite")
        try:
            db.row_factory = sqlite3.Row
            db.executescript(_TABLES)
            settle(db)
            db.commit()
            yield db
            db.commit()
        except sqlite3.Error as exc:
            msg = f"The list of the skills can't be used: {exc}"
            raise HeinzelError(msg) from None
        finally:
            db.close()
    finally:
        os.close(lock)


__all__ = ["alone"]
