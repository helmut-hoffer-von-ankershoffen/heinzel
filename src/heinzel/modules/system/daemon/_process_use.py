"""What a process holds in memory, and how long it waited for a processor, as the system itself counts it.

Resident memory is only what is in RAM at the moment. A Mac short of memory compresses or swaps what an idle process
holds within seconds, so a process of 400 MB reads as one of 12. And a run that is not given a processor looks exactly
like one that hangs, unless one asks how long it was ready to run and had to wait.
"""

import contextlib
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

WAIT_MAX = 3600.0
"""A run gets at most this much longer (seconds) for having waited for a processor: then it ends, whatever it does."""
LOOK_EVERY = 15.0
"""A process that limits its own job looks at how long it waited this often (seconds)."""

_USAGE_V4 = 4
_WORDS = 37  # `rusage_info_v4` of <sys/resource.h>: 37 fields of eight bytes, the first two a UUID
_USER, _SYSTEM, _FOOTPRINT, _RUNNABLE = 2, 3, 9, 36
_TASK_INFO, _TASK_INTS = 4, 24  # `proc_taskinfo` of <sys/proc_info.h>: six fields of eight bytes, then twelve of four
_SWITCHES, _READY = 20, 22
_PROC = Path("/proc")


@dataclass(frozen=True, slots=True)
class ProcessUse:
    """One process, without its descendants."""

    memory: int
    """Bytes it holds, in RAM, compressed or on disk."""
    waited: float | None
    """Seconds since its start in which its threads were ready to run and no processor was free, added up; None if the
    system doesn't say. A stretch that still goes on may be missing: `Waited` adds it."""
    ran: float = 0.0
    """Seconds of processor time since its start."""
    ready: bool = False
    """Whether one of its threads is ready to run at this moment."""
    turns: int = 0
    """How often its threads were given a processor, or gave one back."""


@dataclass(slots=True)
class Waited:
    """How long one process waited for a processor since its start, asked again and again.

    The system adds a stretch only when it ends. In macOS's background band, where the service runs, a job that gets
    no processor at all would seem not to wait. But a thread that is ready at two looks and had no turn in between was
    ready all along: to stop being ready it would have had to run.
    """

    last: ProcessUse | None = None
    at: float = 0.0
    ahead: float = 0.0
    """What was counted here and the system hasn't told yet."""

    def look(self, use: ProcessUse, now: float) -> float | None:
        """Seconds since its start; None while the system doesn't say."""
        last, passed = self.last, max(0.0, now - self.at)
        self.last, self.at = use, now
        if use.waited is None:
            return None
        if last is not None and last.waited is not None:
            told = max(0.0, use.waited - last.waited)
            if use.ready and last.ready and use.turns == last.turns:
                self.ahead += max(0.0, passed - max(0.0, use.ran - last.ran) - told)
            else:
                self.ahead = max(0.0, self.ahead - told)
        return use.waited + self.ahead


@dataclass(slots=True)
class Waiting:
    """How long a run waited for a processor, counted from look to look and never more than the time that passed.

    Several threads or processes that wait at once add up to more than that.
    """

    at: float
    """When, on the monotonic clock, the last look was."""
    total: float = 0.0
    """What the last look said, since the process started."""
    counted: float = 0.0
    open: float = 0.0
    """How much of the time before the last look isn't counted: a stretch that began there is told later."""

    def look(self, total: float | None, now: float) -> None:
        """Count what came since the last look; what isn't known counts nothing."""
        passed, self.at = max(0.0, now - self.at), now
        if total is not None:
            more = min(max(0.0, total - self.total), passed + self.open)
            self.counted, self.total, self.open = self.counted + more, total, max(0.0, passed - more)

    @property
    def seconds(self) -> float:
        """How much longer the run may take for it."""
        return min(self.counted, WAIT_MAX)


def process_use(pid: int) -> ProcessUse | None:
    """What the system says about `pid`; None if it is gone or not ours, or this system has another way to say it."""
    use: ProcessUse | None = None
    with contextlib.suppress(OSError, ValueError, IndexError, AttributeError):
        if sys.platform == "darwin":
            use = _mac_use(pid)
        elif sys.platform == "linux":
            use = _linux_use(_PROC / str(pid))
    return use


def _mac_use(pid: int) -> ProcessUse | None:
    ask, threads, second = _mac_library()
    said = ask(pid)
    if said is None:
        return None
    ran = (said[_USER] + said[_SYSTEM]) * second
    waited = said[_RUNNABLE] * second - ran  # ready to run counts the running too
    ready, turns = threads(pid)
    return ProcessUse(memory=said[_FOOTPRINT], waited=max(0.0, waited), ran=ran, ready=ready, turns=turns)


_mac: "list[tuple[Callable[[int], list[int] | None], Callable[[int], tuple[bool, int]], float]]" = []


def _mac_library() -> "tuple[Callable[[int], list[int] | None], Callable[[int], tuple[bool, int]], float]":
    """`proc_pid_rusage`; whether a thread is ready and how often they were switched; the seconds in a tick. Once."""
    if _mac:
        return _mac[0]
    import ctypes  # noqa: PLC0415 - a run that ends within a few seconds never asks

    library = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    query, info = library.proc_pid_rusage, library.proc_pidinfo
    info.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
    query.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    query.restype = ctypes.c_int
    base = (ctypes.c_uint32 * 2)()
    ctypes.CDLL("/usr/lib/libSystem.B.dylib").mach_timebase_info(ctypes.byref(base))

    def ask(pid: int) -> list[int] | None:
        said = (ctypes.c_uint64 * _WORDS)()
        return list(said) if query(pid, _USAGE_V4, ctypes.byref(said)) == 0 else None

    def threads(pid: int) -> tuple[bool, int]:
        said = (ctypes.c_int32 * _TASK_INTS)()
        size = ctypes.sizeof(said)
        whole = info(pid, _TASK_INFO, 0, ctypes.byref(said), size) == size
        return (said[_READY] > 0, said[_SWITCHES]) if whole else (False, 0)

    _mac.append((ask, threads, base[0] / base[1] / 1e9))
    return _mac[0]


def _linux_use(folder: Path) -> ProcessUse:
    memory = 0
    for line in (folder / "status").read_text(encoding="ascii", errors="replace").splitlines():
        if line.startswith(("VmRSS:", "VmSwap:")):  # a zombie has neither
            memory += int(line.split()[1]) * 1024
    waited: float | None = None
    ran, ready, turns = 0.0, False, 0
    for said in (folder / "task").glob("*/schedstat"):  # running, waiting (nanoseconds), number of turns
        with contextlib.suppress(OSError):  # a thread that ended meanwhile
            running, waiting, given = (int(number) for number in said.read_text(encoding="ascii").split()[:3])
            waited, ran, turns = (waited or 0.0) + waiting / 1e9, ran + running / 1e9, turns + given
            state = said.with_name("stat").read_text(encoding="ascii", errors="replace").rpartition(")")[2].split()[0]
            ready = ready or state == "R"
    return ProcessUse(memory=memory, waited=waited, ran=ran, ready=ready, turns=turns)
