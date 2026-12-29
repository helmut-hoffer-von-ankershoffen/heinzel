"""How far a note holds, and what it is made from.

A file of its own, which no published hz has loaded (ADR 0180): `_note_models` of an older hz, still
in memory after an update, lacks these.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_models",
]

from typing import Final, Literal

from pydantic import AwareDatetime, ConfigDict, Field

from heinzel.modules.heinzel._note_models import NoteLink  # noqa: TC001 - pydantic reads it, late: it takes `NoteStanding` from here
from heinzel.spec._model import BaseModel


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
