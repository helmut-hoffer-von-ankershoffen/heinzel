"""Whether the hz installed now starts, asked before a running one ends in its favour.

Another process may have replaced the files only in part: uv was stopped, or is still at it. A server that restarts
into that is gone, and nothing brings it back. So the new hz starts once in a process of its own first.
"""

import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta

from heinzel.services.core._environment import subprocess_environment
from heinzel.services.core._logging import get_logger, log_event
from heinzel.services.install import _replaced_files
from heinzel.services.install._uv_locate import with_search_path

log = get_logger("install.files")

CHECK = """
import importlib.metadata
import heinzel.heads.cli, heinzel.heads.web
found = importlib.metadata.distribution("heinzel")
if all(file.locate().is_file() for file in found.files or () if file.suffix == ".py"):
    print(found.version)
"""
"""Loads what a server loads first, and looks for every file the installation is to have."""
TIME_LIMIT = 60
"""Seconds: a start takes about one, on a Mac that is busy with something else many more."""
SOON = timedelta(seconds=5)
LATER = timedelta(minutes=1)
"""How soon it is asked again: at first every few seconds, after a minute every minute."""
GIVE_UP = timedelta(minutes=10)
"""How long an update may take before a person is told what to do."""
POLL_SECONDS = 2

_one = threading.Lock()
_started: object = None


def starts() -> str | None:
    """The version of the installed hz, when a new process loads it and none of its files is missing; else None."""
    global _started  # noqa: PLW0603 - the files that started, one per process
    with _one:
        files = _replaced_files.files()
        try:
            done = subprocess.run(  # noqa: S603 - our own interpreter and a fixed program
                [sys.executable, "-I", "-B", "-c", CHECK],
                capture_output=True,
                text=True,
                check=False,
                timeout=TIME_LIMIT,
                env=with_search_path(subprocess_environment()) | {"HZ_UPDATE_CHECK": "false"},
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            log_event(log, "update.start_check", outcome="failed", error=type(exc).__name__)
            return None
        version = done.stdout.strip() if done.returncode == 0 else ""
        if not version:
            told = (done.stderr.strip().splitlines() or ["files are missing"])[-1]
            log_event(log, "update.start_check", outcome="failed", error=told[:300])
            return None
        _started = files
        return version


def require() -> None:
    """Refuse a restart into files that were replaced and from which no hz starts.

    Raises:
        RestartingError: Then; this process has to stay.
    """
    if _replaced_files.changed() and starts() is None:
        raise _replaced_files.RestartingError


def hold_until_it_starts() -> None:
    """Right before the restart: wait if the files changed once more since they last started."""
    while _replaced_files.changed() and _replaced_files.files() != _started and starts() is None:
        time.sleep(POLL_SECONDS)


class Looks:
    """When a restart that could not happen yet is tried again, and since when it can't."""

    def __init__(self) -> None:
        """Nothing is waiting."""
        self.began: datetime | None = None
        self._next: datetime | None = None

    def due(self, now: datetime) -> bool:
        """Whether to try now."""
        return self._next is None or now >= self._next

    def pause(self, now: datetime) -> None:
        """Something holds it off at `now`; nothing is wrong."""
        self._next = now + LATER

    def later(self, now: datetime) -> None:
        """It could not happen at `now`."""
        self.began = self.began or now
        self._next = now + (SOON if now - self.began < LATER else LATER)

    def overdue(self, now: datetime) -> bool:
        """Whether a person has to know."""
        return self.began is not None and now - self.began >= GIVE_UP


__all__ = ["GIVE_UP", "LATER", "SOON", "Looks", "hold_until_it_starts", "require", "starts"]
