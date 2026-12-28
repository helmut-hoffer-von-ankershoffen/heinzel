"""The continuity record and pending marker of an owned uv tool, kept across an install that recreates it (ADR 0108)."""

import errno
import os
import re
import stat
from pathlib import Path

from heinzel.spec._errors import HeinzelError

RECORD = ".heinzel-startup-state"
PENDING = ".heinzel-startup-pending"
FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
DIRECTORY = FLAGS | os.O_DIRECTORY
LEFT_RECORD = re.compile(r"\.heinzel-continuity-[0-9a-f]{32}")
RECORD_BYTES = 65
"""A fingerprint in hex and its newline."""


class RecordUnreadableError(HeinzelError):
    """The continuity record or its folder can't be read now: the install is not started."""

    def __init__(self, path: Path, error: OSError) -> None:
        """Say which path and why."""
        super().__init__(
            f"{path} can't be read now ({error.strerror or type(error).__name__}); the update was not started."
        )


def private_record(directory: int) -> tuple[str, os.stat_result] | None:
    """The record in the open tool folder `directory`, with what it is; None when hz does not trust it.

    Only a regular file of this user that nobody else can read or write and that has no second name speaks for a tool.

    Raises:
        OSError: If there is none, or it can't be read now.
    """
    fd = os.open(RECORD, FLAGS, dir_fd=directory)
    try:
        info = os.fstat(fd)
        private = info.st_uid == os.getuid() and not info.st_mode & 0o077 and info.st_nlink == 1
        if not stat.S_ISREG(info.st_mode) or not private:
            return None
        stored, after = os.read(fd, 128), os.fstat(fd)
        steady = (info.st_size, info.st_mtime_ns, info.st_ctime_ns) == (
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
        )
        return (stored.decode("ascii", "replace"), info) if steady else None
    finally:
        os.close(fd)


def kept_records(prefix: Path) -> dict[str, bytes]:
    """The continuity record and pending marker as they are, so an install that recreates the tool keeps them.

    uv recreates the tool folder when the interpreter changes, which deletes both. Only private regular files of this
    user are read; anything else is left out, so it is never written back. Only a missing file is left out for being
    missing: any other failed open or read stops before uv starts, as the record would be gone for good.

    Raises:
        RecordUnreadableError: If the folder or a record can't be read now.
    """
    kept: dict[str, bytes] = {}
    try:
        directory = os.open(prefix, DIRECTORY)
    except FileNotFoundError:
        return kept
    except OSError as error:
        raise RecordUnreadableError(prefix, error) from error
    try:
        for name in (RECORD, PENDING):
            try:
                fd = os.open(name, FLAGS, dir_fd=directory)
            except FileNotFoundError:
                continue
            except OSError as error:
                if error.errno in {errno.ELOOP, errno.ENXIO}:
                    continue  # a link or a pipe is no record: left out, never written back
                raise RecordUnreadableError(prefix / name, error) from error
            try:
                info = os.fstat(fd)
                if stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077:
                    kept[name] = os.read(fd, 4096)
            except OSError as error:
                raise RecordUnreadableError(prefix / name, error) from error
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


def remove_left_records(directory: int) -> None:
    """Remove records a killed writer had not put in place; the caller holds the writer lock.

    Only `record`'s own names, and only private regular files of this user with no more than a record's bytes.

    Raises:
        OSError: If the folder can't be read or one can't be removed.
    """
    with os.scandir(directory) as scan:
        names = [entry.name for entry in scan if LEFT_RECORD.fullmatch(entry.name)]
    for name in names:
        info = os.stat(name, dir_fd=directory, follow_symlinks=False)
        private = info.st_uid == os.getuid() and not info.st_mode & 0o077 and info.st_nlink == 1
        if stat.S_ISREG(info.st_mode) and private and info.st_size <= RECORD_BYTES:
            os.unlink(name, dir_fd=directory)
