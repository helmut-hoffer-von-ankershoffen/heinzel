"""The continuity record and pending marker of an owned uv tool, kept across an install that recreates it (ADR 0108)."""

import os
import stat
from pathlib import Path

RECORD = ".heinzel-startup-state"
PENDING = ".heinzel-startup-pending"
FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
DIRECTORY = FLAGS | os.O_DIRECTORY


def kept_records(prefix: Path) -> dict[str, bytes]:
    """The continuity record and pending marker as they are, so an install that recreates the tool keeps them.

    uv recreates the tool folder when the interpreter changes, which deletes both. Only private regular files of this
    user are read; anything else is left out, so it is never written back.
    """
    kept: dict[str, bytes] = {}
    try:
        directory = os.open(prefix, DIRECTORY)
    except OSError:
        return kept
    try:
        for name in (RECORD, PENDING):
            try:
                fd = os.open(name, FLAGS, dir_fd=directory)
            except OSError:
                continue
            try:
                info = os.fstat(fd)
                if stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077:
                    kept[name] = os.read(fd, 4096)
            finally:
                os.close(fd)
    finally:
        os.close(directory)
    return kept


def drop_pending(prefix: Path) -> None:
    """Remove the marker of an unfinished record; what is recorded stays, and vouches for the tool only if it matches.

    For a change that is over although its record could not be renewed: the marker would hold every service.

    Raises:
        OSError: If it can't be removed durably.
    """
    directory = os.open(prefix, DIRECTORY)
    try:
        try:
            os.unlink(PENDING, dir_fd=directory)
        except FileNotFoundError:
            return
        os.fsync(directory)
    finally:
        os.close(directory)


def put_back_records(prefix: Path, kept: dict[str, bytes]) -> None:
    """Write back each kept record the install deleted, exactly as it was; an existing one is never replaced.

    The bytes still name the generation recorded before the install, so they match only once that generation is
    back (a restore), exactly as when the folder had been updated in place.

    Raises:
        OSError: If a record can't be written back.
    """
    if not kept:
        return
    directory = os.open(prefix, DIRECTORY)
    try:
        for name in (PENDING, RECORD):  # the marker first: a record never stands alone without its marker
            if name not in kept:
                continue
            try:
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
            except FileExistsError:
                continue
            try:
                os.write(fd, kept[name])
                os.fsync(fd)
            finally:
                os.close(fd)
        os.fsync(directory)
    finally:
        os.close(directory)
