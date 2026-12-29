"""What a person's durable chat turn answers with: the reply, the recorded turn state and its tool activity."""

from typing import Literal

from pydantic import Field

from heinzel.modules.heinzel._session_models import RequestId, SessionId, SessionMessage
from heinzel.modules.heinzel._step_kinds import AnswerDid
from heinzel.modules.heinzel._turn_activity import ToolActivity
from heinzel.spec._model import BaseModel


class UserChatAnswer(BaseModel):
    """A persisted answer for exactly the accepted request; not a schedule or approval."""

    session_id: SessionId = Field(description="The authenticated owner's durable agent session.")
    request_id: RequestId = Field(description="The accepted message request answered by this turn.")
    message: SessionMessage = Field(description="The persisted assistant reply for this exact request.")


class UserTurnResolution(BaseModel):
    """The exact stopped turn was explicitly set aside, not replayed or undone."""

    session_id: SessionId = Field(description="The authenticated owner's durable agent session.")
    request_id: RequestId = Field(description="The stopped request explicitly set aside by its owner.")
    status: Literal["abandoned"] = Field(
        default="abandoned", description="The turn was set aside without replaying or undoing possible effects."
    )


class UserTurnState(BaseModel):
    """The recorded state of one owner-bound turn; unresolved may still be running."""

    session_id: SessionId = Field(description="The authenticated owner's durable agent session.")
    request_id: RequestId = Field(description="The accepted request whose journal state was inspected.")
    status: Literal["pending", "unresolved", "abandoned", "completed"] = Field(
        description="Recorded request state; an unresolved turn may still be running."
    )
    running: bool = Field(
        default=False, description="An unresolved turn still holds the conversation: its answer may yet come."
    )
    tools: int = Field(
        default=0, ge=0, description="How many tools beyond plain reads this turn had asked for; none is undone."
    )
    turn_id: str | None = Field(
        default=None, description="The running turn, to read its steps by; absent for any other."
    )
    seconds: int | None = Field(
        default=None,
        ge=0,
        description="How long a running turn has been at it, or the run this message waits for; absent for others.",
    )
    step: int = Field(
        default=0, ge=0, description="The number of the step a running turn is at; zero before its first."
    )
    doing: str = Field(default="", description="What that step does, in the operation's own words.")
    doing_kind: str = Field(
        default="",
        description="Which picture stands for it: think, read, search, write, work, wait or helpers; empty at rest.",
    )
    stopping: bool = Field(default=False, description="The person has stopped it and it is about to end.")
    did: AnswerDid | None = Field(
        default=None, description="What a running turn has said and done so far, and the step it is at; absent else."
    )
    waits_for: str | None = Field(
        default=None,
        description="A run of the Heinzel's own that has to end before this message is answered: the request id that "
        "stop-chat-turn takes for it. Absent when no run is in its way.",
    )
    goes_on: int | None = Field(
        default=None,
        ge=1,
        description="hz was cut off in this turn while it had only looked: asked for its answer again, it goes on, for "
        "the time named here. Absent when the person has to decide.",
    )
    why: str = Field(default="", description="Why it got no answer, as long as hz still knows; empty otherwise.")


class UserToolActivity(BaseModel):
    """Owner-private, host-observed tool decisions without arguments or secrets."""

    session_id: SessionId = Field(description="The authenticated owner's durable agent session.")
    items: list[ToolActivity] = Field(
        max_length=100, description="Recent host-recorded tool events, with no arguments or credentials."
    )
