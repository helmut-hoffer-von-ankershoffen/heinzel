"""The notes that belong to a Heinzel itself: its page and its diary, with every version of them (ADR 0225).

Other notes it wrote stay in the workspace they were written in. They are the person's, and a connected workspace has a
copy of them anyway.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._between_notes",
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._note_head",
    "heinzel.modules.heinzel._note_versions",
]

import contextlib
import re
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Final

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._between_notes import plain_path
from heinzel.modules.heinzel._move_luggage import PackedNote
from heinzel.modules.heinzel._note_book import NoteBook, ThereAlreadyError
from heinzel.modules.heinzel._note_head import Head, taken_off
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark, Whose
from heinzel.modules.heinzel._note_versions import Kept

if TYPE_CHECKING:
    from heinzel.kernel import Kernel

DIARY: Final = "Diary"
_MOST_KEPT: Final = 100
_VERSION: Final = re.compile(r"(n-[0-9a-z]{10})\.([0-9]{6})\.json")
_NOTE: Final = re.compile(r"n-[0-9a-z]{10}")


class OwnNotes:
    """The page and the diary of the Heinzels of this workspace."""

    def __init__(self, kernel: "Kernel") -> None:
        """Keep where the notes are."""
        self._book = NoteBook(kernel)

    def of(self, heinzel: str) -> list[PackedNote]:
        """Which they are; a diary is one whose first version it wrote."""
        own = self._book.folder.own
        with self._book.looking() as look:
            notes = [each for each in look.all() if each.workspace == own and _NOTE.fullmatch(each.note)]
        found = list[PackedNote]()
        for each in notes:
            kept = self._book.versions.all(each.note) if each.kind == DIARY else []
            if each.about == heinzel or (kept and kept[0].by.heinzel == heinzel):
                found.append(PackedNote(note=each.note, path=each.path.removeprefix(f"{own}/")))
        return found[:20]

    def files(self, note: PackedNote) -> tuple[bytes, dict[str, bytes]]:
        """The file of a note as it is, and its versions by the names they travel under."""
        text = self._book.folder.read(f"{self._book.folder.own}/{note.path}").encode()
        versions = {
            f"{note.note}.{each.number:06d}.json": each.model_dump_json().encode()
            for each in self._book.versions.all(note.note)
        }
        return text, versions

    def check(self, notes: list[PackedNote], heinzel: str, folder: Path) -> None:
        """Look at what came before anything of it is kept.

        Raises:
            HeinzelError: If one is no note of this Heinzel, or would lie anywhere else than among the notes.
        """
        for each in notes:
            text = (folder / "note" / f"{each.note}.md").read_text(encoding="utf-8")
            head, _ = taken_off(text)
            about = head.facts.get("profile")
            if not plain_path(each.path) or head.note != each.note or (about is not None and about != heinzel):
                msg = "One of its notes is not what it should be"
                raise HeinzelError(msg)
        for path in sorted((folder / "version").glob("*.json")):
            try:
                Kept.model_validate_json(path.read_bytes())
            except ValidationError:
                msg = "One of its notes is not what it should be"
                raise HeinzelError(msg) from None

    def bring(self, notes: list[PackedNote], folder: Path) -> None:
        """Let them stand among the notes of this workspace. Done before, it changes nothing."""
        own, book = self._book.folder.own, self._book
        for each in notes:
            text = (folder / "note" / f"{each.note}.md").read_text(encoding="utf-8")
            with book.writing(), book.looking() as look:
                if any(there.note == each.note and there.workspace == own for there in look.all()):
                    continue
            if any(old.note.note == each.note for _, old in book.trash()):
                book.drop(each.note)  # it lies there since it left: what comes now is the same note, and newer
            for path in sorted((folder / "version").glob(f"{each.note}.*.json")):
                if _VERSION.fullmatch(path.name):
                    book.versions.add(each.note, Kept.model_validate_json(path.read_bytes()))
            with book.writing():
                stem, number, target = each.path.removesuffix(".md"), 1, f"{own}/{each.path}"
                while book.folder.there(target):
                    number += 1
                    target = f"{own}/{stem} {number}.md"
                book.folder.write(target, text)

    def leave(self, notes: list[PackedNote], packed: Callable[[PackedNote], bytes | None], home: str) -> list[str]:
        """Take those that went along away here: they live where it lives now. Done before, it changes nothing.

        What was written into one after it was packed is not in the one that went: it becomes a note of its own here,
        before anything goes, and still says what it was written after. The titles of those.

        Raises:
            HeinzelError: If one can't be read or written now; then it stays as it is.
        """
        kept = list[str]()
        for each in notes:
            before = packed(each)
            head, went = taken_off(before.decode()) if before is not None else (Head(), "")
            known = {went}
            while not self._book.leave(each.note, known):  # somebody wrote there since the last look
                for text, mark in self._book.texts(each.note):
                    if text not in known and text.strip():
                        kept.append(self._keep(each, text, mark.with_(head.mark), home))
                    known.add(text)
        return kept

    def _keep(self, note: PackedNote, text: str, mark: NoteMark, home: str) -> str:
        first = f"{note.path.rpartition('/')[2].removesuffix('.md')[:80]}, before the move to {home}"
        for number in range(1, _MOST_KEPT):
            title = first if number == 1 else f"{first} {number}"
            with contextlib.suppress(ThereAlreadyError):
                return self._book.make(Whose(NoteBy(), mark), title, text).title
        msg = "What was written into its notes meanwhile can't be kept beside them"
        raise HeinzelError(msg)


__all__ = ["DIARY", "OwnNotes"]
