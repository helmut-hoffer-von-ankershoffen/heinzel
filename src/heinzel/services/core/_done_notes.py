"""What was done but could not be noted in its own list, because that list couldn't be read or written just then.

One JSON line each, in a small file beside the list that is only added to. It is opened before the work begins, so that
noting the work needs no reading and no new file handle, and the next process, which remembers nothing, finds it: the
work is not done a second time. A process killed in the middle notes nothing, nor does one whose disk fills up while it
works, so what it left is done once more.
"""

import contextlib
import fcntl
import json
import os
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path

from pydantic import JsonValue

from heinzel.services.core._durable_state import StateUnreadableError, lock_exclusive, read_text, refused_once


class DoneNotes:
    """The notes beside one list."""

    def __init__(self, path: Path, what: str) -> None:
        """Keep them in `path`; `what` names the list in a message."""
        self._path, self._what = path, what

    @contextmanager
    def opened(self) -> Generator[Callable[[JsonValue], None]]:
        """Open the file before the work.

        Yields:
            What notes one thing done; it never raises, as the work is done.

        Raises:
            StateUnreadableError: If it can't be opened: then the work must not begin.
        """
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            descriptor = os.open(self._path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        except OSError as error:
            msg = f"{self._what} can't be written now ({error.strerror}); nothing was done. Try again."
            raise StateUnreadableError(msg) from None

        def note(done: JsonValue) -> None:
            try:
                lock_exclusive(descriptor, self._what)
                os.write(descriptor, (json.dumps(done) + "\n").encode())
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            except (OSError, StateUnreadableError) as error:
                refused_once(StateUnreadableError(str(error)), self._path)

        try:
            yield note
        finally:
            os.close(descriptor)

    def settle(self, put: Callable[[JsonValue], None]) -> None:
        """Hand every note to `put`, which writes it into the list, then forget them all.

        Raises:
            StateUnreadableError: If the notes can't be read, or `put` can't write: then all stay.
        """
        if not read_text(self._path, self._what):
            return
        try:  # never through a link: what it leads to is not hz's to empty
            descriptor = os.open(self._path, os.O_RDWR | os.O_NOFOLLOW)
        except FileNotFoundError:
            return
        except OSError as error:
            msg = f"{self._what} can't be written now ({error.strerror}); nothing was done. Try again."
            raise StateUnreadableError(msg) from None
        with os.fdopen(descriptor, "r+") as handle:
            lock_exclusive(handle, self._what)
            for line in (read_text(self._path, self._what) or "").splitlines():
                # A torn or senseless line names nothing.
                with contextlib.suppress(ValueError, TypeError, KeyError, RecursionError):
                    put(json.loads(line))
            handle.truncate(0)


__all__ = ["DoneNotes"]
