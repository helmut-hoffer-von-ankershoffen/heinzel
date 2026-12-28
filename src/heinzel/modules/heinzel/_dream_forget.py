"""What the nights of a Heinzel leave behind goes when its person deletes it for good (ADR 0223).

The record of its nights goes with the rest of its record, by whoever calls this. Its page and its diary are notes, so
they go here, with all their versions. What it put into other notes stays: those are the person's.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._dream_lock",
    "heinzel.modules.heinzel._note_erase",
]

from typing import TYPE_CHECKING

from heinzel.modules.heinzel._dream_lock import one_night
from heinzel.modules.heinzel._note_erase import erase_heinzel

if TYPE_CHECKING:
    from heinzel import Kernel


def forget(kernel: "Kernel", session: str) -> int:
    """Delete the page and the diary of this Heinzel for good; how many notes went.

    It needs nothing of the Heinzel's record and may be called again. That one has to be silent and retired before, so
    that no night of it begins any more. While one is under way this refuses, and the caller tries again later.

    Raises:
        HeinzelError: If a night of it is under way, or something can't be removed now.
    """
    with one_night(kernel, session):
        return erase_heinzel(kernel, session)


__all__ = ["forget"]
