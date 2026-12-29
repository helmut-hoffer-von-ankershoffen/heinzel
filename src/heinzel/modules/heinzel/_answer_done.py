"""What one answer changed that no list of changes holds: its notes, and the steps that did more than look (ADR 0242).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._context_operations",
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._note_did",
    "heinzel.modules.heinzel._rewind_operations",
    "heinzel.modules.heinzel._session_crud",
]

from datetime import timedelta
from typing import Annotated, Final, Literal

from pydantic import Field

from heinzel import CurrentUser, Kernel, Module
from heinzel.modules.heinzel._context_operations import person_only
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_did import noted
from heinzel.modules.heinzel._rewind_operations import cards_left_out, done_in
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.spec._model import BaseModel

_LEAST: Final = timedelta(seconds=1)


class AnswerNote(BaseModel):
    """A note this answer wrote, changed or put away."""

    note: str = Field(description="Its id.")
    title: str = Field(description="What it was called then; empty if nobody knows any more.")
    did: Literal["new", "changed", "undone", "deleted"] = Field(description="What became of it.")


class AnswerDone(BaseModel):
    """What one answer did that stays."""

    session_id: SessionId = Field(description="The Heinzel.")
    turn_id: str = Field(description="The turn of that answer.")
    did: list[str] = Field(description="Its steps that did more than look, in plain words, each once.")
    notes: list[AnswerNote] = Field(description="The notes it wrote, the first one first.")
    cards_left_out: bool = Field(
        default=False, description="Whether what became of some of the Heinzel's cards can't be read now."
    )


def _notes(kernel: Kernel, crud: SessionCrud, session: str, turn: str) -> list[AnswerNote]:
    events = crud.repository.control_read(session).events
    began = next((each.ts for each in events if each.kind == "interactive.started" and each.key == turn), None)
    ended = next((each.ts for each in events if each.kind == "message.replied" and each.key == turn), None)
    if began is None or ended is None:
        return []
    found: dict[str, AnswerNote] = {}
    # `noted` keeps a title with somebody else's words from a Heinzel; this is read by the person alone.
    book = NoteBook(kernel)
    titles = {gone.note.note: gone.note.title for _, gone in book.trash()}
    titles |= {note: each.title for note, each in book.versions.since(began)}
    # A deletion names no answer, only who did it and when.
    for each in reversed(noted(kernel, session, began, ended + _LEAST, hears_all=True)):
        if each.turn == turn or each.did == "deleted":
            first = found.get(each.note)
            did = "new" if first is not None and first.did == "new" and each.did == "changed" else each.did
            found[each.note] = AnswerNote(note=each.note, title=each.title or titles.get(each.note, ""), did=did)
    return list(found.values())


def register_answer_done(module: Module) -> None:
    """Declare it for the app alone, as everything about a single answer."""

    @module.operation(private=True, heads=frozenset({"web"}), audience="everyday")
    def answer_done(
        kernel: Kernel,
        crud: SessionCrud,
        current: CurrentUser,
        session_id: Annotated[SessionId, Field(description="The stable personal session id.")],
        turn_id: Annotated[str, Field(pattern=r"^[a-z]+-[0-9a-f]{8,64}$", description="The answer's `turn_id`.")],
    ) -> AnswerDone:
        """Show what one answer did that stays: the notes it wrote, and its steps that did more than look."""
        person_only(current)
        events = crud.repository.control_read(session_id).events
        return AnswerDone(
            session_id=session_id,
            turn_id=turn_id,
            did=done_in(events, [turn_id], most=None),
            notes=_notes(kernel, crud, session_id, turn_id),
            cards_left_out=cards_left_out(kernel, session_id),
        )


__all__ = ["AnswerDone", "AnswerNote", "register_answer_done"]
