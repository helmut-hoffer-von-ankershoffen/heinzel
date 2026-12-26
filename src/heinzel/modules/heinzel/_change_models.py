"""What changed about a Heinzel: who did it, why, before and after, and what an Undo would take back (ADR 0194).

Records only, no effects. A file of its own, which no published hz has loaded (ADR 0180).
"""

from dataclasses import dataclass
from typing import Final, Literal

from pydantic import AwareDatetime, Field

from heinzel.modules.heinzel._session_models import SessionId
from heinzel.spec._model import BaseModel

MAX_WHY: Final = 600

What = Literal["role", "name", "look", "title", "task", "when", "tell", "thinking", "today", "state"]


@dataclass(frozen=True, slots=True)
class Author:
    """Who changes something, as it stands in the record of it; without anything said, the person."""

    by: Literal["person", "heinzel"] = "person"
    why: str = ""
    """One sentence of whoever changed it; never one that a stranger may have written."""
    turn: str | None = None
    """The turn of the chat it happened in."""
    asked: bool = False
    """The Heinzel wrote it, and the person pressed Yes on its card."""
    after_reading: bool = False
    """The Heinzel had read or heard private data or something from outside when it wrote it."""
    undoes: tuple[str, ...] = ()
    """The changes this one takes back."""
    birth: bool = False
    """It came with the Heinzel, so it changed nothing."""


THE_PERSON: Final = Author()


class ChangePart(BaseModel):
    """One thing that is different."""

    what: What = Field(description="What it is.")
    was: str = Field(description="Before, in full; empty when there was nothing.")
    now: str = Field(description="After, in full; empty when there is nothing.")


class ChangeRef(BaseModel):
    """Another change, in one line."""

    change_id: str = Field(description="That change.")
    line: str = Field(description="What it changed.")


class UndoOffer(BaseModel):
    """What one press on Undo would do."""

    also: list[ChangeRef] = Field(
        default_factory=list[ChangeRef],
        description="Later changes of the same thing that go too, newest first; the press must name exactly these.",
    )
    result: list[ChangePart] = Field(
        default_factory=list[ChangePart],
        description="What will be different then: as it is today, and as it will be. Empty when a job comes or goes.",
    )


class HeinzelChange(BaseModel):
    """One change of what a Heinzel is there for, its name, its look or one of its jobs."""

    change_id: str = Field(pattern=r"^change-[0-9]{1,12}$", description="This change.")
    at: AwareDatetime = Field(description="When it happened.")
    by: Literal["person", "heinzel"] = Field(description="Who did it.")
    asked: bool = Field(default=False, description="Whether the person said yes to it on a card.")
    after_reading: bool = Field(
        default=False,
        description="Whether the Heinzel had read or heard private data or something from outside when it wrote this: "
        "a mail, a page or a tool's answer may hold a stranger's words.",
    )
    why: str = Field(default="", description="Why, in the Heinzel's own words; empty when nobody said.")
    turn_id: str | None = Field(default=None, description="The turn of its chat in which it happened.")
    kind: Literal["changed", "made", "removed"] = Field(description="Whether a job came or went, or was changed.")
    job_id: str | None = Field(default=None, description="The job; null for the Heinzel itself.")
    title: str = Field(default="", description="The job's name then.")
    line: str = Field(description="What changed, in one line.")
    parts: list[ChangePart] = Field(default_factory=list[ChangePart], description="Each thing, before and after.")
    undoes: list[str] = Field(default_factory=list[str], description="The changes this one took back.")
    undone: bool = Field(default=False, description="Whether it was taken back.")
    undo: UndoOffer | None = Field(default=None, description="What Undo would do; null when there is none.")
    no_undo: str = Field(default="", description="Why there is no Undo, when that is not plain.")


class HeinzelChanges(BaseModel):
    """What changed about a Heinzel, the newest first. What it may use is not among it, and no Undo gives that back."""

    session_id: SessionId = Field(description="The Heinzel.")
    changes: list[HeinzelChange] = Field(default_factory=list[HeinzelChange], description="Each change.")
    more: bool = Field(default=False, description="Whether there are older ones.")
