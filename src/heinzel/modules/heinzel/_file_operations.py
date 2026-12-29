"""The operations behind a Heinzel's hands in its person's files (ADR 0248); like the calendar's, none has a head.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._calendar_operations",
    "heinzel.modules.heinzel._file_hands",
    "heinzel.modules.heinzel._hands_journal",
    "heinzel.modules.heinzel._hands_words",
]

from typing import Annotated, Any, Final

from pydantic import Field

from heinzel import HeinzelError, Module
from heinzel.modules.heinzel._calendar_operations import Turn, Whose
from heinzel.modules.heinzel._file_hands import FileDesk, FileDone, FileName
from heinzel.modules.heinzel._hands_journal import Hand, HandId, HandsJournal
from heinzel.modules.heinzel._hands_words import file_line
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.spec._files import FileChange, FileContent, FileDraft, Files, StoredFile
from heinzel.spec._model import BaseModel

_WRITES: Final[dict[str, Any]] = {
    "private": True,
    "read_only": False,
    "heads": set(),
    "agents": "never",
    "requires": ["files:read,write"],
    "health_feature": "calendar_hands",
}
_READS: Final[dict[str, Any]] = {
    "private": True,
    "heads": set(),
    "requires": ["files:read"],
    "optional": True,
    "data": "documents",  # not `contained`: a job's run can't be given these to read (ADR 0248)
}
Told = Annotated[str, Field(max_length=300, description="Which file, and what becomes of it.")]


class FileDid(BaseModel):
    """What was done, and the name of the record of it."""

    hand_id: str = Field(description="The name of the record, for taking it back.")
    line: str = Field(description="What was done, in hz's words.")
    done: FileDone = Field(description="What was done, with how it stood before and after.")


class FilesFound(BaseModel):
    """What a search found."""

    files: list[StoredFile] = Field(description="The files, without what is in them.")


def known_files(crud: SessionCrud, session: str) -> list[str]:
    """The files this Heinzel made or changed, the newest first."""
    done = (each.file for each in HandsJournal(crud).of(session) if each.state == "done")
    return list(dict.fromkeys(each.after.ref for each in done if each is not None))


def register_file_operations(module: Module) -> None:
    """Declare them."""

    def keep(crud: SessionCrud, session: str, turn: str, done: FileDone) -> FileDid:
        line = file_line(done)
        return FileDid(hand_id=HandsJournal(crud).did(session, turn, done, line), line=line, done=done)

    @module.operation(**_READS)
    def files_find(
        files: Files,
        query: Annotated[str, Field(max_length=200, description="Words of its name or its text.")],
        folder: Annotated[str, Field(max_length=300, description="The folder's id.")] = "",
    ) -> FilesFound:
        """Search the person's files."""
        return FilesFound(files=files.find(query, 25, folder))

    @module.operation(**_READS)
    def files_named(  # noqa: PLR0913, PLR0917 - what is injected, and what is asked
        files: Files, crud: SessionCrud, session_id: Whose, which: FileName, folder: FileName = "", own: bool = False
    ) -> StoredFile:
        """Find the one file somebody means; `own`: only among those this Heinzel made or changed."""
        return FileDesk(files).named(which, folder, known_files(crud, session_id), search=not own)

    @module.operation(**_READS)
    def files_content(files: Files, ref: FileName) -> FileContent:
        """Read one file."""
        return files.content(ref)

    @module.operation(**_WRITES)
    def files_make(  # noqa: PLR0913, PLR0917 - all that stands on the card
        files: Files,
        crud: SessionCrud,
        session_id: Whose,
        name: FileName,
        what: Told,
        expected_file: FileDraft,
        inside: Annotated[str, Field(max_length=300, description="The folder it goes into, and who sees it.")] = "",
        text: Annotated[str, Field(max_length=60_000, description="What is in it.")] = "",
        expected_request_id: Turn = "",
    ) -> FileDid:
        """Make this among your files."""
        same = name == expected_file.title and text == shown_text(expected_file)
        _as_shown(same and what == f"A new {expected_file.kind}" and bool(inside) == bool(expected_file.folder))
        desk = FileDesk(files)
        desk.still_alone(expected_file.folder, inside)
        return keep(crud, session_id, expected_request_id, desk.make(expected_file))

    @module.operation(**_WRITES)
    def files_change(  # noqa: PLR0913, PLR0917 - all that stands on the card
        files: Files,
        crud: SessionCrud,
        session_id: Whose,
        name: FileName,
        expected_state: StoredFile,
        expected_change: FileChange,
        becomes: Annotated[str, Field(max_length=70_000, description="What changes.")] = "",
        seen_by: Annotated[str, Field(max_length=200, description="Who else sees it.")] = "",
        into: Annotated[str, Field(max_length=300, description="The folder it moves to, and who sees it.")] = "",
        expected_request_id: Turn = "",
    ) -> FileDid:
        """Change this file of yours."""
        same = name == expected_state.title and becomes == shown_change(expected_change)
        _as_shown(same and seen_by == who_sees(expected_state) and bool(into) == bool(expected_change.folder))
        desk = FileDesk(files)
        desk.still_alone(expected_change.folder, into)
        return keep(crud, session_id, expected_request_id, desk.change(expected_state, expected_change))

    @module.operation(**_WRITES)
    def files_trash(  # noqa: PLR0913, PLR0917 - all that stands on the card
        files: Files,
        crud: SessionCrud,
        session_id: Whose,
        name: FileName,
        expected_state: StoredFile,
        seen_by: Annotated[str, Field(max_length=200, description="Who else sees it.")] = "",
        expected_request_id: Turn = "",
    ) -> FileDid:
        """Put this file into the trash; you can bring it back from there."""
        _as_shown(name == expected_state.title and seen_by == who_sees(expected_state))
        return keep(crud, session_id, expected_request_id, FileDesk(files).trash(expected_state))

    @module.operation(**_WRITES)
    def files_take_back(files: Files, crud: SessionCrud, session_id: Whose, hand_id: HandId) -> Hand:
        """Take back one thing that was done with a file.

        Raises:
            HeinzelError: If there is no such thing, or it was changed since.
        """
        journal = HandsJournal(crud)
        hand = journal.one(session_id, hand_id, "done")
        if hand.file is None:
            msg = "There is nothing to take back"
            raise HeinzelError(msg)
        FileDesk(files).undo(hand.file)
        journal.end(session_id, hand_id)
        return hand.model_copy(update={"state": "undone"})


