"""Programs hz started in a group of their own and could not end, because hz itself was ended for good (ADR 0194, 0197).

Whoever starts one notes the number of its group and the moment its leader was born. The number is given away again once
the group is empty, so only both together prove that a group is the one hz started. A leader can end before the programs
it started; then one of those that was noted, too, and still runs in the group proves it, for the group was never empty.
Without such a proof it is left alone.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import os
import platform
import signal
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Final, Literal

GRACE: Final = 2.0
"""Seconds between asking a left program to end and ending it for good."""
_ENDED: Final = 5
"""The state of a process that has ended and waits for its parent (SZOMB)."""
Left = Literal["gone", "not proven", "ended", "still runs"]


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


def programs_in(group: int) -> dict[int, str]:
    """Every running program of the group with the moment it was born; one that has ended is none."""
    import psutil  # noqa: PLC0415 - only when hz was cut off

    found: dict[int, str] = {}
    for pid in psutil.pids():
        try:
            if os.getpgid(pid) == group and (moment := born(pid)):
                found[pid] = moment
        except OSError:
            continue
    return found


def end_group(group: int, group_born: str, known: Mapping[int, str] | None = None) -> Left:
    """End the programs of `group`, if there is proof that it is the one whose leader was born at `group_born`.

    The proof is its leader: the same number, born at the same moment, still at the head of its own group. Or it is one
    of the `known` programs, noted with their births while hz still ran, that is in the group to this moment. While
    that holds, every program of the group is noted with its own birth, and each of them is ended for good by that.
    """
    left = programs_in(group) if group > 0 else {}
    if not left:
        return "gone"
    noted = {**(known or {}), group: group_born}
    if not any(moment and left.get(pid) == moment for pid, moment in noted.items()):
        return "not proven"
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(group, signal.SIGTERM)
    if _wait_for_the_end(group, left):
        for pid, moment in programs_in(group).items():
            if left.get(pid) == moment:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.kill(pid, signal.SIGKILL)
        if _wait_for_the_end(group, {}):
            return "still runs"
    return "ended"


def _wait_for_the_end(group: int, noted: dict[int, str]) -> bool:
    """Whether anything of the group still runs after the time it gets; `noted` gains what it starts meanwhile."""
    until = time.monotonic() + GRACE
    while found := programs_in(group):
        if any(noted.get(pid) == moment for pid, moment in found.items()):
            noted |= found  # started while one that is known to be of the group still ran
        if time.monotonic() > until:
            return True
        time.sleep(0.05)
    return False


__all__ = ["GRACE", "born", "end_group", "programs_in"]
