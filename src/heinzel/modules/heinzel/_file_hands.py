"""What a Heinzel does with its person's files, checked and undoable (ADR 0248).

A file is named as a person names it: by words of its name, or by its link. Two that fit are never guessed between.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._calendar_hands",
]

import re
from typing import TYPE_CHECKING, Annotated, Final, Literal

from pydantic import Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._calendar_hands import words_in
from heinzel.spec._files import FileChange, FileDraft, StoredFile
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from collections.abc import Sequence

    from heinzel import Files

_MOST: Final = 25
TOP: Final = "top"
_ID: Final = re.compile(r"[A-Za-z0-9_-]{6,200}")
_BY_ID: Final = re.compile(r"id:([A-Za-z0-9_-]{6,200})")
NONE_FITS: Final = (
    "No file fits “{which}”. hz may see only the files it made itself: to search everything, your person signs in "
    "to it once more in the settings and allows “Search all my files”"
)


class FileDone(BaseModel):
    """One thing hz did with a file."""

    did: Literal["make", "change", "trash"] = Field(description="What was done.")
    before: StoredFile | None = Field(default=None, description="The file before; none for a new one.")
    after: StoredFile = Field(description="The file since.")
    back: FileChange | None = Field(default=None, description="The change that takes a change back.")


class FileDesk:
    """The files of the person, through whatever is connected."""

    def __init__(self, files: "Files") -> None:
        """Work through `files`."""
        self._files = files

    def named(self, which: str, folder: str, known: "Sequence[str]" = (), *, search: bool = True) -> StoredFile:
        """The one file somebody means; `known` are those this Heinzel made or changed, the newest first.

        Raises:
            HeinzelError: If none or several fit; the text says which.
        """
        if which.startswith(("https://", "http://")):
            return self._files.look(which)
        if (by_id := _BY_ID.fullmatch(which.strip())) is not None:
            return self._files.look(by_id[1])
        inside = self.named(folder, "", known, search=search) if folder else None
        words = words_in(which)
        found = dict[str, StoredFile]()
        # Its own first: a search may not know yet what was made a moment ago.
        for ref in known[:_MOST]:
            try:
                file = self._files.look(ref)
            except HeinzelError:
                continue  # gone, or not to be seen any more
            found[file.ref] = file
        for file in self._files.find(which, _MOST, inside.ref if inside else "") if search else ():
            found.setdefault(file.ref, file)
        fit = [
            each
            for each in found.values()
            if not each.trashed and words <= words_in(each.title) and (inside is None or each.folder == inside.ref)
        ]
        exact = [each for each in fit if each.title.strip().casefold() == which.strip().casefold()]
        fit = exact or fit
        if not fit:
            raise HeinzelError(NONE_FITS.format(which=which))
        if len(fit) > 1:
            # No name and no address: both come from the connector. hz's own way to say which one is its id.
            told = "; ".join(
                f"a {each.kind}{_changed(each)}, id:{each.ref}" for each in fit[:6] if _ID.fullmatch(each.ref)
            )
            msg = f"Nothing was done: {len(fit)} files fit “{which}”: {told}. Ask which one, then give its id as `file`"
            raise HeinzelError(msg)
        return fit[0]

    def make(self, draft: FileDraft) -> FileDone:
        """Make a file or a folder."""
        return FileDone(did="make", after=self._files.make(draft))

    def change(self, seen: StoredFile, change: FileChange) -> FileDone:
        """Change a file that is as it was `seen`."""
        done = self._files.change(seen.ref, change, seen.revision)
        return FileDone(did="change", before=seen, after=done.file, back=done.back)

    def trash(self, seen: StoredFile) -> FileDone:
        """Put it into the trash.

        Raises:
            HeinzelError: If it changed since it was seen.
        """
        if self._files.look(seen.ref).revision != seen.revision:
            msg = "Nothing was done: this file was changed meanwhile. Look at it again first"
            raise HeinzelError(msg)
        return FileDone(did="trash", before=seen, after=self._files.trash(seen.ref))

    def undo(self, done: FileDone) -> None:
        """Take back what was done; what somebody else changed since stays.

        Raises:
            HeinzelError: If it can't be taken back; the text says why.
        """
        if done.did == "trash":
            self._files.untrash(done.after.ref)
        elif done.did == "change" and done.back is not None:
            self._files.change(done.after.ref, done.back, "")
        else:
            now = self._files.look(done.after.ref)
            if now.trashed:
                return
            if now.kind == "folder" and (left := self._files.find("", _MOST, now.ref)):
                msg = f"“{now.title}” is not empty: “{left[0].title}” is in it. Take that back first, or move it"
                raise HeinzelError(msg)
            self._files.trash(now.ref)


def _changed(file: StoredFile) -> str:
    return f", changed {file.updated_at:%-d %b %Y %H:%M}" if file.updated_at else ""


FileName = Annotated[str, Field(max_length=300, description="The file.")]

__all__ = ["NONE_FITS", "TOP", "FileDesk", "FileDone", "FileName"]
