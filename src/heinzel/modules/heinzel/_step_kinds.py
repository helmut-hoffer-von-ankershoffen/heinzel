"""What kinds of steps an answer has, and how its pieces go to the page: words, and the steps behind them (ADR 0252).

Names, numbers and hz's own words only. What went into a step and what came back is read through `done-calls`, which is
for its person alone.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._call_id",
]

from typing import Annotated, Final, Literal

from pydantic import Field, JsonValue

from heinzel.modules.heinzel._call_id import call_id
from heinzel.services.core._user_features import users_feature_enabled
from heinzel.spec._model import BaseModel

FEATURE: Final = "heinzel_steps"
"""Whether a chat shows the steps of an answer, and the words its Heinzel says between them."""

SAID: Final = "interactive.said"
"""What stands in the journal for words said between two steps; they lie in a body like the answer's."""

type StepKind = Literal["command", "search", "page", "file-read", "file-written", "helper", "question", "tool"]
KINDS: Final[tuple[StepKind, ...]] = (
    "command",
    "search",
    "page",
    "file-read",
    "file-written",
    "helper",
    "question",
    "tool",
)
"""In the order in which a group names them."""
_BY_NAME: Final[dict[str, StepKind]] = {
    "run": "command",
    "web:search": "search",
    "web:fetch": "page",
    "web:read": "page",
    "file:read": "file-read",
    "file:make": "file-written",
    "picture:change": "file-written",
    "hz:helper": "helper",
    "access:ask": "question",
    "heinzel:change": "question",
    "skill:propose-draft": "question",
}
_SUGGESTS: Final = ":propose"
"""How the name of a tool ends that leaves a card."""
HELPERS_WEB: Final = "hz:web-"
"""How the record of a sub-Heinzel names the web tools."""

_DATA: Final = ("{", '["', "[{", "[]", "```json", "<")


def switched_on() -> bool:
    """Whether a chat shows steps here; off in an older hz whose files were replaced while it runs."""
    try:
        return users_feature_enabled(FEATURE)
    except KeyError:
        return False


def is_data(text: str) -> bool:
    """Whether what an AI wrote beside a call is no sentence but something for a program, such as arguments."""
    return text.lstrip().startswith(_DATA)


def kind_of(name: str, *, asks: bool = False) -> StepKind:
    """The kind of a step by the name in the record; `asks`: it waits for its person's yes."""
    name = f"web:{name.removeprefix(HELPERS_WEB)}" if name.startswith(HELPERS_WEB) else name
    if asks or name.endswith(_SUGGESTS):
        return "question"
    return _BY_NAME.get(name, "tool")


def of_this_call() -> dict[str, JsonValue]:
    """What a step leaves in the journal beside its own record says which call that was, where the model gave an id."""
    now = call_id().get("id")
    return {"call": now} if now else {}


class StepCount(BaseModel):
    """How many steps of one kind a group has."""

    kind: StepKind = Field(description="What kind of step.")
    count: int = Field(ge=1, description="How many.")


class AnswerPiece(BaseModel):
    """Words the Heinzel said on the way, and the steps it took after them; either may be missing."""

    said: str = Field(default="", description="The words, without keys; empty when it said nothing before these steps.")
    steps: list[StepCount] = Field(
        default_factory=list[StepCount], description="The steps by kind, in the order in which a group names them."
    )
    failed: int = Field(default=0, ge=0, description="How many of them did not work.")
    stopped: int = Field(default=0, ge=0, description="How many of them were stopped before they were done.")
    running: int = Field(default=0, ge=0, description="How many of them have no end yet.")
    first: int = Field(default=0, ge=0, description="The first of the steps, as `done-calls` numbers it; 0: none.")
    last: int = Field(default=0, ge=0, description="The last of them.")


class StepNow(BaseModel):
    """The step a running answer is at."""

    kind: StepKind = Field(description="What kind of step.")
    title: str = Field(description="What it does, in hz's words or its plugin's.")
    where: str = Field(default="", description="The site that is read; empty for anything else.")
    count: int = Field(default=1, ge=1, description="How many sub-Heinzels it waits for; 1 for anything else.")


class AnswerDid(BaseModel):
    """What a Heinzel said and did for one answer, in the order of the journal."""

    turn: str = Field(default="", description="The turn of that answer, as `done-calls` takes it.")
    language: Literal["English", "German"] = Field(description="The language hz speaks of it: its person's last one.")
    pieces: list[AnswerPiece] = Field(default_factory=list[AnswerPiece], description="The pieces, the oldest first.")
    now: StepNow | None = Field(
        default=None, description="The newest step that runs; absent between two steps and when the answer is there."
    )


Did = Annotated[
    AnswerDid | None,
    Field(
        description="What the Heinzel said and did on the way to this answer, or, on a message whose answer broke off, "
        "until then; absent for others and for agents.",
        exclude_if=lambda value: value is None,
    ),
]
"""That of a message (`SessionMessage.did`)."""

__all__ = [
    "FEATURE",
    "HELPERS_WEB",
    "KINDS",
    "SAID",
    "AnswerDid",
    "AnswerPiece",
    "Did",
    "StepCount",
    "StepKind",
    "StepNow",
    "is_data",
    "kind_of",
    "of_this_call",
    "switched_on",
]
