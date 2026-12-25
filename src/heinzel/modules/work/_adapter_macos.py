"""Starting, finding and ending a program inside the boundary, with what macOS offers.

`sandbox-exec` is marked deprecated since macOS 10.12 and still what other coding programs and build tools use. When a
system no longer has it, or reads the rules differently, the proof fails and no session starts: never one without.
"""

__lazy_modules__ = ["heinzel.modules.work._adapter_mark", "heinzel.modules.work._folders"]

import hashlib
import os
import plistlib
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from heinzel import HeinzelError
from heinzel.modules.work._adapter_gate import Dial, Gate, dial
from heinzel.modules.work._adapter_mark import System, members, new_mark
from heinzel.modules.work._boundary import Boundary
from heinzel.modules.work._folders import disk_path
from heinzel.modules.work._rules import Rule, digest, profile, rules

SANDBOX = "/usr/bin/sandbox-exec"
VERSION = Path("/System/Library/CoreServices/SystemVersion.plist")
LAUNCHER = """\
import ctypes, os, sys
system = ctypes.CDLL(None)
me = ctypes.c_uint.in_dll(system, "mach_task_self_")
if system.mach_ports_register(me, None, 0) or system.task_set_special_port(me, 4, 0):
    sys.exit("No work session: this Mac did not let go of its launchd.")
os.execv(sys.argv[1], sys.argv[1:])
"""
"""Drops the line to launchd before the sandbox starts, for the program and all its children: the port that is meant
for it (`TASK_BOOTSTRAP_PORT`), and the copy among the registered ports, which every program inherits as well.

No rule of a profile stops `launchctl disable`, which would switch off a job of the person for good. A program without
these ports can't ask launchd for anything, nor any other service of the system."""
ASKED = 1.0
"""Seconds the session's processes have after they were asked to end."""
LIMIT = 2.0
"""Seconds after which every one of them has ended (ADR 0192, 9)."""
READINGS = 5
"""How often in a row nobody may be found: a child that is born while its parent ends can be missed once."""
AGAIN = 5
"""How often the first process is looked up for one signal: on its way into the sandbox it changes twice."""
PAUSE = 0.01


@dataclass(frozen=True, slots=True)
class Measured:
    """A program as it was found: its real path, version and digest."""

    path: Path
    version: str
    digest: str


@dataclass(frozen=True, slots=True)
class Program:
    """The program of a session: which file it is and which version it says it is."""

    path: Path
    version: str

    def measured(self) -> Measured:
        """The file behind the path and its digest now.

        Raises:
            HeinzelError: If there is no such program.
        """
        try:
            found = self.path.resolve(strict=True)
            real = disk_path(found.parent) / found.name  # of a file with two names the disk may tell the other
            with real.open("rb") as file:
                return Measured(real, self.version, hashlib.file_digest(file, "sha256").hexdigest())
        except OSError as exc:
            msg = f"No work session: there is no program {self.path}."
            raise HeinzelError(msg) from exc


@dataclass(frozen=True, slots=True)
class Stopped:
    """How a stop ended."""

    left: tuple[int, ...]
    """Processes of the session that still ran after the limit. None means: looked for `READINGS` times, and gone."""
    seconds: float


@dataclass(slots=True)
class Session:
    """A program that runs inside the boundary, with the only way out it has."""

    process: subprocess.Popen[bytes]
    gate: Gate
    mark: str
    clock: Callable[[], float] = field(default=time.monotonic)

    def stop(self) -> Stopped:
        """End every process of the session within two seconds, then close its only way out.

        Raises:
            HeinzelError: If the system can't tell who still runs. Whoever could be told was ended.
        """
        try:
            return _end(self.mark, self.process, self.clock)
        finally:
            self.gate.close()


def _end(mark: str, first: subprocess.Popen[bytes], clock: Callable[[], float]) -> Stopped:
    """Ask every process with the mark to end, then end what is left.

    Raises:
        HeinzelError: If it can't be told who still runs.
    """
    started = clock()
    found = _round(mark, first, signal.SIGTERM)
    while found and clock() - started < ASKED:
        time.sleep(PAUSE)
        found = _round(mark, first)
    quiet, until = 0, max(started + LIMIT, clock() + LIMIT - ASKED)  # there is time for this, also if hz was held up
    while True:
        found = _round(mark, first, signal.SIGKILL)
        quiet = 0 if found else quiet + 1
        if quiet == READINGS or (found and clock() >= until):
            break
        time.sleep(0 if found else PAUSE)
    if isinstance(found, HeinzelError):
        raise found
    return Stopped(tuple(found), clock() - started)


