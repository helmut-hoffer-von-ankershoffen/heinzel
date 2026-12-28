"""A note: one Markdown file that Heinzels and their person write, linked to other notes (ADR 0218).

Records only, no effects. What the app gets of notes is written down here, so its answer has one shape.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Final, Literal

from pydantic import AwareDatetime, ConfigDict, Field

from heinzel.spec._model import BaseModel

MAX_TEXT: Final = 40_000
"""The most characters of a note's text: about fifteen printed pages."""
MAX_TITLE: Final = 100
MAX_TAGS: Final = 8
MAX_VERSIONS: Final = 100
"""So many versions of a note are kept; the oldest go first, and the first one of all stays."""
PAGE: Final = "/heinzel/note/"
"""Where the app shows one note."""
YOU: Final = "you"
"""How a person's own hand is called in a list of names."""

NoteId = Annotated[str, Field(pattern=r"^n-[0-9a-z]{10}$", description="The note, as `notes` names it.")]


class NoteMark(BaseModel):
    """What a note was written after: its text may repeat it (ADR 0193)."""

    model_config = ConfigDict(frozen=True)

    private: list[str] = Field(
        default_factory=list,
        description="The kinds of your data whoever wrote it had read, such as mail; `heard` if it only heard of some.",
    )
    strangers: bool = Field(default=False, description="Whether it may hold words of somebody else, such as a page's.")

    def __bool__(self) -> bool:
        """Whether it says anything."""
        return bool(self.private) or self.strangers

    def with_(self, other: "NoteMark") -> "NoteMark":
        """Both together: such data does not leave a text because somebody changed a word of it."""
        return NoteMark(private=sorted({*self.private, *other.private}), strangers=self.strangers or other.strangers)


NO_MARK: Final = NoteMark()


class NoteBy(BaseModel):
    """Who wrote a version, and where."""

    model_config = ConfigDict(frozen=True)

    heinzel: str | None = Field(default=None, description="The Heinzel that wrote it; null for you and for hz.")
    name: str = Field(default="", description="What it was called then; `hz` for hz itself, empty for you.")
    turn: str = Field(default="", description="The answer in its chat it was written in; empty when there is none.")
    through: list[str] = Field(
        default_factory=list,
        description="The Heinzels that passed on that you want this noted, one after the other; empty when you said it "
        "to the writer yourself.",
    )


HZ: Final = NoteBy(name="hz")
"""hz itself, which writes what it knows of a Heinzel on its page."""


class Standing(BaseModel):
    """What the head of a note says about how far it holds, as the index keeps it."""

    model_config = ConfigDict(frozen=True)

    description: str = ""
    status: str = ""
    """Empty as long as it is `stable`."""
    stale_after: str = ""
    superseded_by: str = ""
    version: int = 0

    @property
    def current(self) -> bool:
        """Whether it counts as what holds now: neither retired nor in a state nobody knows."""
        return self.status in {"", "draft"}


STANDS: Final = Standing()
"""A note whose head says nothing about it."""


class NoteRow(BaseModel):
    """A note in a list."""

    note: NoteId
    kind: str = Field(default="Note", description="What it is: `Note`, or `Heinzel` for the page of a Heinzel.")
    heinzel: str | None = Field(description="The Heinzel whose page it is; null for any other note.")
    title: str = Field(description="Its title, which is also the name of its file.")
    workspace: str = Field(description="The workspace that writes it.")
    mine: bool = Field(description="Whether it is written here; a copy from another workspace is only read here.")
    file: str = Field(description="Its file, from the folder of the notes on: `larch/Nele.md`.")
    begins: str = Field(description="How its text begins, in one line without Markdown.")
    tags: list[str] = Field(description="Its tags, without `#`.")
    by: NoteBy = Field(description="Who wrote it last.")
    at: AwareDatetime = Field(description="When it was written last.")
    links: int = Field(ge=0, description="How many notes it links to and is linked from.")
    mark: NoteMark = Field(description="What it may repeat.")
    away: AwareDatetime | None = Field(default=None, description="Since when it is in the trash; null while it stands.")


