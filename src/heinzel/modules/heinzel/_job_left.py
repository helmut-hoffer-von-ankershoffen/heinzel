"""What a run leaves behind when hz itself is ended for good in the middle of it, and who tidies up (ADR 0194).

While a run goes on, one small private file says which process runs it and which group its command has, each with the
moment it was born. The background service looks at these files every minute as long as there are any. A run whose
process is gone is over: hz says so in the run and in the chat, and ends the command it left, but only with proof that
the process is that command: the same number, born at the same moment, still the leader of its own group and the
person's own. Without that proof the process is left alone, and the run says so.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import json
import os
import signal
import sys
import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, cast

from heinzel import HeinzelError
from heinzel.services.core._private_control import private_read, private_write

FOLDER: Final = "heinzel-job-runs"
"""In hz's state folder."""
GRACE: Final = 2.0
"""Seconds between asking a left command to end and ending it for good."""


def born(pid: int) -> str:
    """The moment this process was born, in words no other process with its number has; empty when it is gone."""
    if sys.platform == "linux":
        try:
            boot = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
            fields = Path(f"/proc/{pid}/stat").read_bytes().rpartition(b")")[2].split()
            return f"{boot}:{int(fields[19])}"
        except (OSError, ValueError, IndexError):
            return ""
    import psutil  # noqa: PLC0415 - asked once for a run and once for each of its commands

    try:
        return repr(psutil.Process(pid).create_time())
    except psutil.Error:
        return ""


def folder_of(state_dir: Path) -> Path:
    """Where the files of the runs that go on are."""
    return state_dir.resolve() / FOLDER


class RunFile:
    """The file of a run that goes on in this process."""

    def __init__(self, state_dir: Path, session: str, run_id: str) -> None:
        self._path = folder_of(state_dir) / f"{run_id}.json"
        self._said: dict[str, Any] = {"session": session, "run": run_id, "pid": os.getpid(), "born": born(os.getpid())}

    @contextmanager
    def held(self) -> Generator[None]:
        """Keep the file while the block runs.

        Yields:
            Nothing.
        """
        self._write()
        try:
            yield
        finally:
            self._path.unlink(missing_ok=True)

    def began(self, says: str, group: int) -> None:
        """Note the command that runs now, by the number of its group."""
        self._said |= {"command": says, "group": group, "group_born": born(group)}
        self._write()

    def _write(self) -> None:
        private_write(self._path, json.dumps(self._said))


@dataclass(frozen=True, slots=True)
class LeftRun:
    """A run whose process is gone, from its file."""

    path: Path
    session: str
    run_id: str
    command: str
    """What its last command is for; empty when it had not started one."""
    group: int
    group_born: str

    def end_command(self) -> str:
        """End the command it left, if there is proof that it is that command; what there is to say about it."""
        if not self.group or not (born(self.group) or _anything_in(self.group)):
            return ""
        what = f"Its command for “{self.command}”"
        if not self._ours():
            return f"{what} may still run. hz can't prove which process it is, so it left it alone."
        for number in (signal.SIGTERM, signal.SIGKILL):
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self.group, number)
            until = time.monotonic() + GRACE
            while self._ours() and time.monotonic() < until:
                time.sleep(0.05)
            if not self._ours():
                return f"{what} still ran, and hz has ended it."
        return f"{what} still runs, and hz can't end it."

    def _ours(self) -> bool:
        """Whether the leader is this very process: its number, the moment it was born, and still its own group."""
        try:
            return (
                bool(self.group_born) and born(self.group) == self.group_born and os.getpgid(self.group) == self.group
            )
        except OSError:
            return False


def _anything_in(group: int) -> bool:
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def left_runs(state_dir: Path) -> list[LeftRun]:
    """The runs whose process is gone. An unreadable file is taken away: it names nothing that could be ended."""
    found: list[LeftRun] = []
    for path in sorted(folder_of(state_dir).glob("*.json")):
        try:
            said = cast("dict[str, Any]", json.loads(private_read(path)))
            pid, moment = int(said["pid"]), str(said["born"])
            left = LeftRun(
                path=path,
                session=str(said["session"]),
                run_id=str(said["run"]),
                command=str(said.get("command", "")),
                group=max(0, int(said.get("group", 0))),
                group_born=str(said.get("group_born", "")),
            )
        except FileNotFoundError:
            continue
        except (HeinzelError, OSError, ValueError, KeyError, TypeError, AttributeError):
            path.unlink(missing_ok=True)
            continue
        if born(pid) != moment:
            found.append(left)
    return found
