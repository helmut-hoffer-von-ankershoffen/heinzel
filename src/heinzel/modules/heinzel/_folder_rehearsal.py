"""What a run in a folder leaves on this Mac beside the folder: the copy of a rehearsal, and what tools put aside.

A rehearsal works in a copy that hz makes before it begins. The disk shares the blocks of both, so a large folder is
copied in a moment and takes no room until something is different (`clonefile`). hz copies files and runs nothing: no
git and no hook. The copy of the newest rehearsal stays, so that its person can look at it; the next run takes it away.
What tools put aside, such as downloads, goes with the run (ADR 0224).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._command_keeper",
    "heinzel.modules.heinzel._space_record",
]

import ctypes
import hashlib
import os
import shutil
import stat
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._command_keeper import again
from heinzel.modules.heinzel._space_record import RECORDS

FOLDER: Final = "heinzel-folder-runs"
"""In hz's state folder: one folder for each Heinzel that works in one."""
_CACHE: Final = "cache"
_COPY: Final = "rehearsal"
_NO_LINK: Final = 1
"""CLONE_NOFOLLOW of clonefile(2)."""


def _of(state: Path, session: str) -> Path:
    return state.resolve() / FOLDER / session


def make_room(state: Path, session: str) -> Path:
    """Take away what the run before left, and make the place for what tools put aside.

    Raises:
        HeinzelError: If the copy of the rehearsal before can't be taken away.
    """
    forget(state, session)
    cache = _of(state, session) / _CACHE
    cache.mkdir(mode=0o700, parents=True)
    return cache


def tidy(state: Path, session: str) -> None:
    """Take away what tools put aside; the copy of a rehearsal stays."""
    shutil.rmtree(_of(state, session) / _CACHE, onexc=again)


def forget(state: Path, session: str) -> None:
    """Take away all that is left of the runs of this Heinzel, with the list of what changed in the copy.

    Raises:
        HeinzelError: If something stays.
    """
    mine = _of(state, session)
    for copy in mine.glob(f"{_COPY}/*/*"):
        name = hashlib.sha256(os.fsencode(copy)).hexdigest()[:24]  # as `Commands.record` calls it
        shutil.rmtree(state.resolve() / RECORDS / name, ignore_errors=True)
    if mine.exists():
        shutil.rmtree(mine, onexc=again)
    if mine.exists():
        msg = f"What the last run in a folder left can't be taken away; remove {mine} yourself"
        raise HeinzelError(msg)


def copied(state: Path, session: str, run: str, folder: Path, ends: Callable[[], bool]) -> Path:
    """The copy of `folder` in which this run rehearses.

    Raises:
        HeinzelError: If it can't be made, or `ends` said so meanwhile.
    """
    place = _of(state, session) / _COPY / run
    place.mkdir(mode=0o700, parents=True)

    def copy(source: str, target: str) -> str:
        if ends():
            msg = "The run was stopped while hz copied the folder for its rehearsal"
            raise HeinzelError(msg)
        return _clone(source, target)

    try:
        shutil.copytree(folder, place / folder.name, symlinks=True, ignore=_no_files, copy_function=copy)
    except (OSError, shutil.Error) as exc:
        shutil.rmtree(place, onexc=again)
        msg = "hz could not copy the folder for a rehearsal; it may hold a file you can't read, or the disk is full"
        raise HeinzelError(msg) from exc
    return place / folder.name


def _no_files(folder: str, names: Iterable[str]) -> set[str]:
    """What can't be copied and holds nothing: sockets, pipes and devices, as git's watcher leaves one."""
    kinds = (stat.S_ISREG, stat.S_ISDIR, stat.S_ISLNK)
    return {name for name in names if not any(kind(os.lstat(f"{folder}/{name}").st_mode) for kind in kinds)}


def _clone(source: str, target: str) -> str:
    """Copy one file so that both share their blocks; on another disk, or another system, the usual way."""
    if sys.platform == "darwin":
        system = ctypes.CDLL(None, use_errno=True)
        if system.clonefile(os.fsencode(source), os.fsencode(target), _NO_LINK) == 0:
            return target
    return str(shutil.copy2(source, target, follow_symlinks=False))


__all__ = ["FOLDER", "copied", "forget", "make_room", "tidy"]
