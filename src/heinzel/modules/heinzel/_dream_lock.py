"""One night at a time: a press during a night, or a Heinzel that is deleted meanwhile, must not write beside it.

The lock lies with the notes and not in the Heinzel's own record, which may be gone by then (ADR 0223).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_book",
]

from collections.abc import Generator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.services.core._durable_state import StateBusyError, lock_exclusive
from heinzel.services.core._private_control import private_directory

if TYPE_CHECKING:
    from heinzel import Kernel

_WAITS: Final = 2.0


@contextmanager
def one_night(kernel: "Kernel", session: str) -> Generator[None]:
    """Hold the only night this Heinzel may have now. Whoever ends it for good holds this, too.

    Raises:
        StateBusyError: If one is under way.

    Yields:
        While no other night of this Heinzel can begin.
    """
    folder = NoteBook(kernel).own / "nights"
    private_directory(folder)
    with (folder / f"{session}.lock").open("a", encoding="utf-8") as held:
        try:
            lock_exclusive(held, "The night of this Heinzel", _WAITS)
        except StateBusyError as exc:
            msg = "This Heinzel is thinking back on its day right now. Try again in a few minutes"
            raise StateBusyError(msg) from exc
        yield


__all__ = ["one_night"]
