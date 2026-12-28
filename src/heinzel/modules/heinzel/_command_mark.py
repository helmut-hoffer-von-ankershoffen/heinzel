"""Finds every program a command started, wherever it went, and ends it (ADR 0224).

A program can leave the group and the session of the command that started it, clear its environment and close all its
files. It can't leave the fence. So the fence opens one name nobody else has, a service that does not exist, and macOS
says of each process whether that name is open to it. A name beside it is closed to them, and open to every program
that is in no sandbox at all.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import os
import signal
import sys
import time
from collections.abc import Iterator
from typing import Final

WITHIN: Final = 5.0
"""Seconds in which everything must have ended."""
QUIET: Final = 0.3
"""Seconds in which nothing must be found before nothing is left."""
_PAUSE: Final = 0.004
_BY_NAME: Final = 2
"""`SANDBOX_FILTER_GLOBAL_NAME`: the question names a service."""
_OF_A_USER: Final = 5
"""`PROC_RUID_ONLY`: only the processes a user started."""
_MOST: Final = 100_000
"""macOS has no higher number for a process than 99,999."""
_USAGE: Final = 2
"""`RUSAGE_INFO_V2`: what macOS tells of a process."""
_FOOTPRINT: Final = 9
"""Where in it `ri_phys_footprint` stands, in steps of eight bytes: what the Activity Monitor shows as memory."""
_QUIETLY: Final = 0x40000000
"""`SANDBOX_CHECK_NO_REPORT`: macOS writes no line about each question into its log."""


def mark(run_id: str) -> str:
    """The name only the fence of this command opens."""
    return f"dev.heinzel.command.{run_id}"


def running() -> int:
    """How many programs this person runs now."""
    return sum(1 for _ in _own()) if sys.platform == "darwin" else 0


def _own() -> Iterator[int]:
    """A sandbox starts no program with another user's rights: what a command started is among the person's own.

    Yields:
        The number of each program they run.
    """
    import ctypes  # noqa: PLC0415 - only where there is a fence

    own = (ctypes.c_int * _MOST)()
    size = ctypes.CDLL(None).proc_listpids(_OF_A_USER, os.getuid(), own, ctypes.sizeof(own))
    yield from (own[number] for number in range(max(0, size) // ctypes.sizeof(ctypes.c_int)) if own[number] > 1)


def _found(run_id: str) -> Iterator[int]:
    """Look for the processes inside the fence of this command.

    Yields:
        Each one the moment it is found; none where there is no fence.
    """
    if str(sys.platform) != "darwin":
        return
    import ctypes  # noqa: PLC0415 - only where there is a fence

    check = ctypes.CDLL(None).sandbox_check
    check.argtypes, check.restype = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int], ctypes.c_int
    asks, how = b"mach-lookup", _BY_NAME | _QUIETLY
    name, beside = (ctypes.c_char_p(each.encode()) for each in (mark(run_id), f"{mark(run_id)}.closed"))
    for pid in _own():
        if check(pid, asks, how, beside) == 1 and check(pid, asks, how, name) == 0:
            yield pid


def inside(run_id: str) -> list[int]:
    """Every process inside the fence of this command now."""
    return list(_found(run_id))


def memory(run_id: str) -> int:
    """The bytes of memory everything inside the fence of this command holds now, as macOS counts them."""
    if str(sys.platform) != "darwin":
        return 0
    import ctypes  # noqa: PLC0415 - only where there is a fence

    ask, said, held = ctypes.CDLL(None).proc_pid_rusage, (ctypes.c_uint64 * 64)(), 0
    for pid in _found(run_id):
        if ask(pid, _USAGE, said) == 0:
            held += said[_FOOTPRINT]
    return held


def end_inside(run_id: str, within: float = WITHIN) -> bool:
    """End for good whatever this command started and still runs; whether nothing is left.

    A program that starts itself anew and ends, over and over, has another number at each look. So each is ended the
    moment it is found, there is no pause after a look that found one, and only many empty ones in a row count.
    """
    began = quiet = time.monotonic()
    while True:
        found = False
        for pid in _found(run_id):
            found = True
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGKILL)
        now = time.monotonic()
        if found:
            quiet = now
        elif now - quiet >= QUIET:
            return True
        if now - began > within:
            return False
        if not found:
            time.sleep(_PAUSE)


__all__ = ["end_inside", "inside", "mark", "memory", "running"]
