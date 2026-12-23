"""Whether a change can keep the copy of hz it goes back to (ADR 0116): on the same disk, and with room for it.

Asked before anything is copied. A copy that ran out of space left the disk full, half a copy on it, and the person
with a list of every file that didn't fit; an automatic update did the same again at its next try.
"""

import errno
import os
import re
import shutil
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path
from typing import NoReturn

from heinzel import HeinzelError

MEGABYTE = 1_000_000
_FULL = frozenset({errno.ENOSPC, errno.EDQUOT})
_ERRNO = re.compile(r"\[Errno (\d{1,3})\]")


class NoCopyError(HeinzelError):
    """There can't be a copy to go back to now; nothing was changed, and the words are for the person."""


class NoRoomError(NoCopyError):
    """The disk has too little space for the copy."""

    def __init__(self, needed: int, free: int | None = None) -> None:
        """Say in one sentence what is needed and what is free, in bytes; or that the disk ran full on the way."""
        need = f"{-(-needed // MEGABYTE)} MB"
        super().__init__(
            f"The disk ran full while hz was copied to have something to go back to, which takes {need}, so the half "
            "copy was deleted and nothing was changed."
            if free is None
            else f"The disk has too little space for the copy of hz that an update keeps to go back to: {need} are "
            f"needed and {free // MEGABYTE} MB are free, so nothing was changed."
        )


class OtherDiskError(NoCopyError):
    """The state folder is on another disk than hz, where putting a copy back is no rename."""

    def __init__(self) -> None:
        """Say why nothing was installed, and the two ways out."""
        super().__init__(
            "hz's state folder (HZ_STATE_DIR) is on another disk than hz, so an automatic update has no copy to go "
            "back to and nothing was changed: put the folder on the same disk, or update by hand with `hz system "
            "update`."
        )


def room_for(tool: Path, left_out: frozenset[str] = frozenset(), beside: int = 0) -> int:
    """The bytes a copy of the folder `tool` takes on its disk, if they are free there and `beside` as well.

    `left_out` names entries at its top that aren't copied.

    Raises:
        NoRoomError: If they aren't, with what is needed and what is free.
    """
    needed = beside + sum(_taken(entry) for path in tool.iterdir() if path.name not in left_out for entry in _all(path))
    free = shutil.disk_usage(tool).free
    if free < needed:
        raise NoRoomError(needed, free)
    return needed


def copy_failed(exc: OSError, needed: int) -> NoReturn:
    """Tell of a copy that failed and is deleted again in one sentence; `exc` can name every file of the tool.

    Raises:
        NoRoomError: If the disk ran full meanwhile.
        NoCopyError: If it was anything else.
    """
    first: object = exc.args[0][0][-1] if isinstance(exc, shutil.Error) and exc.args and exc.args[0] else exc
    found = _ERRNO.search(str(first))
    number = first.errno if isinstance(first, OSError) else int(found[1]) if found else None
    if number in _FULL:
        raise NoRoomError(needed) from None  # what is free by now, without the half copy, explains nothing
    why = type(exc).__name__ if number is None else os.strerror(number)
    msg = f"There is no copy of hz to go back to, because copying it failed ({why}); nothing was changed."
    raise NoCopyError(msg) from None


def _all(path: Path) -> Iterator[Path]:
    yield path
    if path.is_dir() and not path.is_symlink():
        yield from path.rglob("*")


def _taken(path: Path) -> int:
    with suppress(FileNotFoundError):  # compiled code comes and goes while other processes run
        info = path.lstat()
        return max(info.st_blocks * 512, info.st_size)
    return 0
