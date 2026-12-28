"""Which files of the notes a command of a Heinzel must not see without being marked for it (ADR 0218).

`note_read` marks the turn that reads a stranger's words or private data. A command that searches the folder goes past
that, so whoever runs one leaves these paths out, or marks the turn first.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._note_folder",
]

from pathlib import Path
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_folder import TRASH

if TYPE_CHECKING:
    from heinzel import Kernel

MOST_NAMED: Final = 200
"""With more files than this their folders are named instead."""


def closed_notes(kernel: "Kernel") -> tuple[Path, ...]:
    """The files and folders below the notes that a command may see only in a turn that is marked for it.

    Every note with a mark, the profile of the person, every file that can't be read as a note, the folders of
    workspaces that are not trusted, and the trash; absolute, with links followed. Ask right before each command: a note
    can get its mark at any time.

    Raises:
        HeinzelError: If the notes can't be read now; then a command must see none of them.
    """
    book = NoteBook(kernel)
    root, own = book.folder.root, book.folder.own
    with book.looking() as look:
        files = [root / path for path in look.closed()]
        try:
            others = [each for each in root.iterdir() if each.is_dir() and each.name not in {own, TRASH}]
        except OSError as exc:
            msg = "The folder of the notes can't be read now"
            raise HeinzelError(msg) from exc
        others = [each for each in others if not look.trusts(each.name)]
    if len(files) > MOST_NAMED:
        files = list(dict.fromkeys(file.parent for file in files))
    return tuple(sorted({each.resolve() for each in (root / TRASH, *others, *files)}))


__all__ = ["closed_notes"]
