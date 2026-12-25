"""Runs the commands of one approved job, and nothing else (ADR 0194, point 7).

Everything that decides how a program starts, what it gets, how it ends and what counts as its answer is in this file,
so that a second person can check it here alone:

- No shell. The words go to the program as the person approved them; only the whole words `{today}` and `{yesterday}`
  become a date. The program is a bare name, found in four folders and nowhere else.
- The folder is looked at again before every command: the exact one that was approved, the person's own, and nobody
  else can write in it or put another one in its place.
- The program gets the five variables of `environment`, no input, and no file of hz.
- It is the leader of a group of its own. At its time limit, when hz stops, and after its own end hz ends that group,
  first politely, then for good. It signals the group only while it still holds the leader, whose number therefore can
  belong to nobody else. A program that leaves the group by itself goes on: hz does not hunt it.
- `answered` is said only of a program that ended by itself, in time, with an agreed exit code and a whole answer.
  Everything else is another outcome with a reason, and means: not known.

What a program prints is data from outside. This file only cuts it; the caller puts it in the frame of ADR 0146.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import json
import os
import pwd
import selectors
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import IO, Any, Final, Literal, cast

from heinzel.modules.heinzel._job_models import CommandAnswer, JobCommand, MayCommands

KEPT: Final = 512 * 1024
"""Bytes one command's answer may have; more is read and dropped, and then the answer is not known."""
HEARD: Final = 32 * 1024
"""Bytes of one command's answer the Heinzel hears."""
HEARD_TOGETHER: Final = 128 * 1024
"""Bytes of all answers of a run the Heinzel hears."""
TOGETHER: Final = timedelta(minutes=30)
"""How long all commands of a run may take."""
GRACE: Final = 2.0
"""Seconds between asking a group to end and ending it for good, and for reading what is left in its pipes."""
LOOK: Final = 0.1
"""Seconds between two looks at the clock while a program says nothing."""
ERRORS: Final = "[Written to standard error:]\n"

type Ending = Literal["itself", "time", "stop"]


@dataclass(frozen=True, slots=True)
class Ran:
    """One command after its run."""

    answer: CommandAnswer
    """What is kept with the run, with everything it printed."""
    heard: str
    """What the Heinzel hears of it: after `keep`, and cut at the limits."""


@dataclass(frozen=True, slots=True)
class Watch:
    """What the caller says and hears while commands run."""

    stop: Callable[[], bool] = lambda: False
    """Says that hz itself is about to end: then the running command is ended and no other one starts."""
    began: Callable[[str, int], None] = lambda _says, _group: None
    """Hears what each command is for and the number of its group, to end it if hz itself is gone (`_job_left`)."""
    holds: Callable[[], bool] = lambda: True
    """Says, before each command, whether the person's yes still holds."""


