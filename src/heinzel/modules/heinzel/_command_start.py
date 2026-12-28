"""Starting a command: what it may use, and its keeper, a small process of its own that watches and ends it (ADR 0224).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._command_ending",
]

import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Final, NamedTuple

from heinzel.modules.heinzel import _command_fence as fence
from heinzel.modules.heinzel import _command_keeper as keeper
from heinzel.modules.heinzel._command_ending import KEEPER
from heinzel.modules.heinzel._command_models import Asked, Command, Ended
from heinzel.modules.heinzel._space_record import Change
from heinzel.services.core._left_programs import born
from heinzel.services.core._private_control import private_write

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud


_PROGRAMS: Final = ("bash", "rg", "git", "python3", "node")
_proven: set[tuple[Path, int]] = set()


class Reach(NamedTuple):
    """What one command may use, and what that makes of what it prints and writes."""

    openings: fence.Openings
    outside: int
    read: bool


@dataclass(slots=True)
class Running:
    """A command that has been started, or why it was not."""

    asked: Asked
    about: Command | None = None
    problem: str = ""
    asks: bool = False
    """Whether it was not started because its person has to say yes first."""
    pipe: int = -1
    ended: Ended | None = None
    changes: list[Change] = field(default_factory=list[Change])
    hidden: int = 0
    """How many places stayed closed to it because they may hold a stranger's words."""


def programs() -> dict[str, Path]:
    """What is here of the programs a Heinzel is told about."""
    path = ":".join([*fence.FOLDERS, os.environ.get("PATH", "")])
    found = {name: shutil.which(name, path=path) for name in _PROGRAMS}
    real = {name: Path(place) for name, place in found.items() if place}
    if not any(each.exists() for each in fence.toolchains() if "Developer" in str(each)):
        # Without Apple's tools these two only ask to install them.
        real = {
            name: at for name, at in real.items() if name not in {"git", "python3"} or at.parent != Path("/usr/bin")
        }
    return real


def with_programs(openings: fence.Openings, home: Path) -> fence.Openings:
    """The same with the private folder of the command, and with programs that lie outside of every open folder."""
    tools, apart = [*fence.toolchains(), *map(Path, ("/usr/bin", "/bin"))], list[Path]()
    for name, place in programs().items():
        real = place.resolve()
        if name == "rg" and not any(real.is_relative_to(each) for each in tools):
            (home / "bin" / name).symlink_to(real)
            apart.append(real)
    return replace(openings, home=home, programs=tuple(apart))


def service_of(crud: "SessionCrud") -> int:
    """The process with which every command ends; 0 at a terminal, where hz lives as long as one answer."""
    how = crud.repository.authentication
    if how == "daemon":
        return os.getppid()  # a run of a job is a child of the background service
    return os.getpid() if how in {"web-session", "web-device", "api-bearer", "self-chat"} else 0


def prove(root: Path, closed: Iterable[Path]) -> None:
    """Try the fence once in each process of hz. `root`: where a home can be made; `closed`: what it must not open.

    Raises:
        HeinzelError: If it does not hold.
    """
    key = (root, os.getpid())
    if key in _proven:
        return
    home = root / f"proof-{secrets.token_hex(6)}"
    home.mkdir(mode=0o700, parents=True)
    try:
        fence.prove(home, closed)
    finally:
        shutil.rmtree(home, ignore_errors=True)
    _proven.add(key)


def keep(folder: Path, out: Path) -> int:
    """Start the keeper of a command; the pipe that closes when the command has ended.

    Raises:
        OSError: If it can't be started.
    """
    python = str(Path(getattr(sys, "_base_executable", "") or sys.executable).resolve())
    read, write = os.pipe()
    log = os.open(folder / "keeper.log", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    prints = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        process = subprocess.Popen(  # noqa: S603 - this interpreter and hz's own file
            [python, "-I", "-S", "-B", str(Path(keeper.__file__).resolve()), str(folder), str(prints), str(write)],
            cwd="/",
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            pass_fds=(prints, write),
            start_new_session=True,
        )
    except OSError:
        os.close(read)
        raise
    finally:
        for each in (write, log, prints):
            os.close(each)
    private_write(folder / KEEPER, json.dumps({"pid": process.pid, "born": born(process.pid)}))
    # A server goes on beside it and must take its end away, or it would seem to be there for ever.
    threading.Thread(target=process.wait, name="hz-command-end", daemon=True).start()
    return read


__all__ = ["Reach", "Running", "keep", "programs", "prove", "service_of", "with_programs"]
