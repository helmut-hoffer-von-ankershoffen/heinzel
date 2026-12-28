"""Puts a file from the web into the shared folder `Files`: never over another one, and never to be started (ADR 0241).

It carries the same sign a browser leaves on what it saved. By that macOS asks before anything in it starts, and hz
knows it as a stranger's (`_space_record`), so no command reads it by chance.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._space_record",
]

import contextlib
import os
import re
import secrets
import sys
from pathlib import Path
from typing import Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._space_record import from_the_web

LONGEST: Final = 120
_TRIES: Final = 200
_NO_LINKS: Final = os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_CLOEXEC | os.O_NOFOLLOW


def file_name(wanted: str) -> str:
    """`wanted`, if it is a plain name for a file.

    Raises:
        HeinzelError: If it is none; the text is for the model.
    """
    name = wanted.strip().removeprefix("Files/")
    if not name or len(os.fsencode(name)) > LONGEST or name.startswith(".") or re.search(r"[/\\:]", name):
        msg = f"save_as is the name of one file, like report.pdf: no folder, no dot in front, {LONGEST} letters at most"
        raise HeinzelError(msg)
    if not name.isprintable():
        msg = "save_as has a sign in it that nobody can see"
        raise HeinzelError(msg)
    return name


def save(folder: Path, wanted: str, body: bytes) -> str:
    """Write `body` into `folder`; the name it has there: another one where `wanted` is taken.

    Raises:
        HeinzelError: If it can't be written there, or can't be marked as from the web.
    """
    name = file_name(wanted)
    half = folder / f".{secrets.token_hex(8)}.part"
    try:
        file = os.open(half, _NO_LINKS, 0o600)
        try:
            with os.fdopen(file, "wb", closefd=False) as out:
                out.write(body)
            if not from_the_web(file) and sys.platform == "darwin":
                msg = "it can't be marked as a file from the web there, so it was not kept"
                raise HeinzelError(msg)
        finally:
            os.close(file)
        return _named(folder, half, name)
    except OSError as exc:
        msg = "it can't be written into Files: the disk is full, or the folder is closed"
        raise HeinzelError(msg) from exc
    finally:
        with contextlib.suppress(OSError):
            half.unlink()


def _named(folder: Path, half: Path, name: str) -> str:
    """Give the finished file its name; a second name for the same file never takes one that is there.

    Raises:
        HeinzelError: If every name like it is taken.
    """
    stem, dot, end = name.rpartition(".")
    stem, end = (stem, f".{end}") if dot else (name, "")
    for number in range(1, _TRIES):
        free = name if number == 1 else f"{stem} {number}{end}"
        with contextlib.suppress(FileExistsError):
            os.link(half, folder / free, follow_symlinks=False)
            return free
    msg = "there are too many files of that name already; choose another one"
    raise HeinzelError(msg)


__all__ = ["file_name", "save"]