def _round(mark: str, first: subprocess.Popen[bytes], number: signal.Signals | None = None) -> list[int] | HeinzelError:
    """Signal everybody, if there is a signal, and tell who runs then, or why nobody can say."""
    try:
        if number:
            _signal(mark, first, number)
        return _running(mark, first)
    except HeinzelError as exc:
        return exc


def _running(mark: str, first: subprocess.Popen[bytes]) -> list[int]:
    """Who still runs: the first process, before and after it entered the sandbox, and everyone with the mark."""
    here = [first.pid] if first.poll() is None else []
    return sorted({*here, *marked(mark)})


def _signal(mark: str, first: subprocess.Popen[bytes], number: signal.Signals) -> None:
    """Signal each process once: many programs take a second request to end for an order to drop everything."""
    own = _signal_first(first, number)
    for one in members(mark):  # each as soon as it is found: one that forks and ends is soon another
        if one.pid != own:
            one.signal(number)


def _signal_first(first: subprocess.Popen[bytes], number: signal.Signals) -> int:
    """Signal the process hz started, also before it is in its sandbox; its number, or 0 if it has ended.

    It is hz's own child, and until hz has collected it nobody else gets its number. So the life that is looked up
    before hz sees that it isn't collected is its own, even if another thread collects it right after.
    """
    for _ in range(AGAIN):  # its life is another one with each program it starts in its place
        try:
            life = System().life(first.pid)
        except HeinzelError:  # nobody can be told from others here, but a child of hz that isn't collected is hz's
            first.send_signal(number)
            return first.pid
        if first.poll() is not None or life is None:
            return 0
        if life.signal(number):
            return first.pid
    return 0


def marked(mark: str) -> list[int]:
    """The processes of this user that run in the sandbox with this mark: a process can't leave its sandbox.

    Raises:
        HeinzelError: If this system can't tell.
    """
    return [one.pid for one in members(mark)]


def _on_macos() -> bool:
    """A question of its own, for a type checker on another system takes everything behind the comparison for dead."""
    return sys.platform == "darwin"


def system_version() -> str:
    """Which macOS this is, with its build.

    Raises:
        HeinzelError: If this is another system, or it has no sandbox to start.
    """
    if not _on_macos():
        msg = "Work sessions need macOS: on this system hz has no boundary to set around a program yet."
        raise HeinzelError(msg)
    if not os.access(SANDBOX, os.X_OK):
        msg = f"No work session: this macOS has no {SANDBOX} any more, and hz has no other boundary yet."
        raise HeinzelError(msg)
    found = plistlib.loads(VERSION.read_bytes())
    return f"{found['ProductVersion']} ({found['ProductBuildVersion']})"


def rules_digest(toolchains: int) -> str:
    """The digest of everything that makes the boundary: the profile's text and what runs before it."""
    return digest(profile(rules(toolchains)), LAUNCHER)


def launch(  # noqa: PLR0913 - what a proof varies
    boundary: Boundary,
    program: Path,
    arguments: Sequence[str],
    *,
    own: Mapping[str, str],
    dial_: Dial = dial,
    change: Callable[[tuple[Rule, ...]], Sequence[Rule]] = tuple,
    launcher: str = LAUNCHER,
) -> Session:
    """Start a program inside a checked boundary. Only `Boundaries` calls this: it asks for the proof first.

    Args:
        boundary: The boundary, checked.
        program: The program's real path.
        arguments: What the program is started with.
        own: The environment hz runs in, of which a few names pass.
        dial_: How the gate connects.
        change: Takes a rule out or puts one in, for the tests of the proof.
        launcher: What runs before the sandbox, for the same tests.
    """
    gate = Gate(boundary.hosts, dial_)
    mark = new_mark()
    values = boundary.parameters(program, gate.port, mark)
    text = profile(change(rules(len(boundary.toolchains))))
    command = [
        *(sys.executable, "-I", "-S", "-c", launcher),
        *(SANDBOX, "-p", text, *(f"-D{name}={value}" for name, value in values.items())),
        *(str(program), *arguments),
    ]
    try:
        process = subprocess.Popen(  # noqa: S603 - an argument list; the program is a checked path
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=boundary.worktree,
            env=boundary.environment(gate.port, own),
            start_new_session=True,
        )
    except BaseException:
        gate.close()
        raise
    return Session(process, gate, mark)
