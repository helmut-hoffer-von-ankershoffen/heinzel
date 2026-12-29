"""One writer of the notes at a time, in any process, and what one hears who comes second (ADR 0218).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import fcntl
import os
import time
from collections.abc import Generator
from pathlib import Path

from heinzel import HeinzelError
from heinzel.modules.heinzel._note_index import Indexed


class ThereAlreadyError(HeinzelError):
    """A note with this title is there, so the writer goes on with that one."""

    def __init__(self, note: Indexed) -> None:
        super().__init__(f"There is a note “{note.title}” already")
        self.note = note


class ChangedMeanwhileError(HeinzelError):
    """The text is another one than its writer had before them."""

    def __init__(self, note: Indexed) -> None:
        super().__init__(f"Somebody changed “{note.title}” in the meantime, so nothing was written over")
        self.note = note


@contextlib.contextmanager
def alone(own: Path, seconds: float) -> Generator[None]:
    """Let one in at a time; `own`: what hz keeps beside the notes; `seconds`: how long to wait for that.

    Yields:
        Nothing, while nobody else writes.

    Raises:
        HeinzelError: If somebody else writes for too long.
    """
    descriptor = os.open(own / "lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        until = time.monotonic() + seconds
        while True:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > until:
                    msg = "Somebody else is writing notes right now; try again"
                    raise HeinzelError(msg) from None
                time.sleep(0.02)
        yield
    finally:
        os.close(descriptor)


__all__ = ["ChangedMeanwhileError", "ThereAlreadyError", "alone"]
