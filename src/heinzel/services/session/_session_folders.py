"""The folders of a session store as they stand on disk, and whether the index still speaks of them.

Everything is judged by what was opened, following no link, and never by a name: a name may be another folder a moment
later.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import errno
import os
import sqlite3
import stat
from collections.abc import Generator, Iterable
from typing import Final

from heinzel.services.session._session_io import ID, PRIVATE_DIR
from heinzel.services.session._spine_memory import Spine, Stamp

NOT_PRIVATE: Final = "Session directory is not private or not owned by you"


_FOLDER: Final = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def folder_names(root: int, session: str | None) -> list[str]:
    """The folders to look into: the one of `session` if there is one, or with None all of them in order.

    Raises:
        OSError: If the storage cannot be read.
    """
    if session is not None:
        try:
            os.close(os.open(session, _FOLDER, dir_fd=root))
        except PermissionError:
            return [session]  # it is there, and `open_spine` says what is wrong with it
        except OSError as problem:
            if problem.errno not in {errno.ENOENT, errno.ENOTDIR, errno.ELOOP}:
                raise
            return []  # nothing, a file, or a link
        return [session]
    with os.scandir(root) as entries:
        return sorted(each.name for each in entries if ID.fullmatch(each.name) and each.is_dir(follow_symlinks=False))


@contextlib.contextmanager
def open_spine(root: int, session: str) -> Generator[tuple[int, os.stat_result] | str | None]:
    """One session's open folder and the stat of its spine; else what is wrong with the folder, or None without a spine.

    Ownership and permissions are validated on the O_NOFOLLOW descriptor itself, without a separate pathname stat.

    Yields:
        The descriptor, closed when the context exits, with the stat; or the words; or None.

    Raises:
        PermissionError: If a private folder of this user cannot be read.
        OSError: If the storage cannot be read.
    """
    try:
        folder = os.open(session, _FOLDER, dir_fd=root)
    except PermissionError:
        # Unreadable unsafe directories used to be isolated before open. Keep the ordinary path stat-free;
        # only classify this failure by no-follow metadata, never conceal a private directory IO failure.
        info = os.stat(session, dir_fd=root, follow_symlinks=False)
        if not stat.S_ISDIR(info.st_mode) or (info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == PRIVATE_DIR):
            raise
        yield NOT_PRIVATE
        return
    try:
        info = os.fstat(folder)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != PRIVATE_DIR:
            yield NOT_PRIVATE
            return
        try:
            info = os.stat("session.jsonl", dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError:
            yield None
            return
        yield folder, info
    finally:
        os.close(folder)


def is_unchanged(row: sqlite3.Row, info: os.stat_result) -> bool:
    return not row["problem"] and (row["size"], row["mtime"], row["inode"]) == (
        info.st_size,
        info.st_mtime_ns,
        info.st_ino,
    )


type Rows = dict[str, sqlite3.Row]


def rows_of(index: sqlite3.Connection, session: str | None) -> Rows:
    if session is None:
        found = index.execute("SELECT * FROM sessions")
    else:
        found = index.execute("SELECT * FROM sessions WHERE session = ?", (session,))
    return {str(row["session"]): row for row in found}


def describes(root: int, rows: Rows, names: Iterable[str]) -> bool:
    """Whether the index's `rows` are what stands on disk under these `names`, neither more nor less."""
    left = dict(rows)
    for name in names:
        row = left.pop(name, None)
        with open_spine(root, name) as spine:
            if spine is None and row is None:
                continue
            if row is None or not isinstance(spine, tuple) or not is_unchanged(row, spine[1]):
                return False
    return not left


def is_of(row: sqlite3.Row | None, spine: Spine | None) -> bool:
    """Whether the index speaks of the very file that was read, up to its last line."""
    if row is None or row["problem"] or spine is None or spine.stamp is None or spine.read.problem:
        return False
    last = spine.read.hashes[-1] if spine.read.hashes else None
    return is_at(row, spine.stamp, (len(spine.read.events), last))


def is_at(row: sqlite3.Row | None, stamp: Stamp, last: tuple[int, str | None]) -> bool:
    """Whether the index knows this very file up to its `last` line, by its number and hash, and finds it good."""
    if row is None or row["problem"]:
        return False
    _device, inode, size, mtime, _changed = stamp
    return (row["inode"], row["size"], row["mtime"], row["seq"], row["hash"]) == (inode, size, mtime, *last)
