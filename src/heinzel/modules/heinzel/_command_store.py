"""The small files hz keeps of each command: what it is, what was closed to it, what it changed (ADR 0224).

A command may be 20,000 characters long, and hundreds of notes may be closed to it, so these files get larger than
hz's other private files may be (`private_read`). One that could be written and not read back would hide a command that
runs, and all that keeps it apart from others.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import os
import secrets
import stat
from pathlib import Path
from typing import Final

from heinzel import HeinzelError
from heinzel.services.core._private_control import private_directory

MOST: Final = 16 * 1024 * 1024
"""Bytes of one file; no command comes near it."""


def put(path: Path, text: str) -> None:
    """Write the file whole or not at all, for its owner alone.

    Raises:
        HeinzelError: If its folder is not private, or it is larger than can be read back.
        OSError: If it can't be written.
    """
    raw = text.encode()
    if len(raw) > MOST:
        msg = "What hz has to keep of this command is too much"
        raise HeinzelError(msg)
    private_directory(path.parent, create=False)  # never one anew: its chat may have been deleted meanwhile
    new = path.with_name(f".{path.name}.{secrets.token_hex(8)}")
    try:
        with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as file:
            file.write(raw)
            file.flush()
            os.fsync(file.fileno())
        new.replace(path)
    finally:
        new.unlink(missing_ok=True)


def get(path: Path) -> str:
    """What stands in such a file.

    Raises:
        HeinzelError: If it is no private file of this person, or too large.
        OSError: If it can't be read.
        UnicodeDecodeError: If it holds no text (a `ValueError`).
    """
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC), "rb") as file:
        info = os.fstat(file.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
            or info.st_nlink != 1
            or info.st_size > MOST
        ):
            msg = "What hz keeps of this command is no private file of yours"
            raise HeinzelError(msg)
        return file.read(MOST).decode()


__all__ = ["MOST", "get", "put"]