class NoteTag(BaseModel):
    """A tag, and who uses it."""

    tag: str = Field(description="The tag, without `#`.")
    notes: int = Field(ge=0, description="How many notes have it.")
    by: list[str] = Field(description="The names of the Heinzels that wrote those last; `you` for yourself.")


class TagJoin(BaseModel):
    """Two tags that became one."""

    join: str = Field(description="Its id, for Undo.")
    old: str = Field(description="The tag that is gone.")
    new: str = Field(description="The tag that stands in its place.")
    at: AwareDatetime = Field(description="When it was done.")
    by: NoteBy = Field(description="Who did it.")
    notes: list[str] = Field(description="The notes that had the old one and not the new one.")
    both: list[str] = Field(description="The notes that had both.")
    followers: list[str] = Field(description="The Heinzels that followed the old one; they follow the new one now.")
    undone: bool = Field(default=False, description="Whether it was taken back.")


class NotePlace(BaseModel):
    """A workspace there are notes of."""

    workspace: str = Field(description="What it is called, and its folder.")
    notes: int = Field(ge=0, description="How many of the notes are its own.")


class NoteList(BaseModel):
    """Notes, the best match or the newest first."""

    folder: str = Field(description="Where the notes are on this computer; it opens in any editor for Markdown.")
    workspace: str = Field(description="The folder in it that is written here.")
    kept: int = Field(ge=0, description="How many notes there are in all, without the trash.")
    found: int = Field(ge=0, description="How many fit what was asked.")
    notes: list[NoteRow] = Field(description="Those from `offset` on, `limit` at most.")
    tags: list[NoteTag] = Field(description="The tags there are, the most used first.")
    workspaces: list[NotePlace] = Field(description="The workspaces there are notes of.")
    unread: list[str] = Field(description="Files that can't be read as a note, by their path in the folder.")
    called_as_lists: list[str] = Field(
        description="Files a person wrote as `index.md` or `log.md`, the names of lists: they count as no notes."
    )
    joins: list[TagJoin] = Field(description="Tags that were made one, the newest first; each can be taken back.")


class NoteLink(BaseModel):
    """A link between two notes, seen from one of them."""

    title: str = Field(description="The other note's title; for one that is not written yet, the title in the link.")
    note: NoteId | None = Field(description="The other note; null when there is none.")
    deleted: AwareDatetime | None = Field(default=None, description="Since when the other one is in the trash.")
    workspace: str = Field(default="", description="Its workspace.")
    around: str = Field(default="", description="The line the link stands in, without Markdown.")


class NoteSource(BaseModel):
    """What a note is made from."""

    resource: str = Field(description="Its address, its file, or words for what can't be opened.")
    id: str = Field(default="", description="How a footnote in the text names it.")
    title: str = Field(default="", description="What it is called.")
    author: str = Field(default="", description="Who made it.")
    last_modified: str = Field(default="", description="When it changed last, as it was written down.")


class NoteCheck(BaseModel):
    """Somebody confirmed a note."""

    by: str = Field(description="Who, as the head of the file has it.")
    person: bool = Field(description="Whether that is a person.")
    at: AwareDatetime = Field(description="When.")
    current: bool = Field(description="Whether the text is still the one they confirmed.")


class NoteStanding(BaseModel):
    """How far a note holds, by what the head of its file says."""

    status: str = Field(description="`stable`, `draft`, `deprecated`, or a word hz does not know.")
    fresh: Literal["", "fresh", "stale", "unclear"] = Field(
        description="Whether it is to be looked at again: `stale` since that day, `unclear` if the day can't be read."
    )
    stale_after: str = Field(description="From when on somebody shall look at it again; empty if nobody said.")
    instead: "NoteLink | None" = Field(description="The note that takes its place.")
    tier: Literal["unverified", "machine-confirmed", "human-reviewed"] = Field(
        description="How far the text was confirmed as it is now."
    )
    checks: list[NoteCheck] = Field(description="Who confirmed it, the newest first.")
    sources: list[NoteSource] = Field(description="What it is made from.")


