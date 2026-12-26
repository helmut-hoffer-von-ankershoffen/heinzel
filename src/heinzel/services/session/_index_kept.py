"""The writers' connections to the session indexes, kept open from one short transaction to the next.

A turn commits to its index some 20 times, and opening it, with its schema, took a third of each. A connection is only
used by whoever holds the index's lock for writing, one at a time; between two uses it holds no lock and no open
transaction. It is used again only by the process that opened it, and only while its file is the one that still stands
under its name.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import atexit
import contextlib
import os
import sqlite3
import stat
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Final, NamedTuple

from heinzel.services.session._session_io import PRIVATE_FILE

MOST: Final = 4
"""Indexes at once: hz's own process has one or two."""


class _Kept(NamedTuple):
    process: int
    file: tuple[int, int]
    connection: sqlite3.Connection


_kept: OrderedDict[str, _Kept] = OrderedDict()
_lock = threading.Lock()


def _file(root: int) -> tuple[int, int] | None:
    """The private index that stands in the open folder `root`; None for anything else."""
    try:
        info = os.stat("index.sqlite", dir_fd=root, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if (info.st_uid, info.st_mode, info.st_nlink) != (os.getuid(), stat.S_IFREG | PRIVATE_FILE, 1):
        return None
    return info.st_dev, info.st_ino


def take(store: Path, root: int) -> sqlite3.Connection | None:
    """The connection kept for `store`, now the caller's alone; None if there is none, or its file is another now."""
    with _lock:
        kept = _kept.pop(str(store), None)
    if kept is None:
        return None
    if kept.process != os.getpid():
        # SQLite forbids to use a connection in a child process, and to close it there too: it stays as it is.
        _of_the_parent.append(kept.connection)
        return None
    if kept.file != _file(root):
        kept.connection.close()
        return None
    return kept.connection


_of_the_parent: list[sqlite3.Connection] = []


def put(store: Path, root: int, index: sqlite3.Connection) -> None:
    """Keep `index`, which has just committed, for the next writer; the one unused for longest is closed for it."""
    file = _file(root)
    left: list[_Kept] = []
    with _lock:
        if file is None or str(store) in _kept:
            left.append(_Kept(os.getpid(), (0, 0), index))
        else:
            _kept[str(store)] = _Kept(os.getpid(), file, index)
            if len(_kept) > MOST:
                left.append(_kept.popitem(last=False)[1])
    for one in left:
        _close(one)


def _close(kept: _Kept) -> None:
    if kept.process == os.getpid():
        with contextlib.suppress(sqlite3.Error):
            kept.connection.close()


@atexit.register
def close_all() -> None:
    """Close what is kept, as the process ends."""
    with _lock:
        left = list(_kept.values())
        _kept.clear()
    for one in left:
        _close(one)
