"""Per-thread CPU clocks for the activity sampler (ADR 0184).

Linux reads per-thread CPU time by native thread id. On macOS psutil returns thread
indexes rather than thread ids, so the Mach kernel is asked through `ctypes`: `pthread_mach_thread_np` turns a thread
id into its Mach port (it checks the id against the live threads and answers 0 for one that is gone), and
`thread_info(THREAD_BASIC_INFO)` reads its user and system time. Where neither works, the estimated clock answers
nothing and the sampler scales its shares to the process's CPU time instead.
"""

import ctypes
import sys
import threading
import time
from typing import Protocol

from heinzel.spec._activity import Precision

__all__ = ["EstimatedClock", "LinuxClock", "MachClock", "ThreadClock", "thread_clock"]


class ThreadClock(Protocol):
    """A thread's CPU time in seconds, by the id `threading.get_ident` and `sys._current_frames` use."""

    precision: Precision

    def cpu(self, ident: int) -> float | None:
        """The thread's user plus system time; None if the thread is gone or the clock can't tell."""
        ...


class EstimatedClock:
    """No per-thread clock: the sampler counts busy threads and scales them to the process's CPU time."""

    precision: Precision = "estimated"

    def cpu(self, ident: int) -> float | None:
        """Nothing to tell."""
        del ident
        return None


class LinuxClock:
    """Read the kernel clock by numeric tid. A pthread handle can expire even after a liveness check."""

    precision: Precision = "exact"

    def cpu(self, ident: int) -> float | None:
        """One reading outside a sampling pass."""
        return self.reader()(ident)

    def reader(self) -> "_LinuxReader":
        """Resolve Python ids once per sample, before collecting the frames to which CPU is charged."""
        return _LinuxReader()


class _LinuxReader:
    """Keep the original Thread objects for this pass. Unmanaged frames stay in native/unattributed."""

    def __init__(self) -> None:
        self.threads = {t.ident: t for t in threading.enumerate() if t.ident is not None}

    def __call__(self, ident: int) -> float | None:
        thread = self.threads.get(ident)
        if thread is None or thread.native_id is None or not thread.is_alive():
            return None
        # Linux make_thread_cpuclock(tid, CPUCLOCK_SCHED). An exited tid gives a failed
        # syscall rather than dereferencing a pointer to a freed pthread structure.
        clock_id = (~thread.native_id << 3) | _PER_THREAD | _SCHED
        try:
            seconds = time.clock_gettime(clock_id)
        except (AttributeError, OSError, OverflowError, ValueError):
            return None
        return seconds if thread.is_alive() else None


_PER_THREAD = 4
_SCHED = 2


class _TimeValue(ctypes.Structure):
    _fields_ = (("seconds", ctypes.c_int), ("microseconds", ctypes.c_int))


class _ThreadBasicInfo(ctypes.Structure):
    _fields_ = (
        ("user_time", _TimeValue),
        ("system_time", _TimeValue),
        ("cpu_usage", ctypes.c_int),
        ("policy", ctypes.c_int),
        ("run_state", ctypes.c_int),
        ("flags", ctypes.c_int),
        ("suspend_count", ctypes.c_int),
        ("sleep_time", ctypes.c_int),
    )


_THREAD_BASIC_INFO = 3
_BASIC_INFO_COUNT = ctypes.sizeof(_ThreadBasicInfo) // ctypes.sizeof(ctypes.c_uint)
_LIBSYSTEM = "/usr/lib/libSystem.B.dylib"


class MachClock:
    """The Mach kernel's `thread_basic_info` of a thread, found by its pthread id.

    Raises:
        OSError: If the system library or one of its two calls is missing.
    """

    precision: Precision = "exact"

    def __init__(self, library: str = _LIBSYSTEM) -> None:
        try:
            system = ctypes.CDLL(library)
            self._port = system.pthread_mach_thread_np
            self._info = system.thread_info
        except AttributeError as exc:
            raise OSError(str(exc)) from exc
        self._port.argtypes = (ctypes.c_void_p,)
        self._port.restype = ctypes.c_uint
        self._info.argtypes = (
            ctypes.c_uint,
            ctypes.c_int,
            ctypes.POINTER(_ThreadBasicInfo),
            ctypes.POINTER(ctypes.c_uint),
        )
        self._info.restype = ctypes.c_int

    def cpu(self, ident: int) -> float | None:
        """User plus system time of the thread `ident`, to the microsecond."""
        port = self._port(ident)
        if not port:
            return None
        info = _ThreadBasicInfo()
        count = ctypes.c_uint(_BASIC_INFO_COUNT)
        if self._info(port, _THREAD_BASIC_INFO, ctypes.byref(info), ctypes.byref(count)) != 0:
            return None
        user, system = info.user_time, info.system_time
        seconds: float = user.seconds + system.seconds + (user.microseconds + system.microseconds) / 1_000_000
        return seconds


def thread_clock(platform: str = sys.platform) -> ThreadClock:
    """The exact clock of this platform when it reads the calling thread, else the estimated one."""
    clock: ThreadClock
    try:
        clock = (
            MachClock() if platform == "darwin" else LinuxClock() if platform.startswith("linux") else EstimatedClock()
        )
    except OSError:
        return EstimatedClock()
    return clock if clock.cpu(threading.get_ident()) is not None else EstimatedClock()
