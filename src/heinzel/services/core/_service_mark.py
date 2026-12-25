"""How a run knows that the background service started it, and not somebody who typed the same command (ADR 0194).

The service holds a lock on one private file for its whole life. It hands each child the open file itself, and an open
file that holds a lock is nothing a command line, an environment variable or a file can carry: only who holds the lock
can pass it on. The child checks that the lock is held, and that it is held through the very file it was given. Then
it closes its copy, so that nothing it starts has it.

This tells the service's own children from a command typed by hand or by an agent with a shell. It is no wall between
programs of the same person: one that takes the lock before the service does could start such a child itself, as it
could start the service.

The lock is one of its own and not the service's. A child outlives a service that crashed, and until it has closed its
copy the next service only waits for the mark, not for its start.
"""

import contextlib
import fcntl
import os
import stat
import time
from collections.abc import MutableMapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

VARIABLE: Final = "HEINZEL_SERVICE_MARK"
"""The environment variable of a child that names the descriptor it was given."""
FILE: Final = "child-mark.lock"
"""The file, in the background service's state folder."""
WAIT: Final = 5.0
"""How long the service waits for the lock while a child of one that crashed still starts (seconds)."""
_PRIVATE: Final = 0o600


def _is_private(info: os.stat_result) -> bool:
    return (
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and stat.S_IMODE(info.st_mode) == _PRIVATE
        and info.st_nlink == 1
    )


def _take(descriptor: int, kind: int) -> bool:
    try:
        fcntl.flock(descriptor, kind | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


@dataclass(slots=True)
class ServiceMark:
    """The service's side: the lock it holds, to hand to each child."""

    folder: Path
    """The background service's private state folder."""
    wait: float = WAIT
    _held: int | None = field(default=None, init=False)

    def descriptor(self) -> int | None:
        """The open file that holds the lock; None if another process holds it, and then a child has no mark."""
        if self._held is not None:
            return self._held
        try:
            opened = os.open(self.folder / FILE, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, _PRIVATE)
        except OSError:
            return None
        deadline = time.monotonic() + self.wait
        while _is_private(os.fstat(opened)):
            if _take(opened, fcntl.LOCK_EX):
                self._held = opened
                return opened
            if time.monotonic() >= deadline:
                break
            time.sleep(0.05)
        os.close(opened)
        return None

    def close(self) -> None:
        """Give the lock back."""
        held, self._held = self._held, None
        if held is not None:
            fcntl.flock(held, fcntl.LOCK_UN)  # also for a child that has not closed its copy yet
            os.close(held)


def handed_over(folder: Path, environment: MutableMapping[str, str] = os.environ) -> bool:
    """Whether the background service with its state in `folder` started this process; asked once, then it is gone."""
    value = environment.pop(VARIABLE, "")
    if not value.isdecimal():
        return False
    given = int(value)
    try:
        info = os.fstat(given)
        there = os.lstat(folder / FILE)
    except (OSError, OverflowError):
        return False
    if not (_is_private(info) and (info.st_dev, info.st_ino) == (there.st_dev, there.st_ino)):
        return False  # another file, which stays open: it is not ours to close
    try:
        return _held_by_somebody(folder / FILE) and _take(given, fcntl.LOCK_EX)
    except OSError:
        return False
    finally:
        with contextlib.suppress(OSError):
            os.close(given)  # the service's own copy keeps the lock


def _held_by_somebody(path: Path) -> bool:
    """Whether a file opened anew can't get the lock. Asked first: whoever gets it afterwards already held it."""
    probe = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        return not _take(probe, fcntl.LOCK_SH)
    finally:
        os.close(probe)


__all__ = ["FILE", "VARIABLE", "ServiceMark", "handed_over"]
