"""What `answer-context` and `context-text` answer: what an AI had before it, and one thing of it word for word.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from datetime import datetime
from typing import Literal

from pydantic import Field

from heinzel.modules.heinzel._context_models import Can, ContextItem, ContextPart, What
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.spec._model import BaseModel

Kept = Literal["exact", "words", "today", "expired", "no"]


class ContextField(BaseModel):
    """One argument of a tool, or one thing in data."""

    name: str = Field(description="Its name; empty for one of a list.")
    kind: str = Field(default="", description="What may stand there, for the argument of a tool.")
    needed: bool = Field(default=False, description="Whether a call can't do without it.")
    text: str = Field(description="What it means, or what stands there.")


class ContextEntry(BaseModel):
    """One of the things a place holds, such as a tool; it is read by itself."""

    ref: str = Field(description="What `context-text` takes to show it.")
    name: str = Field(description="What it is called; empty for a note that is gone.")
    text: str = Field(description="What it is for, in one line.")


class ContextText(BaseModel):
    """One thing of what an AI has before it, word for word; keys and sign-ins are taken out."""

    ref: str = Field(description="Which one.")
    what: What | Literal["tool"] = Field(description="What it is; the app has the words.")
    name: str | None = Field(default=None, description="Its own name, where it has one.")
    place: str | None = Field(
        default=None, description="Of a tool the place it belongs to, of a file its kind, of instructions their folder."
    )
    text: str = Field(description="The words, to read.")
    form: Literal["plain", "markdown"] = Field(default="plain", description="How the words are written.")
    raw: str = Field(default="", description="Letter for letter as the AI gets it, where that looks different.")
    fields: list[ContextField] = Field(default=[], description="The arguments of a tool, or what stands in data.")
    entries: list[ContextEntry] = Field(default=[], description="What is in it, each to read by itself.")
    kept: Kept = Field(
        description="`exact`: these are the words it got. `words`: what it is made of, though the AI may have had only "
        "a part or a little more around it. `today`: as it is now, for hz has no copy from then. `expired`: it is "
        "gone. `no`: hz has not kept it."
    )
    letters: int = Field(ge=0, description="How long it is for the AI.")
    tokens: int | None = Field(default=None, ge=0, description="About how many tokens; null when nobody can tell yet.")
    at: datetime | None = Field(default=None, description="When it was said, sensed, given or made.")
    on_demand: bool = Field(default=False, description="The AI knows only its name and fetches it when needed.")
    hidden: bool = Field(default=False, description="Whether hz has taken out what looks like a key.")
    whole: bool = Field(default=True, description="Whether that is all of it.")
    id: str | None = Field(default=None, description="Of the message, file or note.")
    seq: int | None = Field(default=None, description="Where the message stands in the chat, as its `seq` there.")
    can: Can | None = Field(default=None, description="What the person can do with it; null is nothing.")


class AnswerContext(BaseModel):
    """What the AI had before it when it gave one answer."""

    session_id: SessionId = Field(description="The Heinzel.")
    turn_id: str = Field(description="The turn of that answer.")
    recorded: bool = Field(description="Whether hz has kept it; an answer from before hz did has nothing here.")
    at: datetime | None = Field(default=None, description="When the AI was last asked for this answer.")
    model: str | None = Field(default=None, description="The exact name of the model.")
    tokens: int | None = Field(default=None, ge=0, description="What it read in that request, as it counted itself.")
    parts: list[ContextPart] = Field(default=[], description="What that was, largest first; estimates.")
    waiting: list[ContextItem] = Field(default=[], description="The places it only knew by name.")


__all__ = ["AnswerContext", "ContextEntry", "ContextField", "ContextText", "Kept"]
