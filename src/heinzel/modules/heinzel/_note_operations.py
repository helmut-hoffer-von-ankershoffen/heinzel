"""The notes of your Heinzels in the app and at a terminal: look, write, take back, delete (ADR 0218).

Only the person whose hz it is sees them here, never an agent. What a Heinzel does with notes are its tools in a chat
(`_note_kit`). A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._note_erase",
    "heinzel.modules.heinzel._note_profile",
    "heinzel.modules.heinzel._note_shown",
    "heinzel.modules.heinzel._note_tags",
]

from typing import Annotated, Final

from pydantic import Field, ValidationError

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel._job_operations import owner_only
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_erase import drop
from heinzel.modules.heinzel._note_models import (
    MAX_TAGS,
    MAX_TEXT,
    Note,
    NoteBy,
    NoteGraph,
    NoteId,
    NoteList,
    TagJoin,
    Whose,
)
from heinzel.modules.heinzel._note_profile import Profiles
from heinzel.modules.heinzel._note_shown import graph, listed, shown
from heinzel.modules.heinzel._note_tags import Tags

HEADS: Final = frozenset({"cli", "web", "api-private"})
Which = Annotated[NoteId, Field(description="The note, as `notes` names it.")]
Tag = Annotated[str, Field(max_length=60, description="Only notes with this tag.")]
Place = Annotated[str, Field(max_length=100, description="Only notes of this workspace.")]


def _book(current: CurrentUser, kernel: Kernel) -> NoteBook:
    owner_only(current)
    return NoteBook(kernel)


def _you() -> Whose:
    return Whose(NoteBy())


def _page(kernel: Kernel, heinzel: str) -> str:
    """The id of a Heinzel's page with what hz knows of it now; one that has none yet gets it.

    Raises:
        HeinzelError: If there is no such Heinzel.
    """
    try:
        return Profiles(kernel).refresh(heinzel).note
    except (FileNotFoundError, ValidationError):
        msg = "There is no such Heinzel here"
        raise HeinzelError(msg) from None


def register_note_operations(module: Module) -> None:
    """Declare how a person looks at notes."""

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def notes(  # noqa: PLR0913, PLR0917 - each is one way to ask for less
        current: CurrentUser,
        kernel: Kernel,
        words: Annotated[str, Field(max_length=400, description="Words to look for; none lists the newest.")] = "",
        tag: Tag = "",
        kind: Annotated[str, Field(max_length=60, description="Only these: `Note`, or `Heinzel` for profiles.")] = "",
        workspace: Place = "",
        turn: Annotated[str, Field(max_length=200, description="Only what was written in this answer.")] = "",
        away: Annotated[bool, Field(description="What is in the trash instead; it stays there for 30 days.")] = False,
        offset: Annotated[int, Field(ge=0, description="How many to pass over.")] = 0,
        limit: Annotated[int, Field(ge=1, le=200, description="How many at most.")] = 50,
    ) -> NoteList:
        """List or search the notes your Heinzels keep, the best match or the newest first."""
        book = _book(current, kernel)
        if away:
            book.tidy()
        return listed(
            book,
            words=words,
            tag=tag,
            kind=kind,
            workspace=workspace,
            turn=turn,
            away=away,
            offset=offset,
            limit=limit,
            joins=[each for each in reversed(Tags(book).joins()) if not each.undone],
        )

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def note(
        current: CurrentUser,
        kernel: Kernel,
        note: Annotated[str, Field(max_length=100, description="Its id (n-…) or its title.")] = "",
        heinzel: Annotated[str, Field(max_length=100, description="Instead: the Heinzel whose page to show.")] = "",
        number: Annotated[int | None, Field(ge=1, description="With the text of this older version.")] = None,
    ) -> Note:
        """Show one note: its text, its links both ways, and its versions.

        Raises:
            HeinzelError: If it is not said which one, or there is none.
        """
        book = _book(current, kernel)
        if bool(note.strip()) == bool(heinzel.strip()):
            msg = "Name either a note or a Heinzel"
            raise HeinzelError(msg)
        return shown(book, note if note.strip() else _page(kernel, heinzel), number)

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def note_graph(  # noqa: PLR0913, PLR0917 - each is one way to ask for less
        current: CurrentUser,
        kernel: Kernel,
        note: Annotated[str, Field(max_length=100, description="Only what is around this note.")] = "",
        steps: Annotated[int, Field(ge=1, le=4, description="How many links away from it.")] = 2,
        workspace: Place = "",
        tag: Tag = "",
        limit: Annotated[int, Field(ge=1, le=2000, description="How many notes, those with most links first.")] = 300,
    ) -> NoteGraph:
        """Show the notes and the links between them, for a picture."""
        return graph(_book(current, kernel), note=note, steps=steps, workspace=workspace, tag=tag, limit=limit)


def register_note_changes(module: Module) -> None:
    """Declare how a person writes and deletes notes themselves."""

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def note_save(  # noqa: PLR0913, PLR0917 - all a person can write
        current: CurrentUser,
        kernel: Kernel,
        text: Annotated[str, Field(min_length=1, max_length=MAX_TEXT, description="Its text in Markdown.")],
        title: Annotated[str, Field(max_length=300, description="Its title; empty: it stays.")] = "",
        tags: Annotated[list[str] | None, Field(max_length=MAX_TAGS, description="Its tags; none: they stay.")] = None,
        note: Annotated[str, Field(max_length=100, description="Which one; empty for a new one.")] = "",
        version: Annotated[str, Field(max_length=64, description="The `version` you saw; refused if it changed.")] = "",
        checked: Annotated[
            bool, Field(description="You have read it: it no longer counts as holding somebody else's words.")
        ] = False,
    ) -> Note:
        """Write a note, or the next version of one."""
        book = _book(current, kernel)
        if not note:
            return shown(book, book.make(_you(), title, text, tags or ()).note)
        did = book.go_on(_you(), note, text=text, title=title, tags=tags, seen=version or None, checked=checked)
        return shown(book, did.note)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def note_undo(current: CurrentUser, kernel: Kernel, note: Which) -> Note:
        """Take the last change of a note back; taking back the first one puts it into the trash."""
        book = _book(current, kernel)
        return shown(book, book.undo(_you(), note).note)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def note_delete(current: CurrentUser, kernel: Kernel, note: Which) -> Note:
        """Delete a note: no Heinzel finds it any more, and it stays in the trash for 30 days."""
        book = _book(current, kernel)
        return shown(book, book.delete(_you(), note).note)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def note_bring_back(current: CurrentUser, kernel: Kernel, note: Which) -> Note:
        """Take a note out of the trash."""
        book = _book(current, kernel)
        return shown(book, book.bring_back(_you(), note).note)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def note_drop(current: CurrentUser, kernel: Kernel, note: Which) -> NoteList:
        """Delete a note in the trash for good, with all its versions; this can't be taken back."""
        book = _book(current, kernel)
        drop(kernel, note)
        return listed(book, away=True)

    _register_pages_and_tags(module)


