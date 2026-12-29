"""What other parts of hz say about a Heinzel: its mood and its own tags.

The one place to join them (ADR 0220): the mood is of ADR 0221, the tags of the note about each Heinzel (ADR 0218). A
file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._change_models",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._tag_undo",
]

import contextlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._about_itself import LEFT_OUT
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_records import CREW
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._tag_undo import write_tags

if TYPE_CHECKING:
    from datetime import datetime

    from heinzel.kernel import Kernel
    from heinzel.modules.heinzel._crew import Did
    from heinzel.modules.heinzel._note_models import NoteBy


_WORDS: Final = 300
"""So many letters of a message are told; the rest is in message_list."""
UNREAD: Final = "can't be read now, so say that you don't know this part"
NONE: Final = "none"
"""What stands where there is nothing of it."""


@dataclass(frozen=True, slots=True)
class Written:
    """A message or a note of one, and whose words are in what is told of it."""

    at: "datetime"
    row: "dict[str, Any]"
    private: bool = False
    strangers: bool = False
    connector: bool = False
    """Whether what it repeats may be a connector's of the person's Claude account."""


def mood_of(crud: SessionCrud, session: str) -> str:
    """How it is, in one short line, with what led there."""
    from heinzel.modules.heinzel._mood_journal import mood_words  # noqa: PLC0415 - only a list of all needs it

    return mood_words(crud, session)


type TagsNow = "dict[str, list[str] | None] | None"


def tags_of(kernel: "Kernel | None") -> TagsNow:
    """The tags on each page, by the Heinzel it is about; None while the notes can't be read.

    None stands for the tags of a page that may repeat what somebody read: they are left out.
    """
    if kernel is None:
        return {}
    from heinzel.modules.heinzel._note_book import NoteBook  # noqa: PLC0415 - only a list of all needs it

    with contextlib.suppress(HeinzelError, OSError, ValueError):  # the list of who is there never fails over a note
        book = NoteBook(kernel)
        with book.looking() as look:  # the index knows the tags of a page: none has to be opened
            return {
                page.about: None if page.mark and page.tags else page.tags
                for page in look.pages()
                if page.workspace == book.folder.own
            }
    return None


def tags_said(tags: TagsNow, session: str) -> list[str] | str:
    """What one goes by, for whoever reads all about it; also that there are none, for else it would have to guess."""
    if tags is None:
        return UNREAD
    its = tags.get(session, [])
    return LEFT_OUT if its is None else its or NONE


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
        rows.append(Written(since, {"messages": UNREAD}))
    if who[0]:
        return rows  # the notes of another workspace say who wrote them on their own page
    try:
        for note in noted(kernel, who[1], since, until, hears_all=hears_all):
            title = note.title or f"{LEFT_OUT}; note_read tells it, id {note.note}"
            rows.append(Written(note.at, {"note": title, "did": note.did}, private=note.private and bool(note.title)))
    except (HeinzelError, OSError, ValueError):
        rows.append(Written(since, {"notes": UNREAD}))
    return rows


def elsewhere(kernel: "Kernel | None", about: str) -> list[dict[str, Any]]:
    """Those in the workspaces this one is connected to, or only whom `about` fits."""
    if kernel is None:
        return []
    from heinzel.modules.heinzel._between import Between  # noqa: PLC0415 - as below

    return kernel.resolve(Between).told(about) if kernel.provides(Between) else []


def lives_at(kernel: "Kernel", name: str, workspace: str) -> str:
    """The id of the one in another workspace that is called so; empty when nobody or more than one is."""
    from heinzel.modules.heinzel._between import Between  # noqa: PLC0415 - as above

    found = [
        each.id for each in kernel.resolve(Between).neighbours() if (each.name, each.workspace) == (name, workspace)
    ]
    return found[0] if len(found) == 1 else ""


def tag(kernel: "Kernel", session: str, tags: list[str], by: "NoteBy") -> list[str]:
    """Give one its tags, in the place of those it had; what they are now. A change of it like any other, with an Undo.

    `by`: the Heinzel whose person asked for it in its chat, and in which answer.
    """
    crud, turn, here = kernel.resolve(SessionCrud), by.turn or None, by.heinzel or session
    itself = here == session
    author = Author("heinzel", turn=turn) if itself else Author(said_to=(here, by.turn))
    with crud.repository.control_writer(session) as writer:
        marks = JobJournal(crud).marks(writer, author)
        now = write_tags(kernel, writer, session, tags, marks, by=by, turn=author.turn)
    if not itself:
        note_did(crud, here, turn, session, "changed")
    return now


def note_did(crud: SessionCrud, here: str, turn: str | None, session: str, did: "Did") -> None:
    """Write down in the chat `here` what its answer did with another one: Undo stands below that answer."""
    if turn is None:
        return
    with crud.repository.control_writer(here) as writer:
        writer.append(CREW, key=f"{turn}-{did}-{session}", turn=turn, data={"other": session, "did": did})
