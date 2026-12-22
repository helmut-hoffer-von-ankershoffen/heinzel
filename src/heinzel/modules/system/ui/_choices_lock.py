"""One lock for the person's choices about surfaces, views and saving on click: read, change and write in one hold.

Each choice is a table in the user file that is written whole. Two choices made at the same instant (two cards, two
windows, the terminal and the app) each read the table, and the second write would drop the first one's change. The
lock is a file of its own beside the other state, as bookmarks have, so it holds across processes.
"""

import fcntl
import os
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from heinzel.services.core._durable_state import lock_exclusive

LOCK = "ui-choices.lock"


@contextmanager
def choices_locked(state_dir: Path) -> Generator[None]:
    """Hold the choices lock while the table is read, changed and written back."""
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor = os.open(state_dir / LOCK, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(descriptor, "a") as handle:
        lock_exclusive(handle, "The choices about surfaces and views")
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
