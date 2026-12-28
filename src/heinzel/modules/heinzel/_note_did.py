"""What one Heinzel wrote into the notes in a time: which note, when, and whether it was new (ADR 0218).

It reads the versions, which are kept a hundred for each note, and the trash. So a deletion is known for 30 days, while
the note lies there; of a note that was deleted for good nothing is known any more.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_book",
]

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Final, Literal

from heinzel.modules.heinzel._note_book import NoteBook

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._note_models import NoteMark

MOST_NOTED: Final = 200
type Did = Literal["new", "changed", "undone", "deleted"]


@dataclass(frozen=True, slots=True)
class Noted:
    """One change of a note, without its text."""

    at: datetime
    note: str
    """Its id."""
    title: str
    """What it was called then; empty where whoever asks may not hear it."""
    did: Did
    turn: str
    """The answer it was done in; empty if it was none, and for a deletion."""
    strangers: bool
    """Whether it may hold somebody else's words."""
    private: bool
    """Whether it may repeat private data: whoever is told its title has heard some."""


def noted(kernel: "Kernel", session: str, since: datetime, until: datetime, *, hears_all: bool) -> list[Noted]:
    """What the Heinzel with this session wrote from `since` on and before `until`, the newest first, 200 at most.

    `hears_all`: whether the asking turn may hear private data. The title of a note that may hold a stranger's words
    is never told here: only `note_read` tells it, and marks the turn.

    Raises:
        HeinzelError: If the notes can't be read now.
    """
    book = NoteBook(kernel)

    def row(at: datetime, note: str, title: str, did: Did, turn: str, mark: "NoteMark") -> Noted:  # noqa: PLR0913, PLR0917 - one row
        told = not mark.strangers and (hears_all or not mark.private)
        return Noted(at, note, title if told else "", did, turn, mark.strangers, bool(mark.private))

    found = [
        row(
            each.at,
            note,
            each.title,
            "undone" if each.undoes is not None else "new" if each.number == 1 else "changed",
            each.by.turn,
            each.mark,
        )
        for note, each in book.versions.since(since)
        if each.by.heinzel == session and since <= each.at < until
    ]
    for _, gone in book.trash():
        head = gone.head
        if head.away is not None and head.away_heinzel == session and since <= head.away < until:
            found.append(row(head.away, gone.note.note, gone.note.title, "deleted", "", head.mark))
    return sorted(found, key=lambda each: each.at, reverse=True)[:MOST_NOTED]


__all__ = ["MOST_NOTED", "Did", "Noted", "noted"]
