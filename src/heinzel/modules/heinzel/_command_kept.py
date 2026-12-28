"""What a Heinzel's commands printed is kept for good, packed after a week (ADR 0224).

A command that ended long ago leaves the folder in which hz looks for what runs. One small file says what it was and how
it ended, and its output lies packed where it lay before, so that it opens only for whoever could see it then. It goes
with its Heinzel's chat, when a person deletes that for good (`_command_forget`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._space_record",
]

import gzip
import os
import shutil
from pathlib import Path
from typing import IO, Final, cast

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel import _command_store as store
from heinzel.modules.heinzel._command_models import Command, Ended
from heinzel.modules.heinzel._space_record import STRANGER
from heinzel.spec._model import BaseModel

KEPT: Final = "kept"
"""In the folder of a Heinzel's commands: one file for each that ended long ago."""
_PACKED: Final = ".gz"


class Old(BaseModel):
    """A command of which only this and its output is left."""

    about: Command
    ended: Ended


def printed_in(folder: Path, about: Command) -> Path:
    """The file with all a command printed, packed or not, in the folder of its Heinzel's commands."""
    plain = folder / f"printed-{about.outside}" / f"{about.id}.txt"
    names = (f"{about.id}.txt", f"{about.id}.txt{_PACKED}")
    # Its mark may have gone up since `about` was read, and its output with it.
    first = 0 if about.lost else about.outside
    places = [folder / f"printed-{level}" / name for level in range(first, STRANGER + 1) for name in names]
    return next((each for each in places if each.exists()), plain)


def is_packed(place: Path) -> bool:
    """Whether this output is packed."""
    return place.suffix == _PACKED


def opened(place: Path) -> IO[bytes]:
    """An output to read, packed or not.

    Raises:
        OSError: If it can't be read.
    """
    return cast("IO[bytes]", gzip.open(place, "rb")) if is_packed(place) else place.open("rb")


def pack(folder: Path, about: Command, ended: Ended) -> None:
    """Pack what a command printed, and keep what it was; cut off halfway, the next time finishes it.

    Raises:
        OSError: If the disk is full or can't be written; everything is still there then.
    """
    plain = folder / f"printed-{about.outside}" / f"{about.id}.txt"
    if plain.exists():
        packed = plain.with_name(plain.name + _PACKED)
        new = packed.with_name(packed.name + ".new")
        new.unlink(missing_ok=True)
        with plain.open("rb") as old, open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as raw:  # noqa: PTH123 - a file nobody else may read
            with gzip.GzipFile(fileobj=raw, mode="wb", filename="", compresslevel=6) as put:
                shutil.copyfileobj(old, put, 1 << 20)
            raw.flush()
            os.fsync(raw.fileno())
        new.replace(packed)
    (folder / KEPT).mkdir(mode=0o700, exist_ok=True)
    store.put(folder / KEPT / f"{about.id}.json", Old(about=about, ended=ended).model_dump_json())
    plain.unlink(missing_ok=True)
    shutil.rmtree(folder / about.id, ignore_errors=True)


def old(folder: Path, command: str) -> Old | None:
    """A command that ended long ago; None when there is none of that name."""
    if not command.startswith("c-") or not command[2:].isalnum():
        return None
    try:
        return Old.model_validate_json(store.get(folder / KEPT / f"{command}.json"))
    except (HeinzelError, OSError, ValidationError):
        return None


def every(folder: Path) -> list[Old]:
    """All commands of a Heinzel that ended long ago. Such a file never changes, so each is read once."""
    forgotten()
    try:
        places = sorted((folder / KEPT).glob("c-*.json"))
    except OSError:
        return []
    return [each for place in places if (each := _read(folder, place.stem)) is not None]


_READ: Final = dict[Path, Old]()
_MOST_READ: Final = 20_000


def _read(folder: Path, command: str) -> Old | None:
    place = folder / command
    if (known := _READ.get(place)) is None and (known := old(folder, command)) is not None:
        if len(_READ) >= _MOST_READ:
            _READ.clear()
        _READ[place] = known
    return known


def forgotten() -> None:
    """Let go of what was read of chats that are deleted by now, also by another process of hz."""
    gone = {folder for folder in {place.parent for place in list(_READ)} if not folder.exists()}
    for place in [place for place in list(_READ) if place.parent in gone]:
        _READ.pop(place, None)


def forget(session: str) -> None:
    """Hold nothing more of the commands of a Heinzel that was deleted for good."""
    for place in [each for each in list(_READ) if each.parent.name == session]:
        _READ.pop(place, None)


__all__ = ["KEPT", "Old", "every", "forget", "forgotten", "is_packed", "old", "opened", "pack", "printed_in"]
