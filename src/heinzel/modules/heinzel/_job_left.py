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
import platform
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
_ENDED: Final = 5
"""The state of a process that has ended and waits for its parent (SZOMB)."""


def born(pid: int) -> str:
    """The moment this process was born, in words no other process with its number has; empty when it is gone.

    It is the moment the system wrote down then, so a clock that is set later changes nothing.
    """
    if platform.system() == "Darwin":
        return _born_on_a_mac(pid)
    try:
        boot = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
        fields = Path(f"/proc/{pid}/stat").read_bytes().rpartition(b")")[2].split()
        return f"{boot}:{int(fields[19])}" if fields[0] != b"Z" else ""
    except (OSError, ValueError, IndexError):
        return ""


def _born_on_a_mac(pid: int) -> str:
    """Its start in seconds and microseconds, from `proc_bsdinfo` (libproc.h); an ended one has none any more."""
    import ctypes  # noqa: PLC0415 - asked for a run, its commands and what one of them left

    size, info = 136, ctypes.create_string_buffer(136)
    if ctypes.CDLL(None).proc_pidinfo(pid, 3, ctypes.c_uint64(0), info, size) != size:  # 3: PROC_PIDTBSDINFO
        return ""
    if int.from_bytes(info.raw[4:8], sys.byteorder) == _ENDED:
        return ""
    seconds, micros = (int.from_bytes(info.raw[at : at + 8], sys.byteorder) for at in (120, 128))
    return f"{seconds}.{micros:06d}"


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
        """End the command it left, if there is proof that it is that command; what there is to say about it.

        The proof is its leader: the same number, born at the same moment, still at the head of its own group. While it
        holds, every program of the group is noted with its own birth, and each of them is ended for good by that.
        """
        left = _programs_in(self.group) if self.group else {}
        if not left:
            return ""
        what = f"Its command for “{self.command}”"
        if not self.group_born or left.get(self.group) != self.group_born:
            return f"{what} may still run. hz can't prove which process it is, so it left it alone."
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(self.group, signal.SIGTERM)
        if _wait_for_the_end(self.group, left):
            for pid, moment in _programs_in(self.group).items():
                if left.get(pid) == moment:
                    with contextlib.suppress(ProcessLookupError, PermissionError):
                        os.kill(pid, signal.SIGKILL)
            if _wait_for_the_end(self.group, {}):
                return f"{what} still ran. hz told it to stop, but something it started still runs."
        return f"{what} still ran, and hz has ended it."


def _programs_in(group: int) -> dict[int, str]:
    """Every running program of the group with the moment it was born; one that has ended is none."""
    import psutil  # noqa: PLC0415 - only when a run was cut off

    found: dict[int, str] = {}
    for pid in psutil.pids():
        try:
            if os.getpgid(pid) == group and (moment := born(pid)):
                found[pid] = moment
        except OSError:
            continue
    return found


def _wait_for_the_end(group: int, noted: dict[int, str]) -> bool:
    """Whether anything of the group still runs after the time it gets; `noted` gains what it starts meanwhile."""
    until = time.monotonic() + GRACE
    while found := _programs_in(group):
        if any(noted.get(pid) == moment for pid, moment in found.items()):
            noted |= found  # started while one that is known to be of the group still ran
        if time.monotonic() > until:
            return True
        time.sleep(0.05)
    return False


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
