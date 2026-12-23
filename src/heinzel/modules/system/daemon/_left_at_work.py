"""Whether something that an ended change had started is still at work (ADR 0108).

uv lives on when only hz is killed, and goes on replacing files. The change's marker names hz's process group, as the
standard installer's does. But a group is more than what hz started: whoever called hz may be in it, and goes on. And
its number is given away again once it is empty. So every process is known by when it was born, as the system counts
it and no clock, and on macOS by who started it, which it keeps when that one ends.
"""

import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

_START_FIELD = 19
"""Of `/proc/PID/stat`, counted after the name in brackets: the start in clock ticks since the boot."""


class Process(NamedTuple):
    """One process of a group."""

    pid: int
    parent: int
    born: int
    """Higher for every later process of this boot."""
    origin: int | None = None
    """When the process that started it was born; None where the system doesn't keep that."""
    since: float = 0.0
    """When it began by the clock, in seconds since 1970: how long it works, not which one it is."""


def birth(pid: int, platform: str = sys.platform) -> tuple[int, int | None] | None:
    """When the process `pid` was born, and the one that started it; None when there is none or nobody says."""
    if platform == "darwin":
        from heinzel.modules.system.daemon._mac_birth import mac_unique  # noqa: PLC0415 - loads a system library

        return mac_unique(pid)
    try:
        fields = Path(f"/proc/{pid}/stat").read_bytes().rpartition(b") ")[2].split()
        return int(fields[_START_FIELD]), None
    except (OSError, ValueError, IndexError):
        return None


def born(pid: int) -> int | None:
    """When the process `pid` was born, as a number that no other process of this boot shares on macOS."""
    found = birth(pid)
    return None if found is None else found[0]


def members(group: int) -> list[Process] | None:
    """The processes in the group `group` that aren't over; None when nobody can say."""
    import psutil  # noqa: PLC0415 - only for a marker whose owner is gone

    try:
        found = [_process(pid) for pid in psutil.pids() if pid and _group(pid) == group]
    except (psutil.Error, OSError, ValueError):
        return None
    return [process for process in found if process is not None]


def _group(pid: int) -> int | None:
    try:
        return os.getpgid(pid)
    except ProcessLookupError:
        return None


def _process(pid: int) -> Process | None:
    """The process `pid`; None when it is over.

    Raises:
        ValueError: If it is there and can't be read.
    """
    import psutil  # noqa: PLC0415 - as above

    try:
        process = psutil.Process(pid)
        over, parent, times = process.status() == psutil.STATUS_ZOMBIE, process.ppid(), birth(pid)
        since = process.create_time()
        over = over or not process.is_running()
    except psutil.NoSuchProcess:
        return None
    if over:
        return None
    if times is None:
        raise ValueError(pid)
    return Process(pid, parent, *times, since)


def left_by(owner: int, group: int, look: Callable[[int], list[Process] | None] = members) -> list[Process] | None:
    """What the process born at `owner` started in `group` and is still there; None when nobody can say."""
    found = look(group)
    if found is None:
        return None
    if any(process.pid == group and process.born > owner for process in found):
        return []  # a later process leads it: the group had ended, and its number was given away again
    ours, others, left = {owner}, set[int](), list[Process]()
    for process in sorted(found, key=lambda process: process.born):  # whoever starts one was born before it
        if process.origin is not None:
            mine = process.origin in ours
        else:  # not what called hz, such as a script, nor that one's next commands
            mine = process.born > owner and (process.parent == 1 or process.parent not in others)
        if mine:
            ours.add(process.born)
            left.append(process)
        else:
            others.add(process.pid)
    return left
