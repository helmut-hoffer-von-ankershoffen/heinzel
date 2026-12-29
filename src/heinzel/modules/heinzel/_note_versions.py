"""Every version of a note, so that nothing somebody wrote is lost when somebody else goes on with it (ADR 0218).

The file of a note is what counts; these are what it was before. What a person wrote with an editor is kept as a version
of theirs at the moment a Heinzel is about to write over it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import shutil
from collections.abc import Iterator, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Final

from pydantic import AwareDatetime, Field, ValidationError

from heinzel.modules.heinzel._note_models import MAX_VERSIONS, NoteBy, NoteMark, NoteVersion
from heinzel.services.core._private_control import private_write
from heinzel.spec._model import BaseModel

_SPARE: Final = timedelta(seconds=2)
"""A disk may round the moment a file was written."""


class Kept(BaseModel):
    """One version, whole."""

    number: int = Field(ge=1)
    title: str
    tags: list[str]
    text: str
    by: NoteBy
    at: AwareDatetime
    undoes: int | None = None
    mark: NoteMark = NoteMark()
    found: bool = False
    """Of the profile of the person: whether hz only found it when another text took its place, as an editor or another
    of their Macs had written it. What was there before it is not known here."""

    def seen(self) -> NoteVersion:
        """The same without its text."""
        return NoteVersion(
            number=self.number, title=self.title, by=self.by, at=self.at, undoes=self.undoes, mark=self.mark
        )


class Versions:
    """The versions of all notes written here, one file for each."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def all(self, note: str) -> list[Kept]:
        """The versions of a note, the oldest first; a damaged one is left out."""
        found = list[Kept]()
        with contextlib.suppress(OSError):
            for path in sorted((self._folder / note).glob("*.json")):
                with contextlib.suppress(OSError, ValidationError):
                    found.append(Kept.model_validate_json(path.read_bytes()))
        return found

    def since(self, moment: datetime) -> Iterator[tuple[str, Kept]]:
        """Every version written since then, each with its note; a damaged one is left out.

        Only files that are that new are opened: a folder is changed when a version is put into it.

        Yields:
            The note's id and the version, in no order.
        """
        since = (moment - _SPARE).timestamp()
        with contextlib.suppress(FileNotFoundError):
            for folder in self._folder.iterdir():
                with contextlib.suppress(OSError):
                    if folder.stat().st_mtime < since:
                        continue
                    for path in folder.glob("*.json"):
                        with contextlib.suppress(ValidationError, OSError):
                            if path.stat().st_mtime >= since:
                                yield folder.name, Kept.model_validate_json(path.read_bytes())

    def add(self, note: str, version: Kept) -> None:
        """Keep a version; the oldest go when there are too many, but never the first of all."""
        private_write(self._folder / note / f"{version.number:06d}.json", version.model_dump_json())
        for path in sorted((self._folder / note).glob("*.json"))[1:-MAX_VERSIONS]:
            path.unlink(missing_ok=True)

    def drop(self, note: str) -> None:
        """Delete the versions of a note for good."""
        shutil.rmtree(self._folder / note, ignore_errors=True)


def since_when(kept: Sequence[Kept], text: str) -> Kept | None:
    """The version this text is from, if the newest ones all have it and differ only in their title or tags."""
    first = None
    for each in reversed(kept):
        if each.text != text:
            break
        first = each
    return first


def not_taken_back(kept: Sequence[Kept]) -> list[Kept]:
    """The versions that are not taken back: each Undo takes the one it names and itself out."""
    gone = {each.undoes for each in kept if each.undoes is not None}
    return [each for each in kept if each.undoes is None and each.number not in gone]