def run_commands(entries: Sequence[MayCommands], day: date, watch: Watch | None = None) -> list[Ran]:
    """Run the commands of all entries one after the other; each gets an answer, whatever became of the one before.

    `day` is the day the run was meant for.
    """
    watch = watch or Watch()
    ends_at, room = time.monotonic() + TOGETHER.total_seconds(), HEARD_TOGETHER
    done: list[Ran] = []
    for folder, command in [(entry.folder, command) for entry in entries for command in entry.commands]:
        left = ends_at - time.monotonic()
        if watch.stop():
            ran = _not_run(command, day, "hz was stopped before it could run.")
        elif not watch.holds():
            ran = _not_run(command, day, "The job was changed, paused or taken back before it could run.")
        elif left <= 0:
            minutes = int(TOGETHER.total_seconds() // 60)
            ran = _not_run(command, day, f"The commands before it used up the {minutes} minutes they have together.")
        elif problem := folder_problem(folder):
            ran = _not_run(command, day, problem)
        elif problem := program_problem(command):
            ran = _not_run(command, day, problem, "missing")
        else:
            ran = _heard(_run(command, folder, day, min(command.timeout_seconds, left), watch), room)
        room -= len(ran.heard.encode())
        done.append(ran)
    return done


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


def program_problem(command: JobCommand) -> str:
    """Why this program can't be started now; empty when it can."""
    name = command.argv[0]
    if "/" in name:
        return f"Name the program without a folder, like python3 or sh, instead of {name}."
    if shutil.which(name, path=search_path()) is None:
        return f"There is no program {name} in the folders hz looks in: {search_path().replace(os.pathsep, ', ')}."
    return ""


def environment() -> dict[str, str]:
    """All the program finds in its environment; nothing of hz's own is handed on."""
    return {
        "PATH": search_path(),
        "HOME": str(Path.home()),
        "USER": pwd.getpwuid(os.getuid()).pw_name,
        "LANG": "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8",
        "TMPDIR": tempfile.gettempdir(),
    }


def words(command: JobCommand, day: date) -> list[str]:
    """The words of the command on this day."""
    dates = {"{today}": day.isoformat(), "{yesterday}": (day - timedelta(days=1)).isoformat()}
    return [command.argv[0], *(dates.get(word, word) for word in command.argv[1:])]


# One command ---------------------------------------------------------------------------------------------------------


@dataclass(slots=True)
class _Printed:
    """What a program prints, read as it comes; both streams share the room."""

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
        room = KEPT - len(self.out) - len(self.err)
        into += data[:room]
        self.cut = self.cut or len(data) > room
        return bool(data)

    def text(self) -> str:
        """All of it; a byte that is no text becomes a question mark in a box."""
        out, err = (bytes(part).decode(errors="replace") for part in (self.out, self.err))
        between = "\n" if out and err and not out.endswith("\n") else ""
        return out + (between + ERRORS + err if err else "")


@dataclass(slots=True)
class _Ended:
    """How a program ended."""

    how: Ending
    code: int
    """Its exit code; below zero the signal that ended it."""
    printed: _Printed
    seconds: float


def _run(command: JobCommand, folder: str, day: date, limit: float, watch: Watch) -> Ran:
    argv, began = words(command, day), time.monotonic()
    said: dict[str, Any] = {"says": command.says, "command": shlex.join(argv)}
    program = shutil.which(argv[0], path=search_path()) or ""
    try:
        process = subprocess.Popen(  # noqa: S603 - the words the person approved, no shell
            [program, *argv[1:]],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=folder,
            env=environment(),
            start_new_session=True,
            close_fds=True,
        )
    except (OSError, ValueError) as exc:
        why = (exc.strerror if isinstance(exc, OSError) else None) or "its words can't be handed over"
        return Ran(CommandAnswer(**said, outcome="failed", note=f"It could not be started: {why}."), "")
    try:
        ended = _until_it_ends(process, began, limit, watch, command.says)
    except ChildProcessError:
        note = "It ran, but how it ended is not known."
        return Ran(CommandAnswer(**said, outcome="failed", seconds=_since(began), note=note), "")
    outcome, note = _judged(command, ended, limit)
    heard = ended.printed.text()
    answer = CommandAnswer(
        **said,
        outcome=outcome,
        exit_code=ended.code if ended.code >= 0 else None,
        seconds=ended.seconds,
        output=heard,
        cut=ended.printed.cut,
        note=note,
    )
    if not command.keep:
        return Ran(answer, heard)
    if outcome != "answered":
        return Ran(answer, "")  # what it printed may hold more than the person chose to be heard
    kept, note = _only(bytes(ended.printed.out), command.keep)
    if kept is None:
        return Ran(answer.model_copy(update={"outcome": "failed", "note": note}), "")
    return Ran(answer.model_copy(update={"note": note}), kept)


def _until_it_ends(process: subprocess.Popen[bytes], began: float, limit: float, watch: Watch, says: str) -> _Ended:
    """Read what it prints until it ends, its time is up or hz stops; then end its group and take its end away.

    Raises:
        ChildProcessError: If something else in this process has already taken its end; then nothing is signalled.
    """
    printed = _Printed()
    try:
        how, ended = _followed(process, printed, began + limit, watch, says)
    finally:  # the group has ended for good; from here on the number is free again, and nothing is signalled any more
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(GRACE)
    return _Ended(
        how, -signal.SIGKILL if process.returncode is None else process.returncode, printed, round(ended - began, 1)
    )


def _followed(
    process: subprocess.Popen[bytes], printed: _Printed, ends_at: float, watch: Watch, says: str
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


def _since(began: float) -> float:
    return round(time.monotonic() - began, 1)


# What counts as an answer --------------------------------------------------------------------------------------------


def _judged(command: JobCommand, ended: _Ended, limit: float) -> tuple[Literal["answered", "failed", "timed-out"], str]:
    if ended.how == "time":
        return "timed-out", f"It was not ready after {limit:.0f} seconds, so hz ended it."
    reasons = (
        (ended.how == "stop", "hz was stopped while it ran, and ended it."),
        (ended.code < 0, f"Something ended it from outside (signal {-ended.code})."),
        (ended.code not in command.codes, f"It ended with exit code {ended.code}, which does not count as an answer."),
        (ended.printed.cut, f"It printed more than {KEPT // 1024} KiB; without the rest the answer is not known."),
        (not ended.printed.whole, "Something it started goes on and may still print, so this may not be all of it."),
    )
    why = next((reason for holds, reason in reasons if holds), "")
    return "failed" if why else "answered", why


def _only(printed: bytes, keep: Sequence[str]) -> tuple[str | None, str]:
    """The approved keys of a JSON answer, and which are missing; None and why when it is no such answer."""
    try:
        found = json.loads(printed)
    except (ValueError, RecursionError):
        return None, "Its answer is not JSON, so the keys you chose can't be read from it."
    kept: dict[str, Any] = {}
    for path in keep:
        value = found
        for key in path.split("."):
            if not isinstance(value, Mapping) or key not in value:
                break
            value = cast("Mapping[str, Any]", value)[key]
        else:
            kept[path] = value
    missing = ", ".join(path for path in keep if path not in kept)
    if not kept:
        return None, f"Its answer has none of the keys you chose: {missing}."
    text = json.dumps(kept, ensure_ascii=False, indent=1).encode(errors="replace").decode()  # half a character
    return text, f"Missing in its answer: {missing}." if missing else ""


def _heard(ran: Ran, room: int) -> Ran:
    """Cut what the Heinzel hears at the limits; an answer it can't hear to the end is not known to it."""
    data, limit = ran.heard.encode(), min(HEARD, room)
    if len(data) <= limit:
        return ran
    what = f"more than {HEARD // 1024} KiB" if limit == HEARD else "more than what is left for all answers together"
    note = f"The Heinzel hears only the beginning, because the answer has {what}; so it is not known to it."
    outcome = "failed" if ran.answer.outcome == "answered" else ran.answer.outcome
    cut = {"outcome": outcome, "cut": True, "note": " ".join(filter(None, [ran.answer.note, note]))}
    return Ran(ran.answer.model_copy(update=cut), data[: max(0, limit)].decode(errors="ignore"))


def _not_run(command: JobCommand, day: date, why: str, outcome: Literal["missing", "not-run"] = "not-run") -> Ran:
    line = shlex.join(words(command, day))
    return Ran(CommandAnswer(says=command.says, command=line, outcome=outcome, note=why), "")


__all__ = [
    "HEARD",
    "HEARD_TOGETHER",
    "KEPT",
    "TOGETHER",
    "Ran",
    "Watch",
    "environment",
    "folder_problem",
    "program_problem",
    "run_commands",
    "search_path",
    "words",
]
