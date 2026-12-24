"""What a person's durable chat turn answers with: the reply, the recorded turn state and its tool activity."""

from typing import Literal

from pydantic import Field

from heinzel.modules.heinzel._session_models import RequestId, SessionId, SessionMessage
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


class UserTurnStop(BaseModel):
    """Whether the turn heard that it should end; its answer follows with what it has done."""

    session_id: SessionId = Field(description="The authenticated owner's durable agent session.")
    request_id: RequestId = Field(description="The accepted request whose answer should stop.")
    stopping: bool = Field(description="The turn is ending now; false when it had already ended.")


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
        default=None, ge=0, description="How long a running turn has been at it; absent for any other."
    )
    step: int = Field(
        default=0, ge=0, description="The number of the step a running turn is at; zero before its first."
    )
    doing: str = Field(default="", description="What that step does, in the operation's own words.")
    stopping: bool = Field(default=False, description="The person has stopped it and it is about to end.")


class UserToolActivity(BaseModel):
    """Owner-private, host-observed tool decisions without arguments or secrets."""

    session_id: SessionId = Field(description="The authenticated owner's durable agent session.")
    items: list[ToolActivity] = Field(
        max_length=100, description="Recent host-recorded tool events, with no arguments or credentials."
    )
