"""The profile of the person as the app and a card show it (ADR 0218). Records only, no effects.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from datetime import datetime
from typing import Final, Literal

from pydantic import ConfigDict, Field

from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.spec._model import BaseModel

PAGE: Final = "/profile"
"""Where the app shows it."""
NOT_HERE: Final = (
    "Your person's profile changes only where they say it themselves, in a chat with you, or on its page in the app"
)
"""What a Heinzel hears that would write it from anywhere else."""


class ProfileAsk(BaseModel):
    """What a Heinzel would write into the profile, for one press."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    before: str = Field(description="The whole text as it stands today; empty when there is none.")
    after: str = Field(description="The whole text as it would be after a yes, letter for letter.")
    saw: str = Field(default="", max_length=64, description="The version it was written over.")


class ProfileBeside(BaseModel):
    """A note with the name of the profile that is none, until its person has looked at it and saves it."""

    note: str = Field(description="The note.")
    text: str = Field(description="What it says.")
    version: str = Field(description="What a save must name to put a profile in its place.")


class ProfileView(BaseModel):
    """What you want of every Heinzel, as it stands now."""

    text: str = Field(description="The whole text in Markdown; empty when there is none.")
    letters: int = Field(description="How many letters it has.")
    most: int = Field(description="How many of them a Heinzel hears.")
    over: int = Field(description="How many letters too many it has; a Heinzel hears only what stands before them.")
    keys: bool = Field(description="Whether something that looks like a key was left out of what a Heinzel hears.")
    on: bool = Field(description="Whether the Heinzels go by it.")
    file: str = Field(description="Its file on this computer, also while there is none yet.")
    note: str = Field(description="The note it is, with its versions; empty while there is none.")
    workspace: str = Field(description="The workspace whose file counts.")
    version: str = Field(description="The text in a few letters; a save must name it.")
    at: datetime | None = Field(description="When it was written.")
    by: NoteBy = Field(description="Who wrote it.")
    undo: bool = Field(description="Whether its last change can be taken back here.")
    other: str = Field(description="The note with what another Mac wrote at the same time and does not count.")
    beside: ProfileBeside | None = Field(description="A note with its name that is no profile yet.")


class KnownLine(BaseModel):
    """What one Heinzel noted about you."""

    heinzel: str = Field(max_length=100, description="Whose page it stands on.")
    line: str = Field(min_length=1, max_length=4_000, description="The line, letter for letter as it stands there.")


class KnownLineView(KnownLine):
    """The same, for you to look at."""

    name: str = Field(description="What the Heinzel is called.")
    words: str = Field(description="The line without the mark of a list in front of it.")
    marked: bool = Field(description="Whether somebody else's words or private data may be on that page.")


class KnownLines(BaseModel):
    """What the Heinzels that live here noted about you, each on its own page."""

    lines: list[KnownLineView] = Field(description="The lines below “What I know about you”.")


type FileOf = Literal["claude-code", "codex"]
"""Another program with a file of what a person wants of it."""


class FoundFile(BaseModel):
    """A file in which you may have said the same to another program; hz has not opened it."""

    of: FileOf = Field(description="Whose it is.")
    file: str = Field(description="Where it is.")


class FoundFiles(BaseModel):
    """Those that are there."""

    files: list[FoundFile] = Field(description="The files; none has been read.")


class TakenFile(FoundFile):
    """One of them, read once and kept nowhere."""

    text: str = Field(description="What it says.")
    others: list[str] = Field(description="The files it names with an @, which were not read.")


__all__ = [
    "NOT_HERE",
    "PAGE",
    "FileOf",
    "FoundFile",
    "FoundFiles",
    "KnownLine",
    "KnownLineView",
    "KnownLines",
    "ProfileAsk",
    "ProfileBeside",
    "ProfileView",
    "TakenFile",
]
