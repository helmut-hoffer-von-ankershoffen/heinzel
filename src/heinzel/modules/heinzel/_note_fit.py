"""What a text has to be to stand in a note (ADR 0218).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_files",
    "heinzel.modules.heinzel._note_folder",
    "heinzel.modules.heinzel._note_head",
    "heinzel.modules.heinzel._note_models",
    "heinzel.modules.heinzel._note_text",
]

from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel.modules.heinzel._note_files import with_ways_to_files
from heinzel.modules.heinzel._note_folder import ENDING
from heinzel.modules.heinzel._note_head import taken_off
from heinzel.modules.heinzel._note_models import MAX_TEXT
from heinzel.modules.heinzel._note_text import title_of, with_ways
from heinzel.spec._unseen import without_unseen

if TYPE_CHECKING:
    from pathlib import Path

    from heinzel.modules.heinzel._note_index import Look
    from heinzel.modules.heinzel._note_text import Link


def fit(text: str, look: "Look", folder: str, notes: "Path") -> str:
    """A text as it is kept in a note of `folder`, with links every editor can follow; `notes`: the folder of them all.

    Raises:
        HeinzelError: If there is none, or too much.
    """

    def lead(link: "Link") -> str:
        whole = f"{link.folder} {link.title}" if link.folder and not link.way else link.title  # as in “AC/DC”
        found = look.titled(link.title, folder=link.folder or folder) or look.titled(whole, folder=folder)
        if found is not None:
            return found.path
        return f"{link.folder if link.way else folder}/{title_of(whole)}{ENDING}"

    text = with_ways_to_files(str(without_unseen(taken_off(text)[1])), folder, notes)
    said = with_ways(text, folder, lead).strip("\n")
    if not said.strip():
        msg = "A note needs a text"
        raise HeinzelError(msg)
    if len(said) > MAX_TEXT:
        msg = f"A note has {MAX_TEXT:,} characters at most; make two of it and link them"
        raise HeinzelError(msg)
    return said


__all__ = ["fit"]