class NoteSection(BaseModel):
    """A part of the page of a Heinzel."""

    heading: str = Field(description="What stands above it.")
    text: str = Field(description="What stands below it, in Markdown.")
    by_hz: bool = Field(description="hz writes it from its own records, so nobody else changes it here.")


class NoteVersion(BaseModel):
    """One version of a note, without its text."""

    number: int = Field(ge=1, description="Its number; the first one is 1.")
    title: str = Field(description="The title in this version.")
    by: NoteBy = Field(description="Who wrote it.")
    at: AwareDatetime = Field(description="When it was written.")
    undoes: int | None = Field(default=None, description="The version it took back, if it is an Undo.")
    mark: NoteMark = Field(default_factory=NoteMark, description="What it may repeat.")


class Note(BaseModel):
    """One note, with its links both ways."""

    row: NoteRow = Field(description="What a list says of it.")
    version: str = Field(description="What the text is now, in a word: `note-save` wants it back.")
    text: str = Field(description="Its text in Markdown, without the head of the file.")
    head: dict[str, str] = Field(description="What else stands in the head of its file, each as text.")
    standing: NoteStanding = Field(description="How far it holds, and what it is made from.")
    links_to: list[NoteLink] = Field(description="The notes it links to, in the order of the text.")
    linked_from: list[NoteLink] = Field(description="The notes that link to it, the newest first.")
    versions: list[NoteVersion] = Field(description="Its versions, the newest first; none for a copy.")
    sections: list[NoteSection] = Field(description="The page of a Heinzel in its parts; empty for any other note.")
    can_undo: bool = Field(description="Whether Undo has something to take back.")
    shown: int | None = Field(default=None, description="Which older version `text` is; null for the note as it is.")


class NoteNode(BaseModel):
    """A note in the graph, or one that is only linked to."""

    id: str = Field(description="The note's id, or `missing:` with the title of one that nobody has written yet.")
    title: str = Field(description="Its title.")
    kind: str = Field(default="Note", description="What it is: `Note`, or `Heinzel`.")
    missing: bool = Field(default=False, description="Whether nobody has written it yet.")
    workspace: str = Field(default="", description="Its workspace; empty for a missing one.")
    tags: list[str] = Field(default_factory=list, description="Its tags, without `#`.")
    links: int = Field(ge=0, description="How many lines of the graph end at it.")
    steps: int | None = Field(default=None, description="How many links away from the note in the middle, if any.")


class NoteEdge(BaseModel):
    """A link in the graph; several of the same two notes in one direction are one."""

    source: str = Field(description="The `id` of the note the link stands in.")
    target: str = Field(description="The `id` of the note it leads to.")


class NoteGraph(BaseModel):
    """Notes and their links, for a picture."""

    nodes: list[NoteNode] = Field(description="The notes, and those that are only linked to.")
    edges: list[NoteEdge] = Field(description="Only links whose two ends are both in `nodes`.")
    kept: int = Field(ge=0, description="How many notes there are in all.")
    left_out: int = Field(ge=0, description="How many notes had no room here: those with the fewest links.")


Did = Literal["made", "changed", "renamed", "undone", "away", "back", "nothing"]


@dataclass(frozen=True, slots=True)
class Written:
    """What one writing did."""

    note: str
    title: str
    file: str
    did: Did
    missing: tuple[str, ...] = ()
    """The titles it links to that nobody has written yet."""
    new_tags: tuple[str, ...] = ()
    """Its tags that no note had before."""
    news: str = ""
    """What is new in it, in one line; empty when nothing is but its form."""
    tags: frozenset[str] = frozenset()
    """Its tags before and after."""
    marked: bool = False
    mended: int = 0
    """In how many other notes a link has the new title now."""


@dataclass(frozen=True, slots=True)
class Whose:
    """Who writes, for the head of the file and the version."""

    by: NoteBy
    mark: NoteMark = NO_MARK
    at: datetime | None = None
