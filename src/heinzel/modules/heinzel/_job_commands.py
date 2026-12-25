"""Starts and ends the commands of a Heinzel that works in a folder, and nothing else (ADR 0194, point 8).

Everything that decides where a program may run, what it gets and how it ends is in this file, so that a second person
can check it here alone:

- The folder is looked at again before every command: the exact one that was approved, the person's own, and nobody
  else can write in it or put another one in its place.
- The program gets the five variables of `environment`, no input, and no file of hz.
- It is the leader of a group of its own. At its time limit, when hz stops, and after its own end hz ends that group,
  first politely, then for good. It signals the group only while it still holds the leader, whose number therefore can
  belong to nobody else. A program that leaves the group by itself goes on: hz does not hunt it.

What a program prints is data from outside. This file only cuts it; the caller puts it in the frame of ADR 0146.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import os
import pwd
import selectors
import signal
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Final, Literal, cast

KEPT: Final = 512 * 1024
"""Bytes of what one command prints that are kept; more is read and dropped."""
GRACE: Final = 2.0
"""Seconds between asking a group to end and ending it for good, and for reading what is left in its pipes."""
LOOK: Final = 0.1
"""Seconds between two looks at the clock while a program says nothing."""
ERRORS: Final = "[Written to standard error:]\n"

type Ending = Literal["itself", "time", "stop"]


@dataclass(frozen=True, slots=True)
class Watch:
    """What the caller says and hears while commands run."""

    stop: Callable[[], bool] = lambda: False
    """Says that the running command must end now."""
    began: Callable[[str, int], None] = lambda _says, _group: None
    """Hears what each command is for and the number of its group, to end it if hz itself is gone (`_job_left`)."""


# What must hold before a command starts ------------------------------------------------------------------------------


_OTHERS: Final = stat.S_IWGRP | stat.S_IWOTH


def folder_problem(folder: str) -> str:
    """Why no command may run in this folder now, in plain words; empty when it may."""
    place, me = Path(folder), os.getuid()
    try:
        real, info = place.resolve(strict=True), place.lstat()
    except (OSError, RuntimeError):
        return f"The folder {folder} is not there."
    if not stat.S_ISDIR(info.st_mode) or str(real) != folder:
        return f"{folder} is not the folder you agreed to any more; it leads to another place."
    home = Path.home().resolve()
    if any(_same(real, each) for each in (home, *home.parents)):
        return "hz runs no command in your home folder or in a folder above it; choose a folder inside it."
    if info.st_uid != me:
        return f"The folder {folder} belongs to somebody else."
    if info.st_mode & _OTHERS:
        return f"Other people can write in the folder {folder}; take that right away first."
    above = next((each for each in real.parents if _others_replace_in(each, me)), None)
    return f"Other people can replace the folder {folder}, because they can write in {above}." if above else ""


def _same(one: Path, other: Path) -> bool:
    """Whether both are one folder, also under another name: large and small letters, or a second way to the disk."""
    try:
        return one.samefile(other)
    except OSError:
        return one == other


def _others_replace_in(above: Path, me: int) -> bool:
    """Whether somebody else can put another folder in the place of one in `above`; yes when it can't be read."""
    try:
        info = above.lstat()
    except OSError:
        return True
    return info.st_uid not in {0, me} or bool(info.st_mode & _OTHERS and not info.st_mode & stat.S_ISVTX)


def search_path() -> str:
    """The only folders a program is looked for in."""
    return os.pathsep.join([str(Path.home() / ".local" / "bin"), "/opt/homebrew/bin", "/usr/bin", "/bin"])


def environment() -> dict[str, str]:
    """All the program finds in its environment; nothing of hz's own is handed on."""
    return {
        "PATH": search_path(),
        "HOME": str(Path.home()),
        "USER": pwd.getpwuid(os.getuid()).pw_name,
        "LANG": "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8",
        "TMPDIR": tempfile.gettempdir(),
    }


# One command ---------------------------------------------------------------------------------------------------------


