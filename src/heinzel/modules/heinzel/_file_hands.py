"""What a Heinzel does with its person's files, checked and undoable (ADR 0248).

A file is named as a person names it: by words of its name, or by its link. Two that fit are never guessed between.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._calendar_hands",
]

import hashlib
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
OPEN: Final = "; others can open it"
"""What stands behind a folder's name when somebody beside its person can open it."""
SHARED: Final = (
    "Nothing was done: “{title}” was shared meanwhile, so others can open it now. Ask your Heinzel again: then "
    "the card says so"
)
GROWN: Final = (
    "“{title}” holds something else than this Heinzel first put into it, so it stays where it is. Take back what was "
    "changed in it first, or put it into the trash yourself"
)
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
    holds: str = Field(default="", description="A mark of what was in a new file; empty for a folder, or if unread.")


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
        made = self._files.make(draft)
        try:
            holds = self._holds(made)
        except HeinzelError:
            holds = ""  # it is made all the same; Undo goes by its revision then
        return FileDone(did="make", after=made, holds=holds)

    def _holds(self, file: StoredFile) -> str:
        """A mark of what is in a file, which only its content changes: a revision may move a moment after a write."""
        if file.kind in {"folder", "other"}:
            return ""
        content = self._files.content(file.ref)
        rows = ["\t".join(row).rstrip() for row in content.rows]
        there = "\n".join([content.text.strip(), *rows]).rstrip()
        return hashlib.sha256(there.encode(errors="surrogatepass")).hexdigest()

    def still_alone(self, folder: str | None, said: str) -> None:
        """Refuse when others can open the folder something goes into and the card did not say so.

        Raises:
            HeinzelError: If they can.
        """
        if not folder or said.endswith(OPEN):
            return
        there = self._files.look(folder)
        if there.others:
            raise HeinzelError(SHARED.format(title=there.title))

    def _as_seen(self, seen: StoredFile) -> StoredFile:
        """The file now. Sharing it moves no revision, so that is looked at by itself.

        Raises:
            HeinzelError: If others can open it since it was seen.
        """
        now = self._files.look(seen.ref)
        if now.others and not seen.others:
            raise HeinzelError(SHARED.format(title=now.title))
        return now

    def change(self, seen: StoredFile, change: FileChange) -> FileDone:
        """Change a file that is as it was `seen`.

        Raises:
            HeinzelError: If others can open it since, it was changed since, or the change can't be made.
        """
        self._as_seen(seen)
        done = self._files.change(seen.ref, change, seen.revision)
        return FileDone(did="change", before=seen, after=done.file, back=done.back)

    def trash(self, seen: StoredFile) -> FileDone:
        """Put it into the trash.

        Raises:
            HeinzelError: If it changed since it was seen, or others can open it since.
        """
        if self._as_seen(seen).revision != seen.revision:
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
            grown = self._holds(now) != done.holds if done.holds else now.revision != done.after.revision
            if grown and now.kind != "folder":
                raise HeinzelError(GROWN.format(title=now.title))
            self._files.trash(now.ref)


def _changed(file: StoredFile) -> str:
    return f", changed {file.updated_at:%-d %b %Y %H:%M}" if file.updated_at else ""


FileName = Annotated[str, Field(max_length=300, description="The file.")]

__all__ = ["NONE_FITS", "OPEN", "TOP", "FileDesk", "FileDone", "FileName"]
