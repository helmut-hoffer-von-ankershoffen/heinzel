"""What other parts of hz say about a Heinzel: its mood and its own tags.

The one place to join them (ADR 0220): the mood is of ADR 0221, the tags of the note about each Heinzel (ADR 0218). A
file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
]

import contextlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._about_itself import LEFT_OUT

if TYPE_CHECKING:
    from datetime import datetime

    from heinzel.kernel import Kernel
    from heinzel.modules.heinzel._note_models import NoteBy
    from heinzel.modules.heinzel._session_crud import SessionCrud


_WORDS: Final = 300
"""So many letters of a message are told; the rest is in message_list."""
_UNREAD: Final = "can't be read now, so say that you don't know this part"


@dataclass(frozen=True, slots=True)
class Written:
    """A message or a note of one, and whose words are in what is told of it."""

    at: "datetime"
    row: "dict[str, Any]"
    private: bool = False
    strangers: bool = False
    connector: bool = False
    """Whether what it repeats may be a connector's of the person's Claude account."""


def mood_of(crud: "SessionCrud", session: str) -> str:
    """How it is, in one short line, with what led there."""
    from heinzel.modules.heinzel._mood_journal import mood_words  # noqa: PLC0415 - only a list of all needs it

    return mood_words(crud, session)


def tags_of(kernel: "Kernel | None") -> dict[str, list[str]]:
    """The tags on each page, by the Heinzel it is about; a page that may repeat what somebody read is left out."""
    if kernel is None:
        return {}
    from heinzel.modules.heinzel._note_book import NoteBook  # noqa: PLC0415 - only a list of all needs it

    with contextlib.suppress(HeinzelError, OSError, ValueError):  # the list of who is there never fails over a note
        book = NoteBook(kernel)
        with book.looking() as look:  # the index knows the tags of a page: none has to be opened
            return {
                page.about: page.tags for page in look.pages() if page.workspace == book.folder.own and not page.mark
            }
    return {}


def written(  # noqa: PLR0913 - whose, for whom, when, and what this turn may hear
    kernel: "Kernel | None",
    who: tuple[str, str],
    reader: str,
    since: "datetime",
    until: "datetime",
    *,
    hears_all: bool,
) -> "list[Written]":
    """What one wrote to others and into the notes in a time. `who`: its workspace, empty for this one, and its id."""
    if kernel is None:
        return []
    from heinzel.modules.heinzel._message_wrote import wrote  # noqa: PLC0415 - only a look back needs them
    from heinzel.modules.heinzel._note_did import noted  # noqa: PLC0415 - as above

    rows = list[Written]()
    try:
        told = wrote(kernel, who, since, until, reader=reader, hears_all=hears_all)
        for each in told:
            words = LEFT_OUT if each.words is None else each.words[:_WORDS]
            marked = each.words is not None and each.private
            row = {"wrote_to": ", ".join(each.to), "words": words}
            told_all = each.words is not None
            rows.append(Written(each.at, row, marked, each.strangers and told_all, each.connector and told_all))
    except (HeinzelError, OSError, ValueError):
        rows.append(Written(since, {"messages": _UNREAD}))
    if who[0]:
        return rows  # the notes of another workspace say who wrote them on their own page
    try:
        for note in noted(kernel, who[1], since, until, hears_all=hears_all):
            title = note.title or f"{LEFT_OUT}; note_read tells it, id {note.note}"
            rows.append(Written(note.at, {"note": title, "did": note.did}, private=note.private and bool(note.title)))
    except (HeinzelError, OSError, ValueError):
        rows.append(Written(since, {"notes": _UNREAD}))
    return rows


def lives_at(kernel: "Kernel", name: str, workspace: str) -> str:
    """The id of the one in another workspace that is called so; empty when nobody or more than one is."""
    from heinzel.modules.heinzel._between import Between  # noqa: PLC0415 - as above

    found = [
        each.id for each in kernel.resolve(Between).neighbours() if (each.name, each.workspace) == (name, workspace)
    ]
    return found[0] if len(found) == 1 else ""


def tag(kernel: "Kernel", session: str, tags: list[str], by: "NoteBy") -> list[str]:
    """Give one its tags, in the place of those it had; what they are now."""
    from heinzel.modules.heinzel._note_profile import Profiles  # noqa: PLC0415 - as above

    return Profiles(kernel).own(session, tags=tags, by=by).tags
