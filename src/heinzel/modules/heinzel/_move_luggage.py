"""All that is a Heinzel in one file, for the way to another workspace of its person (ADR 0225).

A first line says what follows, each part with its size and its hash; then the parts themselves. The list is closed: a
part is one of the places named here, and its name fits that place, so nothing that arrives leads anywhere else. Keys,
sign-ins, folders and connectors have no place in it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import hashlib
import os
import re
import shutil
from collections.abc import Callable, Iterable, Sequence
from io import BufferedReader
from pathlib import Path
from typing import Final, Literal

from pydantic import AwareDatetime, ConfigDict, Field, ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._move_models import MOST_LUGGAGE
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.spec._model import BaseModel
from heinzel.spec._outside_files import LETTERS

Place = Literal["main", "main-text", "control", "control-text", "thing", "note", "version", "message"]
HEAD: Final = "head.json"
"""Where the first line lies once all is laid out; written last, so that it says that all of it is there."""
MOST_HEAD: Final = 32 * 1024 * 1024
MOST_PARTS: Final = 200_000
_ID: Final = r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}"
_NAMES: Final[dict[Place, re.Pattern[str]]] = {
    "main": re.compile(r"session\.jsonl"),
    "control": re.compile(r"session\.jsonl"),
    "main-text": re.compile(rf"{_ID}\.jsonl"),
    "control-text": re.compile(rf"{_ID}\.jsonl"),
    "thing": re.compile(rf"{_ID}\.(?:pdf|jpg|txt|csv|words|whole)|f-[{LETTERS}]{{6}}\.[0-9a-f]{{64}}\.jpg"),
    "note": re.compile(r"n-[0-9a-z]{10}\.md"),
    "version": re.compile(r"n-[0-9a-z]{10}\.[0-9]{6}\.json"),
    "message": re.compile(rf"{_ID}\.json"),
}
_DAMAGED: Final = "Its things did not arrive as they were packed"
_BLOCK: Final = 1024 * 1024


class _Fixed(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Part(_Fixed):
    """One file among the things."""

    place: Place = Field(description="What it is.")
    name: str = Field(min_length=1, max_length=160, description="What it is called there.")
    size: int = Field(ge=0, le=MOST_LUGGAGE, description="How long it is.")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="Its hash.")


class Maker(_Fixed):
    """The Heinzel in whose chat it was made."""

    heinzel: SessionId = Field(description="Its id.")
    name: str = Field(max_length=64, description="Its name then; empty where that may repeat what it had read.")


class PackedNote(_Fixed):
    """Its page or its diary, by the id the note keeps."""

    note: str = Field(pattern=r"^n-[0-9a-z]{10}$", description="The note.")
    path: str = Field(min_length=1, max_length=1_600, description="Where it stood in the folder of its workspace.")


class Luggage(_Fixed):
    """The first line: whose things these are, and what they are."""

    form: Literal[1] = Field(description="The form of this file.")
    move: str = Field(pattern=r"^move-[0-9a-f]{32}$", description="The move.")
    heinzel: SessionId = Field(description="Whose things these are.")
    name: str = Field(min_length=1, max_length=64, description="Its name.")
    home: str = Field(min_length=1, max_length=128, description="The workspace it leaves.")
    packed_at: AwareDatetime = Field(description="When they were packed.")
    made_by: Maker | None = Field(default=None, description="In whose chat it was made; null: its person made it.")
    notes: list[PackedNote] = Field(default_factory=list[PackedNote], max_length=20, description="Its own notes.")
    parts: list[Part] = Field(max_length=MOST_PARTS, description="What follows, in this order.")


type Source = Path | bytes


def part_of(place: Place, name: str, source: Source) -> Part:
    """What the first line says about one file.

    Raises:
        HeinzelError: If it can't be read, or can't be called so.
    """
    if not _NAMES[place].fullmatch(name):
        msg = "One of its files has a name that can't go along"
        raise HeinzelError(msg)
    if isinstance(source, bytes):
        return Part(place=place, name=name, size=len(source), sha256=hashlib.sha256(source).hexdigest())
    with _reading(source) as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
        return Part(place=place, name=name, size=handle.tell(), sha256=digest)


def _reading(path: Path) -> BufferedReader:
    try:
        return os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb")
    except OSError:
        msg = "One of its files can't be read"
        raise HeinzelError(msg) from None


def _copied(reading: BufferedReader, size: int, write: Callable[[bytes], object]) -> str:
    """Copy so many bytes; their hash.

    Raises:
        HeinzelError: If there are fewer.
    """
    digest = hashlib.sha256()
    while size:
        block = reading.read(min(size, _BLOCK))
        if not block:
            raise HeinzelError(_DAMAGED)
        digest.update(block)
        write(block)
        size -= len(block)
    return digest.hexdigest()


def pack(head: Luggage, sources: Sequence[Source], target: Path) -> tuple[str, int]:
    """Write the file; its hash and its size. The same again writes it anew.

    Raises:
        HeinzelError: If a file changed while it was packed, or it is too much.
    """
    first = head.model_dump_json().encode() + b"\n"
    if len(first) > MOST_HEAD or len(first) + sum(each.size for each in head.parts) > MOST_LUGGAGE:
        msg = "It has too much to bring along"
        raise HeinzelError(msg)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    whole = hashlib.sha256(first)
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "wb") as handle:

        def write(block: bytes) -> None:
            whole.update(block)
            handle.write(block)

        handle.write(first)
        for part, source in zip(head.parts, sources, strict=True):
            if isinstance(source, bytes):
                write(source)
                continue
            with _reading(source) as reading:
                if _copied(reading, part.size, write) != part.sha256:
                    msg = "One of its files changed while it was packed"
                    raise HeinzelError(msg)
        handle.flush()
        os.fsync(handle.fileno())
        return whole.hexdigest(), handle.tell()


def first_line(source: Path) -> Luggage:
    """What a packed file says is in it.

    Raises:
        HeinzelError: If it can't be read.
    """
    with _reading(source) as handle:
        return _head(handle.readline(MOST_HEAD + 1))


def packed(source: Path, place: Place, name: str) -> bytes | None:
    """One part of a packed file; None when it is not in there.

    Raises:
        HeinzelError: If it can't be read.
    """
    with _reading(source) as handle:
        head = _head(handle.readline(MOST_HEAD + 1))
        for part in head.parts:
            if (part.place, part.name) == (place, name):
                return handle.read(part.size)
            handle.seek(part.size, os.SEEK_CUR)
    return None


def unpack(source: Path, sealed: str, folder: Path) -> Luggage:
    """Check the file as a whole and lay its parts out in `folder`, which is made anew.

    Raises:
        HeinzelError: If anything of it is not as it was packed, or has no place here.
    """
    with _reading(source) as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != sealed:
            raise HeinzelError(_DAMAGED)
        handle.seek(0)
        head = _head(handle.readline(MOST_HEAD + 1))
        with contextlib.suppress(FileNotFoundError):
            shutil.rmtree(folder)
        folder.mkdir(mode=0o700, parents=True)
        for part in head.parts:
            target = place_in(folder, part.place, part.name)
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, "wb") as writing:
                if _copied(handle, part.size, writing.write) != part.sha256:
                    raise HeinzelError(_DAMAGED)
                writing.flush()
                os.fsync(writing.fileno())
        if handle.read(1):
            raise HeinzelError(_DAMAGED)
    descriptor = os.open(folder / HEAD, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as writing:
        writing.write(head.model_dump_json())
        writing.flush()
        os.fsync(writing.fileno())
    for each in (*(inside for inside, _, _ in folder.walk()), folder.parent):  # the names, too, are on the disk
        kept = os.open(each, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(kept)
        finally:
            os.close(kept)
    return head


def place_in(folder: Path, place: Place, name: str) -> Path:
    """Where a part lies once it is laid out: the texts of a record beside it, as hz keeps them."""
    kind, _, text = place.partition("-")
    return folder / kind / "turns" / name if text else folder / kind / name


def _head(line: bytes) -> Luggage:
    try:
        head = Luggage.model_validate_json(line)
    except ValidationError:
        msg = "These things were packed by an hz this one doesn't understand. Update hz on both computers"
        raise HeinzelError(msg) from None
    seen = {(part.place, part.name.casefold()) for part in head.parts}
    if len(seen) != len(head.parts) or not all(_NAMES[part.place].fullmatch(part.name) for part in head.parts):
        raise HeinzelError(_DAMAGED)
    return head


def named(head: Luggage, place: Place) -> Iterable[str]:
    """The names of its parts in one place."""
    return [part.name for part in head.parts if part.place == place]


__all__ = [
    "HEAD",
    "Luggage",
    "Maker",
    "PackedNote",
    "Part",
    "Source",
    "first_line",
    "named",
    "pack",
    "packed",
    "part_of",
    "place_in",
    "unpack",
]
