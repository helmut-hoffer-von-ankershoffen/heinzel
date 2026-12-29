"""Which folders a Heinzel was given, and what it may do there (ADR 0214).

Its person gives one with the plus of the chat, to look or to look and change, and takes it back on its page. Whoever
opens something for a Heinzel asks here at the beginning of each run and never keeps the answer: a folder that was
taken back is closed from then on.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._thing_folder",
    "heinzel.modules.heinzel._thing_journal",
    "heinzel.modules.heinzel._thing_models",
]

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from heinzel.modules.heinzel._thing_folder import why_closed
from heinzel.modules.heinzel._thing_journal import ThingJournal
from heinzel.modules.heinzel._thing_models import switched_on

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud


@dataclass(frozen=True, slots=True)
class GivenTo:
    """A folder one Heinzel was given."""

    path: Path
    name: str
    change: bool
    """Whether it may change what is in there; else it only looks."""
    why: str = ""
    """Why it can't be used now, in a sentence: then it stays closed. Empty if it can."""
    code: bool = False
    """Whether it is the Heinzel's own copy of a code folder, not the person's folder itself."""


def folders_of(crud: "SessionCrud", session_id: str) -> tuple[GivenTo, ...]:
    """The folders the Heinzel `session_id` was given, in that order; none while files are switched off here."""
    if not switched_on():
        return ()
    return tuple(
        GivenTo(Path(each.path), each.name, each.change, why_closed(each.path))
        for each in ThingJournal(crud, session_id).folders()
    )


__all__ = ["GivenTo", "folders_of"]