def _register_pages_and_tags(module: Module) -> None:
    """Declare what a person changes on the page of a Heinzel, and in the tags of all notes."""

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def note_section_save(  # noqa: PLR0913, PLR0917 - which part, and what was there
        current: CurrentUser,
        kernel: Kernel,
        heinzel: Annotated[str, Field(min_length=1, max_length=100, description="The Heinzel whose page it is on.")],
        heading: Annotated[str, Field(min_length=1, max_length=100, description="The heading above it.")],
        text: Annotated[str, Field(max_length=MAX_TEXT, description="What shall stand there; empty: nothing.")],
        before: Annotated[str, Field(max_length=MAX_TEXT, description="What you saw there; refused if it changed.")],
    ) -> Note:
        """Write one part of the page of a Heinzel; the other parts stay as they are."""
        book = _book(current, kernel)
        page = _page(kernel, heinzel)

        def new(now: str) -> str:
            if now.strip() != before.strip():
                msg = "This part changed in the meantime, so nothing was written over"
                raise HeinzelError(msg)
            return text

        Profiles(kernel).change_section(heinzel, heading, new)
        return shown(book, page)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def note_tag_join(
        current: CurrentUser,
        kernel: Kernel,
        old: Annotated[str, Field(min_length=1, max_length=60, description="The tag that goes.")],
        new: Annotated[str, Field(min_length=1, max_length=60, description="The tag that takes its place.")],
    ) -> TagJoin:
        """Make two tags one, in all notes and pages of this workspace at once."""
        return Tags(_book(current, kernel)).join(old, new, NoteBy())

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def note_tag_undo(
        current: CurrentUser,
        kernel: Kernel,
        join: Annotated[str, Field(max_length=20, description="Which one, as `notes` names it under `joins`.")],
    ) -> TagJoin:
        """Bring two tags back that were made one."""
        return Tags(_book(current, kernel)).undo(join)


__all__ = ["register_note_changes", "register_note_operations"]
