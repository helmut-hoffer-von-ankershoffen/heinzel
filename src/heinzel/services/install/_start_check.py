"""Whether the hz installed now starts, asked before a running one ends in its favour.

Another process may have replaced the files only in part: uv was stopped, or is still at it. A server that restarts
into that is gone, and nothing brings it back. So the new hz starts once in a process of its own first.

As in an update's trial start (ADR 0116), slow is not broken: only one that ended by itself, or lacks files, proves
that it doesn't start. One that needed longer than it had gets twice the time at the next look, and nobody is asked to
repair anything for it, until it took the longest time there is `FULL_LOOKS` times in a row: that one hangs. The server
and the daemon ask here, so there is one answer.
"""

import errno
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from typing import NamedTuple

from heinzel.services.core._environment import subprocess_environment
from heinzel.services.core._logging import get_logger, log_event
from heinzel.services.core._remembered import remembered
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
TIME_LIMIT = 60.0
"""Seconds the first look gives it: a start takes about one, on a busy Mac minutes."""
LONGEST = 900.0
"""A look that ended for lack of time gives the next one twice as long, up to this."""
FULL_LOOKS = 2
"""So many looks in a row that ended after `LONGEST` are no busy computer any more: the installed hz hangs."""
SOON = timedelta(seconds=5)
LATER = timedelta(minutes=1)
"""How soon it is asked again: at first every few seconds, after a minute every minute."""
GIVE_UP = timedelta(minutes=10)
"""How long an update may take before a person is told what to do."""
POLL_SECONDS = 2
_SCARCE = {errno.EAGAIN, errno.EDQUOT, errno.EMFILE, errno.ENFILE, errno.ENOMEM, errno.ENOSPC}
"""Errors that say what the computer lacked, and nothing about the new hz."""

_one = threading.Lock()
_started: object = None
_limit = TIME_LIMIT
_full: tuple[object, int] = (None, 0)
"""The installed files, and how often in a row they were still starting after `LONGEST`."""


class StillStartingError(_replaced_files.RestartingError):
    """The installed hz was still starting, or the computer lacked what a start needs: it proves nothing."""


class Start(NamedTuple):
    """How the installed hz started in a process of its own."""

    version: str | None
    """Its version, once it loaded and none of its files is missing."""
    broken: bool = False
    """Whether it proved that it doesn't start."""


def look(python: str | None = None) -> Start:
    """Start the installed hz once, in the time that looks which were too short have earned it.

    `python` is the interpreter of the tool to start; without it, the one this process runs from.
    """
    global _started, _limit, _full  # noqa: PLW0603 - the files that started, and the time a start may take or took
    with _one:
        files = _replaced_files.files()
        try:
            done = subprocess.run(  # noqa: S603 - our own interpreter and a fixed program
                [python or sys.executable, "-I", "-B", "-c", CHECK],
                capture_output=True,
                text=True,
                check=False,
                timeout=_limit,
                env=with_search_path(subprocess_environment()) | {"HZ_UPDATE_CHECK": "false"},
            )
        except subprocess.TimeoutExpired:
            given, _limit = _limit, min(2 * _limit, LONGEST)
            if python is None and given >= LONGEST:
                _full = (files, 1 + (_full[1] if _full[0] == files else 0))
            return _not_started(f"still starting after {given:g} s", broken=False)
        except OSError as exc:
            return _not_started(type(exc).__name__, broken=exc.errno not in _SCARCE)
        _full = (None, 0) if python is None else _full
        version, told = done.stdout.strip(), (done.stderr.strip().splitlines() or ["files are missing"])[-1]
        if done.returncode == 0 and version:
            _started = files
            return Start(version)
        return _not_started(told[:300], broken=done.returncode >= 0 and not _scarce(told))


def _scarce(told: str) -> bool:
    number = re.search(r"\[Errno (\d{1,3})\]", told)
    return told.startswith("MemoryError") or (number is not None and int(number[1]) in _SCARCE)


def _not_started(why: str, *, broken: bool) -> Start:
    log_event(log, "update.start_check", outcome="broken" if broken else "slow", error=why)
    return Start(None, broken)


def require() -> None:
    """Refuse a restart into files that were replaced and from which no hz started.

    Raises:
        RestartingError: If the installed hz doesn't start, or hangs; this process has to stay.
        StillStartingError: If that is not known yet; this process stays and asks again.
    """
    if not _replaced_files.changed():
        return
    start = look()
    if start.version is None:
        hangs = _full[1] >= FULL_LOOKS
        raise _replaced_files.RestartingError if start.broken or hangs else StillStartingError


def hold_until_it_starts() -> None:
    """Right before the restart: wait if the files changed once more since they last started."""
    while _replaced_files.changed() and _replaced_files.files() != _started and look().version is None:
        time.sleep(POLL_SECONDS)


class Beside:
    """The same look on a thread of its own, for a loop that must not stand still meanwhile."""

    def __init__(self) -> None:
        """Nothing is asked yet."""
        self._thread: threading.Thread | None = None
        self._start: Start | None = None

    def ask(self) -> Start | None:
        """How the last look went, once; None while one runs, which this starts when there is none."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._look, name="hz-start-check", daemon=True)
            self._thread.start()
        elif not self._thread.is_alive():
            self._thread, start = None, self._start
            return start
        return None

    def _look(self) -> None:
        self._start = look()


class Looks:
    """When a restart that could not happen yet is tried again, and since when it can't."""

    def __init__(self) -> None:
        """Nothing is waiting."""
        self.began: datetime | None = None
        self._paused: datetime | None = None
        self._next: datetime | None = None

    def due(self, now: datetime) -> bool:
        """Whether to try now."""
        return self._next is None or now >= self._next

    def pause(self, now: datetime) -> None:
        """Something holds it off at `now`, a moment maybe; nothing is wrong."""
        self._paused = self._paused or now
        self._next = now + (SOON if now - self._paused < LATER else LATER)

    def later(self, now: datetime) -> None:
        """It could not happen at `now`."""
        self.began = self.began or now
        self._next = now + (SOON if now - self.began < LATER else LATER)

    def ahead(self, now: datetime) -> bool:
        """Whether a clock that was ahead wrote these times: at `now` they lie further off than they can."""
        written = (self.began, timedelta()), (self._paused, timedelta()), (self._next, LATER)
        return any(remembered(at, now, longest) != at for at, longest in written)

    def overdue(self, now: datetime) -> bool:
        """Whether a person has to know."""
        return self.began is not None and now - self.began >= GIVE_UP


__all__ = [
    "GIVE_UP",
    "LATER",
    "SOON",
    "Beside",
    "Looks",
    "Start",
    "StillStartingError",
    "hold_until_it_starts",
    "look",
    "require",
]
