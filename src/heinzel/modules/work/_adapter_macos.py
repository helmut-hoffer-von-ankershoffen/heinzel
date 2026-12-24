"""Starting, finding and ending a program inside the boundary, with what macOS offers.

`sandbox-exec` is marked deprecated since macOS 10.12 and still what other coding programs and build tools use. When a
system no longer has it, or reads the rules differently, the proof fails and no session starts: never one without.
"""

import ctypes
import hashlib
import os
import plistlib
import secrets
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from heinzel import HeinzelError
from heinzel.modules.work._adapter_gate import Dial, Gate, dial
from heinzel.modules.work._boundary import Boundary
from heinzel.modules.work._rules import Rule, digest, profile, rules

SANDBOX = "/usr/bin/sandbox-exec"
VERSION = Path("/System/Library/CoreServices/SystemVersion.plist")
LAUNCHER = """\
import ctypes, os, sys
system = ctypes.CDLL(None)
if system.task_set_special_port(ctypes.c_uint.in_dll(system, "mach_task_self_"), 4, 0) != 0:
    sys.exit("No work session: this Mac did not let go of its launchd.")
os.execv(sys.argv[1], sys.argv[1:])
"""
"""Drops the line to launchd (`TASK_BOOTSTRAP_PORT`) before the sandbox starts, for the program and all its children.

No rule of a profile stops `launchctl disable`, which would switch off a job of the person for good; a program without
this port can't ask launchd for anything, nor any other service of the system."""
ASKED = 1.0
"""Seconds the session's processes have after they were asked to end."""
LIMIT = 2.0
"""Seconds after which every one of them has ended (ADR 0192, 9)."""
OWN_PROCESSES = 4  # PROC_UID_ONLY
GLOBAL_NAME = 2 | 0x40000000  # SANDBOX_FILTER_GLOBAL_NAME, and no line in the system's log
MARK = "dev.heinzel.work."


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
            real = self.path.resolve(strict=True)
            with real.open("rb") as file:
                return Measured(real, self.version, hashlib.file_digest(file, "sha256").hexdigest())
        except OSError as exc:
            msg = f"No work session: there is no program {self.path}."
            raise HeinzelError(msg) from exc


@dataclass(frozen=True, slots=True)
class Stopped:
    """How a stop ended."""

    left: tuple[int, ...]
    """Processes of the session that still ran after the limit; none when all went well."""
    seconds: float


@dataclass(slots=True)
class Session:
    """A program that runs inside the boundary, with the only way out it has."""

    process: subprocess.Popen[bytes]
    gate: Gate
    mark: str
    clock: Callable[[], float] = field(default=time.monotonic)

    def stop(self) -> Stopped:
        """Ask every process of the session to end, then end what is left, all within two seconds.

        The group is signalled only while its first process has not been collected, for until then no other group can
        have its number. A child that left the group is known by the session's mark, which the system keeps.
        """
        started = self.clock()
        self._signal(signal.SIGTERM)
        while self._running() and self.clock() - started < ASKED:
            time.sleep(0.01)
        while (left := self._running()) and self.clock() - started < LIMIT:
            self._signal(signal.SIGKILL)
            time.sleep(0.01)
        self.gate.close()
        return Stopped(tuple(left), self.clock() - started)

    def _running(self) -> list[int]:
        """Who still runs: the first process, before and after it entered the sandbox, and everyone with the mark."""
        first = [] if self.process.poll() is not None else [self.process.pid]
        return sorted({*first, *marked(self.mark)})

    def _signal(self, number: signal.Signals) -> None:
        if self.process.poll() is None:
            _ignoring(os.killpg, self.process.pid, number)
        for pid in marked(self.mark):
            _ignoring(os.kill, pid, number)


def _ignoring(act: Callable[[int, int], None], pid: int, number: int) -> None:
    try:
        act(pid, number)
    except (ProcessLookupError, PermissionError):  # it ended in between
        return


def marked(mark: str) -> list[int]:
    """The processes of this user that run in the sandbox with this mark: a process can't leave its sandbox.

    Asked is whether a process may look up the mark, and whether it may look up a name beside it. Only the session may
    do the one and not the other: a program without a sandbox may do both, one in another sandbox neither.

    Raises:
        HeinzelError: If this system can't tell.
    """
    try:
        check = ctypes.CDLL(None).sandbox_check
        listed = ctypes.CDLL("/usr/lib/libproc.dylib").proc_listpids
    except (AttributeError, OSError) as exc:
        msg = "No work session: this system does not say which processes belong to it."
        raise HeinzelError(msg) from exc
    check.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]  # the name follows as a variable argument
    size = 4 * (listed(OWN_PROCESSES, os.getuid(), None, 0) // 4 + 512)
    pids = (ctypes.c_int * (size // 4))()
    count = listed(OWN_PROCESSES, os.getuid(), pids, size) // 4

    def may(pid: int, name: str) -> int:
        return int(check(pid, b"mach-lookup", GLOBAL_NAME, ctypes.c_char_p(name.encode())))

    return [
        pid
        for pid in pids[:count]
        if pid > 1 and pid != os.getpid() and may(pid, mark) == 0 and may(pid, f"{mark}.other") == 1
    ]


def system_version() -> str:
    """Which macOS this is, with its build.

    Raises:
        HeinzelError: If this is another system, or it has no sandbox to start.
    """
    if sys.platform != "darwin":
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
    mark = MARK + secrets.token_hex(16)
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
