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
_PROC = Path("/proc")


@dataclass(frozen=True, slots=True)
class ProcessUse:
    """One process, without its descendants."""

    memory: int
    """Bytes it holds, in RAM, compressed or on disk."""
    waited: float | None
    """Seconds since its start in which its threads were ready to run and no processor was free, added up; None if the
    system doesn't say."""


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

    def look(self, total: float | None, now: float) -> None:
        """Count what came since the last look; what isn't known counts nothing."""
        passed, self.at = max(0.0, now - self.at), now
        if total is not None:
            self.counted += min(max(0.0, total - self.total), passed)
            self.total = total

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
    ask, second = _mac_library()
    said = ask(pid)
    if said is None:
        return None
    waited = (said[_RUNNABLE] - said[_USER] - said[_SYSTEM]) * second  # ready to run counts the running too
    return ProcessUse(memory=said[_FOOTPRINT], waited=max(0.0, waited))


_mac: "list[tuple[Callable[[int], list[int] | None], float]]" = []


def _mac_library() -> "tuple[Callable[[int], list[int] | None], float]":
    """`proc_pid_rusage`, and the seconds in one tick of its times; loaded once."""
    if _mac:
        return _mac[0]
    import ctypes  # noqa: PLC0415 - a run that ends within a few seconds never asks

    query = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True).proc_pid_rusage
    query.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    query.restype = ctypes.c_int
    base = (ctypes.c_uint32 * 2)()
    ctypes.CDLL("/usr/lib/libSystem.B.dylib").mach_timebase_info(ctypes.byref(base))

    def ask(pid: int) -> list[int] | None:
        said = (ctypes.c_uint64 * _WORDS)()
        return list(said) if query(pid, _USAGE_V4, ctypes.byref(said)) == 0 else None

    _mac.append((ask, base[0] / base[1] / 1e9))
    return _mac[0]


def _linux_use(folder: Path) -> ProcessUse:
    memory = 0
    for line in (folder / "status").read_text(encoding="ascii", errors="replace").splitlines():
        if line.startswith(("VmRSS:", "VmSwap:")):  # a zombie has neither
            memory += int(line.split()[1]) * 1024
    waited: float | None = None
    for said in (folder / "task").glob("*/schedstat"):  # running, waiting (nanoseconds), number of turns
        with contextlib.suppress(OSError):  # a thread that ended meanwhile
            waited = (waited or 0.0) + int(said.read_text(encoding="ascii").split()[1]) / 1e9
    return ProcessUse(memory=memory, waited=waited)
