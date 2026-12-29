"""Delete notes for good: the file, also in the trash, every version, and its words in the index (ADR 0218).

Only a person does that, and no tool of a Heinzel leads here. What shall go is written down before the first file goes,
by id alone, so a crash halfway leaves nothing behind: the next call goes on. A note whose file is still there is never
finished together with another one, for its person may have brought it back. The ids of what is gone stay, for the
copies in the person's other workspaces have to go as well (ADR 0219). No other note is written: a link to one that is
gone keeps its words.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._note_folder",
    "heinzel.modules.heinzel._note_head",
    "heinzel.modules.heinzel._this_workspace",
]

import os
import re
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

from pydantic import AwareDatetime, Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_folder import ENDING, TRASH
from heinzel.modules.heinzel._note_head import taken_off
from heinzel.modules.heinzel._this_workspace import same_name
from heinzel.services.core._durable_state import load
from heinzel.services.core._private_control import private_write
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from pathlib import Path

    from heinzel import Kernel

DIARY: Final = "Diary"
"""The kind of the notes a Heinzel writes about its own days."""
_ALL: Final = 1_000_000
_ID: Final = re.compile(r"n-[0-9a-z]{10}")


class _Erased(BaseModel):
    begun: list[str] = Field(default_factory=list)
    """What shall go and may still be there."""
    done: dict[str, AwareDatetime] = Field(default_factory=dict)


def erase_heinzel(kernel: "Kernel", session: str) -> int:
    """Delete the page and the diary of a Heinzel for good; how many notes went.

    It needs nothing of the Heinzel's own record, and may be called again at any time. A Heinzel that still answers
    gets a new page with its next answer, so it has to be gone or silent before.

    Raises:
        HeinzelError: If something can't be read or removed now; the next call goes on.
    """
    return erase(kernel, notes_of(kernel, session))


def notes_of(kernel: "Kernel", session: str) -> list[str]:
    """The ids of what goes with a Heinzel, in the folder and in the trash: its page and its diary.

    A page names its Heinzel in its head. A diary is known by who wrote its first version, which is always kept: so
    neither a new title nor a person's own line in it makes a difference.

    Raises:
        HeinzelError: If the notes can't be read now.
    """
    if not session:
        return []
    book = NoteBook(kernel)
    with book.looking() as look:
        found = [page.note for page in look.pages() if page.about == session and page.workspace == book.folder.own]
        diaries = [hit.note for hit in look.search(kind=DIARY, workspace=book.folder.own, limit=_ALL)[1]]
    for _, gone in book.trash():
        if gone.head.facts.get("profile") == session:
            found.append(gone.note.note)
        elif gone.note.kind == DIARY:
            diaries.append(gone.note)
    for diary in diaries:
        first = next((each for each in book.versions.all(diary.note) if each.number == 1), None)
        if (first.by if first is not None else diary.by).heinzel == session:
            found.append(diary.note)
    return [note for note in dict.fromkeys(found) if note]


def erase(kernel: "Kernel", notes: Iterable[str]) -> int:
    """Delete these notes for good, by their ids, and finish what `erase_rest` would; how many went.

    A second file with the same id goes too, such as one that was doubled in the Finder.

    Raises:
        HeinzelError: If something can't be read or removed now; the next call goes on.
    """
    book = NoteBook(kernel)
    with book.writing():
        kept = _erased(book)
        begun = list(dict.fromkeys([*_without_a_file(book, kept.begun), *notes]))
        if not begun:
            return 0
        trash = [path for path, gone in book.trash() if gone.note.note in begun]
        with book.looking() as look:
            files = [note.path for each in begun if (note := look.by_id(each)) and note.workspace == book.folder.own]
        own = (file.relative_to(book.folder.root).as_posix() for file in _files(book.folder.root / book.folder.own))
        twins = [path for path in own if path not in files and _id_in(book, path) in begun]
        _keep(book, kept.model_copy(update={"begun": list(dict.fromkeys([*kept.begun, *begun]))}))
        for path in (*files, *twins, *trash):
            _remove(book, path)
        _end(book, kept, begun)
    return len(begun)


def erase_rest(kernel: "Kernel") -> int:
    """Finish what an earlier call left of notes whose files are gone; how many went.

    Nobody else can: the person sees such a note nowhere any more, and until it is done no other workspace hears of it.
    One that still has a file here waits for its person, who may have brought it back, and all of them wait while the
    folder of the notes is not there.

    Raises:
        HeinzelError: If something can't be read or removed now; the next call goes on.
    """
    book = NoteBook(kernel)
    if not _erased(book).begun:
        return 0
    with book.writing():
        kept = _erased(book)
        rest = _without_a_file(book, kept.begun)
        if rest:
            _end(book, kept, rest)
    return len(rest)


def drop_file(book: NoteBook, path: str, note: str) -> None:
    """Delete a file of the trash, and the versions of its note unless another file has the same id. Under the lock.

    Raises:
        HeinzelError: If nobody can tell that now, for something can't be read or the folder is not there; then both
            stay, so that they go together later.
    """
    there = _ids(book, but=path) if note else set[str]()
    if there is None:
        msg = "The folder of the notes is not there now"
        raise HeinzelError(msg)
    book.folder.take_away(path)
    if note and note not in there:
        book.versions.drop(note)


def _without_a_file(book: NoteBook, notes: list[str]) -> list[str]:
    """Which of these notes have no file any more, neither in the folder nor in the trash.

    None while the folder is not there or is a link: that never means that its notes are gone.

    Raises:
        HeinzelError: If a file or a folder can't be read now.
    """
    there = _ids(book) if notes else None
    return [] if there is None else [each for each in notes if each not in there]


def _ids(book: NoteBook, but: str = "") -> set[str] | None:
    """The ids of all files in the folder and in the trash, without the file `but`.

    None while the folder is not there or is a link: nobody can tell then.

    Raises:
        HeinzelError: If a file or a folder can't be read now.
    """
    own, trash = (inside / book.folder.own for inside in (book.folder.root, book.folder.root / TRASH))
    files = [file.relative_to(book.folder.root).as_posix() for file in _files(own) + _files(trash)]
    there = {_id_in(book, file) for file in files if file != but}
    if not book.folder.is_there() or own.is_symlink() or trash.is_symlink():  # after the look: a disk can go during it
        return None
    return there


def _end(book: NoteBook, kept: _Erased, notes: list[str]) -> None:
    """Once their files are gone: their versions, their words in the index, and then the line that they are deleted.

    Raises:
        HeinzelError: If something can't be removed now.
    """
    for each in notes:
        book.versions.drop(each)
        if book.versions.all(each):
            msg = "The older versions of a note can't be deleted now; try again"
            raise HeinzelError(msg)
    _wipe(book)
    begun = [each for each in kept.begun if each not in notes]
    _keep(book, _Erased(begun=begun, done={**kept.done, **dict.fromkeys(notes, datetime.now(UTC))}))


def _wipe(book: NoteBook) -> None:
    """Take what is gone out of the lists beside the notes, and only then out of the index, which holds those as well.

    Raises:
        HeinzelError: If the index is in use or can't be made anew now.
    """
    if (write_lists := getattr(book, "_list", None)) is not None:  # 0.9.99rc93, updated meanwhile, has no lists yet
        write_lists()
    book.index.wipe()


def spare(book: NoteBook, note: str) -> None:
    """A note comes back from the trash: a deletion of it that did not get far is called off. Only under the lock.

    Raises:
        HeinzelError: If that can't be read or written now.
    """
    kept = _erased(book)
    if note in kept.begun:
        _keep(book, kept.model_copy(update={"begun": [each for each in kept.begun if each != note]}))


def drop(kernel: "Kernel", note: str) -> None:
    """Delete a note of the trash for good, as its person asked, so that its copies elsewhere go as well.

    When a file with the same id is in the folder again, only what lies in the trash goes: the note is still there.

    Raises:
        HeinzelError: If it is not in the trash, or something can't be read or removed now.
    """
    book = NoteBook(kernel)
    own = book.folder.root / book.folder.own
    if any(_id_in(book, file.relative_to(book.folder.root).as_posix()) == note for file in _files(own)):
        book.drop(note)
        return
    # A press before may have taken the file and no more: then this one goes on.
    if note not in _erased(book).begun and not any(gone.note.note == note for _, gone in book.trash()):
        msg = "This note is not in the trash"
        raise HeinzelError(msg)
    erase(kernel, [note])


def erased(kernel: "Kernel") -> dict[str, datetime]:
    """The ids of the notes of this workspace that were deleted for good, and when."""
    return dict(_erased(NoteBook(kernel)).done)


def erase_copies(kernel: "Kernel", workspace: str, notes: Iterable[str]) -> int:
    """Delete the copies of these notes of another workspace for good, also from the trash; how many files went.

    `workspace`: the folder of that connection as this hz knows it, never as somebody else says it. The ids are the
    other side's word, and so is the head of a copy: both reach only into that folder and its trash. Ids that are not
    there make no difference.

    Raises:
        HeinzelError: If it is this workspace's own folder or none, an id is none, or a copy can't be removed now.
    """
    book, wanted = NoteBook(kernel), frozenset(notes)
    own = same_name(workspace) == same_name(book.folder.own)  # most disks of a Mac take “Mini” and “mini” for one
    if not workspace or workspace.startswith(".") or "/" in workspace or own:
        msg = "Only copies from another workspace are deleted this way"
        raise HeinzelError(msg)
    if not all(map(_ID.fullmatch, wanted)):
        msg = "This is not the id of a note"
        raise HeinzelError(msg)
    gone = 0
    with book.writing():
        for folder in (book.folder.root / workspace, book.folder.root / TRASH / workspace):
            for file in _files(folder):
                path = file.relative_to(book.folder.root).as_posix()
                if _id_in(book, path) in wanted:
                    _remove(book, path)
                    gone += 1
        if gone or (wanted and book.index.is_there):  # the try before may have ended between the files and the index
            _wipe(book)
    return gone


def _files(folder: "Path") -> "list[Path]":
    """The Markdown files below a folder; no link is followed.

    Raises:
        HeinzelError: If a folder can't be read, which never means that nothing is in it.
    """

    def stop(exc: OSError) -> None:
        if not isinstance(exc, FileNotFoundError):
            msg = f"The copies can't be read now: {exc.strerror or type(exc).__name__}"
            raise HeinzelError(msg) from exc

    if folder.is_symlink():
        return []
    return [
        inside / name
        for inside, _, names in folder.walk(on_error=stop)
        for name in names
        if name.lower().endswith(ENDING) and not (inside / name).is_symlink()
    ]


def _id_in(book: NoteBook, path: str) -> str:
    """The id in the head of a file; empty for one that is no text or too large, which is no copy of a note.

    Raises:
        HeinzelError: If the file is there and can't be read.
    """
    try:
        return taken_off(book.folder.read(path))[0].note
    except HeinzelError:
        file = book.folder.root / path
        if file.exists() and not os.access(file, os.R_OK):
            raise
        return ""


def _remove(book: NoteBook, path: str) -> None:
    try:
        book.folder.take_away(path)
    except OSError as exc:
        msg = f"A note can't be deleted now: {exc.strerror or type(exc).__name__}"
        raise HeinzelError(msg) from exc


def _erased(book: NoteBook) -> _Erased:
    return load(book.own / "erased.json", "the list of notes deleted for good", _Erased.model_validate_json, _Erased)


def _keep(book: NoteBook, erased_: _Erased) -> None:
    private_write(book.own / "erased.json", erased_.model_dump_json())


__all__ = [
    "DIARY",
    "drop",
    "drop_file",
    "erase",
    "erase_copies",
    "erase_heinzel",
    "erase_rest",
    "erased",
    "notes_of",
    "spare",
]
