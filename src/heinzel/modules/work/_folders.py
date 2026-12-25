"""Folders compared by what they are, not by how they are written (ADR 0192, 4).

A Mac's disk takes `.SSH` and `.ssh` for one name, and `.config` even when its `fi` is one letter; and it shows the
person's folders a second time below `/System/Volumes/Data`. So no comparison here trusts a spelling.
"""

import ctypes
import fcntl
import os
import sys
import unicodedata
from pathlib import Path

DATA_VOLUME = Path("/System/Volumes/Data")
LONGEST = 1024
"""The size macOS wants for a path it writes (`MAXPATHLEN`)."""
STATFS_SIZE, KIND_AT = 4096, 72
"""More than macOS writes about a file system (`struct statfs`), and where the name of its kind begins."""


def within(inner: Path, outer: Path) -> bool:
    """Whether `inner` is `outer` or lies in it, for two absolute paths without links in them.

    A folder is known by its device and number. One that doesn't exist yet is known by the last folder above it that
    does, and by the names below that one, as a disk would compare them.
    """
    absent: tuple[str, ...] = ()
    while not (known := _number(outer)):
        absent, outer = (_folded(outer.name), *absent), outer.parent
    below: tuple[str, ...] = ()
    for folder in (inner, *inner.parents):
        if _number(folder) == known and below[: len(absent)] == absent:
            return True
        below = (_folded(folder.name), *below)
    # The folder that shows everything a second time is above no path as people write it.
    return not absent and known in {_number(folder) for folder in (DATA_VOLUME, *DATA_VOLUME.parents)}


def disk_path(path: Path) -> Path:
    """The path without links and as the disk itself writes it.

    The sandbox needs it like this: a rule for a folder below `/System/Volumes/Data` fits no file.

    Raises:
        OSError: If there is nothing, or it can't be opened.
    """
    real = path.resolve(strict=True)
    ask: int | None = getattr(fcntl, "F_GETPATH", None)
    if ask is None:  # not macOS: there the names are the disk's own
        return real
    opened = os.open(real, os.O_RDONLY)
    try:
        return Path(os.fsdecode(fcntl.fcntl(opened, ask, bytes(LONGEST)).partition(b"\0")[0]))
    finally:
        os.close(opened)


def disk_kind(path: Path) -> str:
    """The kind of file system a folder is on, as macOS calls it, such as `apfs`; empty on another system.

    Raises:
        OSError: If macOS doesn't say.
    """
    if str(sys.platform) != "darwin":  # `str` hides from a type checker that this is never so on its own system
        return ""
    system, told = ctypes.CDLL(None, use_errno=True), ctypes.create_string_buffer(STATFS_SIZE)
    # An Intel Mac has an older function under the plain name; the one that is meant is the only one of Apple silicon.
    ask = getattr(system, "statfs$INODE64", system.statfs)
    if ask(os.fsencode(path), told):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(path))
    return told.raw[KIND_AT : KIND_AT + 16].partition(b"\0")[0].decode("ascii", "replace")


def _number(path: Path) -> tuple[int, int] | None:
    try:
        found = path.stat()
    except OSError:
        return None
    return found.st_dev, found.st_ino


def _folded(name: str) -> str:
    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", name).casefold())