def _as_shown(same: bool) -> None:
    """Refuse a card whose words are not what it would do.

    Raises:
        HeinzelError: If they are not.
    """
    if not same:
        msg = "Nothing was done: the card does not say what it would do. Ask your Heinzel for a new one"
        raise HeinzelError(msg)


def who_sees(file: StoredFile) -> str:
    """Who else sees a file, as the card says it; empty when nobody does."""
    return "Others can open it and see the change" if file.others else ""


def shown_text(draft: FileDraft) -> str:
    """What is in a new file, as the card shows it."""
    return draft.text or "\n".join(" | ".join(row) for row in draft.rows)


def shown_change(change: FileChange) -> str:
    """What a change does, as the card shows it."""
    said = list[str]()
    if change.title is not None:
        said.append(f"New name: {change.title}")
    if change.folder is not None:
        said.append("It moves to another folder" if change.folder else "It moves to the top")
    if change.put is not None:
        said.append(f"“{change.find}” becomes “{change.put}”" if change.find else f"At the end: {change.put}")
    if change.rows:
        where = f"From cell {change.at}" if change.at else "New rows"
        said += [f"{where}:", *(" | ".join(map(str, row)) for row in change.rows)]
    return "\n".join(said)


__all__ = ["FileDid", "FilesFound", "known_files", "register_file_operations", "shown_change", "shown_text", "who_sees"]
