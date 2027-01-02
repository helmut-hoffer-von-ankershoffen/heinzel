"""What the Heinzels of one person write to each other: a message, whom it reached, and what it goes back to (ADR 0217).

Records only, no effects. A message has an id of its own that no other workspace gives again, so it can be carried to
one and be known there when it comes twice.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from datetime import timedelta
from typing import Final, Literal, Self

from pydantic import AwareDatetime, ConfigDict, Field, model_validator

from heinzel.modules.heinzel._session_models import RequestId, SessionId
from heinzel.spec._model import BaseModel
from heinzel.spec._private_data import DataKind

MAX_TEXT: Final = 1000
"""A few sentences."""
MAX_NEWS: Final = 2000
"""hz's own news may hold the last lines of something that has ended."""
STEPS: Final = 6
"""How many messages follow one another before the person has to say something."""
WAKINGS: Final = 20
"""How often a Heinzel is woken on one day of the workspace's clock, but for what the person has just asked for."""
A_TURN: Final = 10
"""How many messages one turn writes at most."""
WAIT: Final = timedelta(seconds=40)
"""How long one answer in a chat waits for the others, all its messages together."""

TOGETHER: Final = timedelta(minutes=10)
"""How long news of notes is collected before it wakes its reader; a message to it brings the news along at once."""

Kind = Literal["message", "update", "ended"]
"""Two are hz's own lines, and nobody waits for an answer. `update`: a note with a tag this Heinzel follows is different
now. `ended`: something it started and did not wait for has come to its end; that wakes it at once."""
State = Literal["sent", "arrived", "read", "not-delivered-yet", "not-delivered"]
"""`sent`: written down here, on its way to another workspace. `arrived`: it is where its reader lives. `read`: a turn
of its reader has it. `not-delivered-yet`: the other workspace is not there now; it goes later, once. `not-delivered`:
it was turned away for good, or nobody was there for too long."""


class Address(BaseModel):
    """One Heinzel, wherever it lives."""

    model_config = ConfigDict(frozen=True)

    heinzel: SessionId = Field(description="The Heinzel.")
    name: str = Field(default="", description="What it was called when this was written.")
    workspace: str = Field(
        default="", max_length=128, description="The workspace it lives in; empty: the one this record stands in."
    )
    workspace_name: str = Field(default="", max_length=80, description="What the person calls that workspace.")

    @property
    def here(self) -> bool:
        """Whether it lives in this workspace."""
        return not self.workspace

    @property
    def place(self) -> tuple[str, str]:
        """What makes it this one and no other: names change."""
        return self.workspace, self.heinzel


class Mark(BaseModel):
    """What a text was written after: private data, which an AI has seen. The text may repeat it."""

    model_config = ConfigDict(frozen=True)

    kinds: list[DataKind] = Field(
        default_factory=list[DataKind], description="What had been read; empty when hz can't tell the kinds."
    )
    company: str | None = Field(
        default=None,
        description="The company whose AI has seen that data. A Heinzel whose AI is another one's does not get the "
        "text. Null when hz can't tell; then none gets it.",
    )
    connector: bool = Field(
        default=False,
        exclude_if=lambda value: not value,  # an hz from before trusts no message whose mark has a word it doesn't know
        description="Whether a connector of your Claude account answered some of it: then no other server hears the "
        "words without a press of yours.",
    )


class MessageChain(BaseModel):
    """What a message goes back to: hz counts it, and no text can say it."""

    model_config = ConfigDict(frozen=True)

    chain_id: RequestId = Field(description="The first message of it.")
    step: int = Field(ge=1, description="How many messages led to this one, itself included.")
    own_word: bool = Field(
        description="Whether it began with what the person wrote themselves, in a chat; not with a job's run."
    )
    outside: bool = Field(
        description="Whether a turn on the way had read or heard anything from outside: private data, a page, a "
        "plugin, a found server, a text passed on. Then a stranger's words may be in it."
    )

    @property
    def clean(self) -> bool:
        """Whether a Heinzel may change its own times and words at once because of it, with Undo."""
        return self.own_word and not self.outside


class Reached(BaseModel):
    """How far a message has come with one of those it is for."""

    to: Address = Field(description="For whom.")
    state: State = Field(description="How far it has come. None of them says that anybody agrees.")
    at: AwareDatetime = Field(description="Since when.")
    why: str = Field(default="", description="In plain words why it waits, or why no answer came; empty otherwise.")
    over: bool = Field(default=False, description="Whether its reader's turn is over, so nothing more comes of it now.")


class HeinzelMessage(BaseModel):
    """One message: from whom, for whom, and a few sentences."""

    message_id: RequestId = Field(description="This message, in every workspace.")
    kind: Kind = Field(default="message", description="A message, or news of hz's own.")
    by: Address | None = Field(description="Who wrote it, or changed the note; null: the person.")
    to: list[Address] = Field(description="For whom; in a topic: those who followed it then, maybe nobody.")
    topics: list[str] = Field(
        default_factory=list[str],
        description="The topics a message was written into, without #; of news of a note: its tags that the reader "
        "follows. Empty for a message to somebody.",
    )
    text: str = Field(description="What it says; empty when its words are lost.")
    at: AwareDatetime = Field(description="When it was written.")
    answers: RequestId | None = Field(default=None, description="The message it answers.")
    deadline: AwareDatetime | None = Field(
        default=None, description="Latest time to start work on this message. Empty for an ordinary message."
    )
    waits: bool = Field(default=False, description="Whether its writer waits for the answer right now.")
    answer_in: str = Field(
        default="", description="The topic its answers belong in, without #; empty: they go to its writer."
    )
    chain: MessageChain = Field(description="What it goes back to.")
    mark: Mark | None = Field(default=None, description="The private data its words may repeat; null: none.")
    written_in: str = Field(
        default="", max_length=128, description="The workspace it was written in; empty: the one this record stands in."
    )
    turn: str | None = Field(default=None, description="The turn that wrote it, to show it with that answer.")
    reached: list[Reached] = Field(default_factory=list[Reached], description="How far it has come, for each reader.")

    @model_validator(mode="after")
    def _says_something(self) -> Self:
        if not self.to and not self.topics:
            msg = "It is for somebody, or for a topic"
            raise ValueError(msg)
        most = MAX_TEXT if self.kind == "message" else MAX_NEWS
        if len(self.text) > most:
            msg = f"It has {most} characters at most"
            raise ValueError(msg)
        return self

    def reach(self, place: tuple[str, str]) -> Reached | None:
        """How far it has come with one of its readers."""
        return next((each for each in self.reached if each.to.place == place), None)


class HeinzelMessages(BaseModel):
    """What the Heinzels wrote to each other, word for word."""

    messages: list[HeinzelMessage] = Field(description="The messages, oldest first.")
    more: bool = Field(default=False, description="Whether there are older ones in this time than those shown.")
    zone: str = Field(description="The time zone of the workspace, e.g. Europe/Berlin.")


__all__ = [
    "A_TURN",
    "MAX_NEWS",
    "MAX_TEXT",
    "STEPS",
    "TOGETHER",
    "WAIT",
    "WAKINGS",
    "Address",
    "HeinzelMessage",
    "HeinzelMessages",
    "Kind",
    "Mark",
    "MessageChain",
    "Reached",
    "State",
]
