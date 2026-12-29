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
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from heinzel import HeinzelError
from heinzel.services.core._left_programs import born, end_group
from heinzel.services.core._private_control import private_read, private_write
from heinzel.services.core._runs_at_work import FOLDER


def folder_of(state_dir: Path) -> Path:
    """Where the files of the runs that go on are."""
    return state_dir.resolve() / FOLDER


class RunFile:
    """The file of a run that goes on in this process, or in the one it was handed to."""

    def __init__(
        self, state_dir: Path, session: str, run_id: str, *, pid: int | None = None, until: datetime | None = None
    ) -> None:
        """`pid`: the process that carries it out, if not this one. `until`: hz's own update waits for it so long."""
        self._path = folder_of(state_dir) / f"{run_id}.json"
        pid = os.getpid() if pid is None else pid
        self._said: dict[str, Any] = {"session": session, "run": run_id, "pid": pid, "born": born(pid)}
        if until is not None:
            self._said["until"] = until.timestamp()

    @contextmanager
    def held(self) -> Generator[None]:
        """Keep the file while the block runs.

        Yields:
            Nothing.
        """
        self.write()
        try:
            yield
        finally:
            self._path.unlink(missing_ok=True)

    @contextmanager
    def kept_unless(self, *errors: type[Exception]) -> Generator[None]:
        """Write the file and leave it for whoever goes on, unless the block ends with one of these errors.

        Yields:
            Nothing.
        """
        self.write()
        try:
            yield
        except errors:
            self._path.unlink(missing_ok=True)
            raise

    def began(self, says: str, group: int) -> None:
        """Note the command that runs now, by the number of its group."""
        self._said |= {"command": says, "group": group, "group_born": born(group)}
        self.write()

    def write(self) -> None:
        """Put it down as it is now."""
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

        What counts as proof is said in `heinzel.services.core._left_programs`.
        """
        what = f"Its command for “{self.command}”"
        return {
            "gone": "",
            "not proven": f"{what} may still run. hz can't prove which process it is, so it left it alone.",
            "still runs": f"{what} still ran. hz told it to stop, but something it started still runs.",
            "ended": f"{what} still ran, and hz has ended it.",
        }[end_group(self.group, self.group_born)]


def at_work(state_dir: Path) -> list[str]:
    """The runs in folders that go on now: each has a process of its own and says until when."""
    found = list[str]()
    for path in folder_of(state_dir).glob("*.json"):
        with contextlib.suppress(HeinzelError, OSError, ValueError, KeyError, TypeError, AttributeError):
            said = cast("dict[str, Any]", json.loads(private_read(path)))
            if "until" in said and born(int(said["pid"])) == str(said["born"]) != "":
                found.append(str(said["run"]))
    return found


def going(state_dir: Path, session: str) -> list[str]:
    """The runs of this Heinzel that a process still carries out, from the moment they begin."""
    found = list[str]()
    for path in folder_of(state_dir).glob("*.json"):
        with contextlib.suppress(HeinzelError, OSError, ValueError, KeyError, TypeError, AttributeError):
            said = cast("dict[str, Any]", json.loads(private_read(path)))
            if said["session"] == session and born(int(said["pid"])) == str(said["born"]) != "":
                found.append(str(said["run"]))
    return found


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
        if not moment or born(pid) != moment:  # without a moment it had ended before its file was written
            found.append(left)
    return found
