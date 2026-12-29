"""What a chat's journal keeps of the last request to its AI: how long each part was and what the AI counted (ADR 0203).

Lengths, counts and the names of the places tools come from; nothing of what was said.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Final, Protocol, cast
from weakref import WeakValueDictionary

from pydantic import Field, ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.modules.heinzel._context_had import Heard
    from heinzel.modules.heinzel._session_crud import SessionCrud

CONTEXT: Final = "interactive.context"
"""The event that keeps the last measure of a turn; older versions pass over it."""
CLAUDE_WINDOW: Final = 200_000
"""What every model of a Claude plan holds."""
OWN: Final = "hz"
"""The place of hz's own tools."""


class Place(BaseModel):
    """Where tools come from, and how long what the AI reads of them is."""

    name: str = Field(description="The server's or plugin's name; `hz` for hz's own.")
    tools: int = Field(ge=0)
    length: int = Field(ge=0, description="0: the AI only hears that it is there.")
    waits: int | None = Field(default=None, ge=0, description="How long its tools are once fetched; None: not known.")


class Measured(BaseModel):
    """One request: what the AI counted, and how long its parts were."""

    at: datetime
    model: str | None
    limit: int | None
    access: str | None = Field(default=None, description="The way to the AI, `claude-code` or a plugin's.")
    asked: str | None = Field(default=None, description="The model chosen of a plugin's, by the name it is offered by.")
    tokens: int = Field(ge=0, description="All it was given to read, whatever a cache held of it.")
    cached: bool = Field(description="Whether anything of it is in the AI's cache now.")
    rules: int = Field(ge=0)
    talk: int = Field(ge=0, description="The conversation with all that is said around it.")
    work: int = Field(ge=0, description="What the answer has done so far, its calls and what came back.")
    files: dict[str, int] = Field(default_factory=dict, description="What of that is in which file.")
    places: list[Place]
    rate: float = Field(ge=0, description="How many tokens one letter was in the turn's first request.")

    @property
    def worked(self) -> int:
        """How many of the tokens are what the answer has done so far: all that the rest doesn't account for."""
        rest = self.rules + self.talk + sum(place.length for place in self.places)
        return max(0, self.tokens - round(rest * self.rate)) if self.work else 0


def goes_along_for(*, claude_plan: bool) -> timedelta:
    """How long after an answer the files of the talk go along again: a little shorter than a company holds them.

    It holds them an hour on a Claude plan, else five minutes. Which AI answered before makes no difference.
    """
    return timedelta(minutes=55) if claude_plan else timedelta(minutes=4, seconds=30)


def files_again(earlier: Sequence[SessionEvent], asked: datetime, stored: timedelta) -> list[list[str]]:
    """The files of the messages before a question, the oldest first, that go along with it again.

    `earlier`: the messages and answers up to then; `asked`: when it came. Each pause after an answer counts: after one
    longer than `stored` no company holds what stands before it any more.
    """
    found, later = list[list[str]](), asked
    for event in reversed([each for each in earlier if each.kind in {"message.accepted", "message.replied"}]):
        if event.kind == "message.replied" and later - event.ts > stored:
            break
        later = event.ts
        if files := cast("list[str]", event.data.get("things", [])):
            found.insert(0, files)
    return found


class Answering(Protocol):
    """An answer that is being written."""

    last: Measured | None
    heard: "Heard | None"
    """Which messages its talk is made of, once the turn has said so."""


ANSWERING: Final[WeakValueDictionary[str, Answering]] = WeakValueDictionary()
"""The chats that are answering in this process; each goes with its turn."""


def last_kept(crud: "SessionCrud", session: str, events: list[SessionEvent]) -> Measured | None:
    """The newest measure of this chat that can still be read."""
    for event in reversed(events):
        if event.kind == CONTEXT:
            with contextlib.suppress(HeinzelError, OSError, ValidationError):
                return Measured.model_validate(crud.read_body(session, event))
    return None
