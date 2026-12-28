"""Ending a command, whoever asks: its Heinzel, its person, the background service, or a chat that is deleted.

All of it works on the folder of the command alone, so that it can be ended when its chat can't be read any more
(ADR 0224).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._command_mark",
]

import contextlib
import fcntl
import json
import os
import shutil
import signal
import time
from collections.abc import Generator
from pathlib import Path
from typing import Final

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel import _command_keeper as keeper
from heinzel.modules.heinzel._command_mark import end_inside
from heinzel.modules.heinzel._command_models import ABOUT, Ended
from heinzel.services.core._left_programs import born
from heinzel.services.core._private_control import private_read, private_write

FOLDER: Final = "heinzel-commands"
"""In hz's state folder: one folder for each Heinzel, and in it one for each command."""
KEEPER: Final = "keeper.json"
WHY: Final = "why"
STOPPING: Final = 6.0
"""Seconds in which a command has ended after it was told to stop."""
BORN: Final = 10.0
"""Seconds after which a command without a keeper never had one."""
_WRITTEN: Final = 2.0
"""Seconds in which the end of a command stands there after its keeper has gone."""


@contextlib.contextmanager
def alone(root: Path) -> Generator[None]:
    """One start or removal at a time, in all processes: else two could take the last place.

    Yields:
        Nothing.
    """
    lock = os.open(root / "lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield
    finally:
        os.close(lock)


def end_in(place: Path) -> Ended | None:
    """How the command of this folder ended; None while it runs."""
    try:
        ended = Ended.model_validate_json(private_read(place / keeper.END))
    except (HeinzelError, OSError, ValidationError):
        return None
    if ended.how == "stopped" and (place / WHY).exists():
        with contextlib.suppress(HeinzelError, OSError, ValidationError):
            return Ended.model_validate(ended.model_dump() | {"how": private_read(place / WHY)})
    return ended


def end_of_gone(place: Path) -> Ended | None:
    """How a command ended whose keeper has just gone.

    One that was stopped as it began had a keeper that could not write that down: who stopped it does, a moment later.
    """
    until = time.monotonic() + _WRITTEN
    while (ended := end_in(place)) is None and time.monotonic() < until:
        time.sleep(0.03)
    return ended


def keeper_of(place: Path) -> int:
    """The process that keeps this command; 0 when it is gone. Its number may be another program's by now."""
    if not (place / KEEPER).exists() and is_young(place):
        with contextlib.suppress(HeinzelError, OSError, ValueError, KeyError, TypeError):  # it says so itself first
            return int(json.loads(private_read(place / keeper.RUNS))["keeper"])
        return 0
    try:
        said = json.loads(private_read(place / KEEPER))
        pid, moment = int(said["pid"]), str(said["born"])
    except (HeinzelError, OSError, ValueError, KeyError, TypeError):
        return 0
    return pid if moment and born(pid) == moment else 0


def is_young(place: Path) -> bool:
    """Whether this command was only just written down, so that its keeper may be on its way."""
    try:
        return time.time() - (place / ABOUT).stat().st_mtime < BORN
    except OSError:
        return False


def ask_to_end(place: Path) -> None:
    """Tell its keeper to end it."""
    pid = keeper_of(place)
    if pid:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal.SIGTERM)


def end(place: Path, why: str) -> Ended:
    """End a command with everything it started; how it ended. One that has ended stays as it is."""
    if (ended := end_in(place)) is not None:
        return ended
    if why != "stopped":
        private_write(place / WHY, why)
    until, asked = time.monotonic() + STOPPING, False
    while (ended := end_in(place)) is None and time.monotonic() < until:
        if keeper_of(place):
            if not asked:
                ask_to_end(place)
            asked = True
        elif asked or (place / KEEPER).exists() or not is_young(place):
            break  # nobody will write down its end
        time.sleep(0.03)
    return ended or cut_off(place, "stopped")


def cut_off(place: Path, how: str) -> Ended:
    """Write the end of a command whose keeper can't, once nothing of it runs any more."""
    gone = end_inside(place.name)
    if (ended := end_in(place)) is not None:  # its keeper was quicker
        return ended
    said = json.dumps({"how": how, "code": -1, "seconds": 0, "at": time.time(), "gone": gone})
    private_write(place / keeper.END, said)
    shutil.rmtree(place / "home", ignore_errors=True)
    return Ended.model_validate_json(said)


__all__ = [
    "BORN",
    "FOLDER",
    "KEEPER",
    "STOPPING",
    "alone",
    "ask_to_end",
    "cut_off",
    "end",
    "end_in",
    "end_of_gone",
    "keeper_of",
]
