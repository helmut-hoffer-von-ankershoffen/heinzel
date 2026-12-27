"""A file that came with something a Heinzel reads, named and not fetched yet (ADR 0214).

An operation that reads the person's data may name the files it met, such as the ones attached to a mail. The Heinzel
hears the short id and what the file is called; how hz fetches it stays here, out of every answer. A Heinzel's turn
keeps the files of what it has read (`heinzel.modules.heinzel._thing_journal`), so only such a file can be opened.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import hashlib
import re
from collections.abc import Iterator
from typing import Final, Self, cast

from pydantic import Field, PrivateAttr

from heinzel.spec._model import BaseModel
from heinzel.spec._text import clean_text

LETTERS: Final = "abcdefghjkmnpqrstvwxyz23456789"
"""What an id is written with: nothing that looks like something else."""
ID: Final = rf"^f-[{LETTERS}]{{6}}$"
MOST_NAME: Final = 80


def file_id(*parts: str) -> str:
    """The short id of a file, the same each time for the same parts."""
    number = int(hashlib.sha256("\0".join(parts).encode()).hexdigest(), 16)
    return "f-" + "".join(LETTERS[number // len(LETTERS) ** at % len(LETTERS)] for at in range(6))


def file_name(name: str) -> str:
    """The name of a file as one short line, for whoever sent it chose it: no folder, no quotes, no marks."""
    last = re.split(r"[/\\]", clean_text(name))[-1]
    plain = " ".join(re.sub(r"[^\w .,()+&@-]", " ", last).split())
    if len(plain) <= MOST_NAME:
        return plain or "file"
    stem, dot, ending = plain.rpartition(".")
    short = 5
    return f"{stem[: MOST_NAME - 7]}….{ending}" if dot and len(ending) <= short else f"{plain[: MOST_NAME - 1]}…"


class OutsideFile(BaseModel):
    """One file that came with what was read."""

    file: str = Field(description="Its id. Your Heinzel opens it with this.", pattern=ID)
    name: str = Field(description="What it is called.")
    bytes: int | None = Field(default=None, ge=0, description="How large it is.")
    _source: tuple[str, ...] = PrivateAttr(default=())

    @classmethod
    def of_mail(cls, message: str, attachment: str, name: str, size: int | None) -> Self:
        """The file `attachment` of the mail `message`, by the ids of the mailbox."""
        made = cls(file=file_id("mail", message, attachment), name=file_name(name), bytes=size)
        made._source = ("mail", message, attachment)
        return made

    @property
    def source(self) -> tuple[str, ...]:
        """What hz fetches it with: the kind of place, then the ids there."""
        return self._source


def files_in(result: object, depth: int = 4) -> Iterator[OutsideFile]:
    """The files named in what an operation answered.

    Yields:
        Each of them, also from the lists and parts of the answer.
    """
    if isinstance(result, OutsideFile):
        yield result
    elif depth and isinstance(result, BaseModel):
        for name in type(result).model_fields:
            yield from files_in(getattr(result, name), depth - 1)
    elif depth and isinstance(result, list | tuple):
        for each in cast("list[object]", result):
            yield from files_in(each, depth - 1)


__all__ = ["ID", "LETTERS", "MOST_NAME", "OutsideFile", "file_id", "file_name", "files_in"]
