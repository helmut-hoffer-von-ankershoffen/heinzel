"""One at a time at the skills, in any process, and a word to the way between the Macs when one is different (ADR 0237).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import fcntl
import os
import time
from collections.abc import Generator
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.services.core._private_control import private_directory

if TYPE_CHECKING:
    import sqlite3

    from heinzel import Kernel

_WAIT: Final = 15.0


@contextlib.contextmanager
def locked(own: Path) -> Generator[None]:
    """Hold the lock of the skills in this folder.

    Yields:
        Nothing; it is held until the block ends.

    Raises:
        HeinzelError: If somebody else holds it for too long.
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
        yield
    finally:
        os.close(lock)


def stands(db: "sqlite3.Connection") -> list[tuple[object, ...]]:
    """What another Mac would find different: which skills there are, their texts, and which were kept here."""
    skills = db.execute("SELECT id, name, state, print FROM skills ORDER BY id").fetchall()
    return [tuple(each) for each in (*skills, *db.execute("SELECT skill, kept FROM leaves ORDER BY skill"))]


def nudge(kernel: "Kernel") -> None:
    """Let the way between the Macs go now, if this hz has one; no change here fails because of it."""
    with contextlib.suppress(ModuleNotFoundError, HeinzelError, OSError):
        service = import_module("heinzel.modules.heinzel._between").Between
        if kernel.provides(service):
            kernel.resolve(service).rounds.nudge()


__all__ = ["locked", "nudge", "stands"]