@dataclass(slots=True)
class Printed:
    """What a program prints, read as it comes; both streams share the room."""

    kept: int = KEPT
    """Bytes of it that are kept; more is read and dropped."""
    out: bytearray = field(default_factory=bytearray)
    err: bytearray = field(default_factory=bytearray)
    cut: bool = False
    whole: bool = False
    """Whether both streams came to their end."""

    def follow(self, ready: selectors.BaseSelector, until: float, *, done: Callable[[], bool]) -> bool:
        """Read until `done`, True, or until the clock says `until`, False."""
        while not done():
            if (left := until - time.monotonic()) <= 0:
                return False
            if not ready.get_map():  # both streams are at their end, and the program still runs
                time.sleep(min(LOOK, left))
                continue
            for key, _ in ready.select(min(LOOK, left)):
                if not self._read(cast("IO[bytes]", key.fileobj), key.data):
                    ready.unregister(key.fileobj)
        return True

    def _read(self, stream: IO[bytes], into: bytearray) -> bool:
        """Take what is there now; False at the end of the stream."""
        try:
            data = os.read(stream.fileno(), 65536)
        except BlockingIOError:
            return True
        except OSError:
            return False
        room = self.kept - len(self.out) - len(self.err)
        into += data[:room]
        self.cut = self.cut or len(data) > room
        return bool(data)

    def text(self) -> str:
        """All of it; a byte that is no text becomes a question mark in a box."""
        out, err = (bytes(part).decode(errors="replace") for part in (self.out, self.err))
        between = "\n" if out and err and not out.endswith("\n") else ""
        return out + (between + ERRORS + err if err else "")


@dataclass(slots=True)
class Ended:
    """How a program ended."""

    how: Ending
    code: int
    """Its exit code; below zero the signal that ended it."""
    printed: Printed
    seconds: float


def until_it_ends(  # noqa: PLR0913 - one command, its limits and who watches it
    process: subprocess.Popen[bytes], began: float, limit: float, watch: Watch, says: str, *, kept: int = KEPT
) -> Ended:
    """Read what it prints until it ends, its time is up or hz stops; then end its group and take its end away.

    The caller started it as the leader of a group of its own, with pipes for both outputs.

    Raises:
        ChildProcessError: If something else in this process has already taken its end; then nothing is signalled.
    """
    printed = Printed(kept)
    try:
        how, ended = _followed(process, printed, began + limit, watch, says)
    finally:  # the group has ended for good; from here on the number is free again, and nothing is signalled any more
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(GRACE)
    return Ended(
        how, -signal.SIGKILL if process.returncode is None else process.returncode, printed, round(ended - began, 1)
    )


def _followed(
    process: subprocess.Popen[bytes], printed: Printed, ends_at: float, watch: Watch, says: str
) -> tuple[Ending, float]:
    how: Ending = "itself"
    out, err = cast("IO[bytes]", process.stdout), cast("IO[bytes]", process.stderr)
    with out, err, selectors.DefaultSelector() as ready:
        for stream, into in ((out, printed.out), (err, printed.err)):
            os.set_blocking(stream.fileno(), False)
            ready.register(stream, selectors.EVENT_READ, into)

        def over() -> bool:
            nonlocal how
            how = "stop" if watch.stop() else "itself"
            return how == "stop" or _over(process)

        try:
            watch.began(says, process.pid)
            if not printed.follow(ready, ends_at, done=over):
                how = "time"
            if how != "itself":
                _signal(process, signal.SIGTERM)
                printed.follow(ready, time.monotonic() + GRACE, done=lambda: _over(process))
        finally:
            _signal(process, signal.SIGKILL)  # also what an ended program left behind in its group
        ended = time.monotonic()
        printed.whole = printed.follow(ready, time.monotonic() + GRACE, done=lambda: not ready.get_map())
    return how, ended


def _over(process: subprocess.Popen[bytes]) -> bool:
    """Whether the program has ended; it is only looked at and not taken away, so its number stays its own.

    Raises:
        ChildProcessError: If it is not ours to look at any more.
    """
    return os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None


def _signal(process: subprocess.Popen[bytes], number: signal.Signals) -> None:
    """Signal the group, if hz still holds its leader.

    Raises:
        ChildProcessError: If it does not; then nothing is signalled.
    """
    _over(process)
    # macOS answers EPERM when only ended programs are left in the group.
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, number)


__all__ = [
    "GRACE",
    "KEPT",
    "Ended",
    "Printed",
    "Watch",
    "environment",
    "folder_problem",
    "search_path",
    "until_it_ends",
]
