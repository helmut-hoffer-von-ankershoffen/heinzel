"""What is shown of outside agents: the list in Settings, and the question whether one may hear something (ADR 0247).

Words only, no effects.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Annotated

from pydantic import AwareDatetime, Field

from heinzel.spec._model import BaseModel
from heinzel.spec._private_data import DataKind

AgentKey = Annotated[
    str, Field(pattern=r"^(here|token):.{1,200}$", description="The agent, as `outside-agents` names it.")
]


class Decided(BaseModel):
    """The person's answer for one kind of their data."""

    kind: DataKind
    company: str
    yes: bool
    at: AwareDatetime


class SeenAgent(BaseModel):
    """When an agent called last."""

    name: str
    client: str = ""
    at: AwareDatetime


class LastSeen(BaseModel):
    """The last call of each agent."""

    agents: dict[str, SeenAgent] = Field(default_factory=dict[str, SeenAgent])


class OutsideAgent(BaseModel):
    """One agent that works with the Heinzels."""

    agent: str = Field(description="Its id here.")
    name: str = Field(description="What it calls itself, or the name of its token.")
    company: str | None = Field(
        default=None, description="The AI company behind it, as its program says; often unknown."
    )
    token: bool = Field(description="Whether it comes with a token; else it is a program on this computer.")
    last_used: AwareDatetime | None = Field(default=None, description="Its last call.")
    tasks: int = Field(description="How many tasks it gave in the last three months.")
    open: int = Field(description="How many of them are not done.")
    hears: list[DataKind] = Field(description="What of your data it may hear of in an answer.")
    away: bool = Field(description="Whether you took its access away.")


class OutsideAgentList(BaseModel):
    """The outside agents that work with your Heinzels."""

    on: bool = Field(description="Whether outside agents are let in at all; on at first.")
    tokens: bool = Field(default=False, description="Whether also those that come over HTTP with a token.")
    agents: list[OutsideAgent] = Field(description="Each agent that was here, with what it may hear.")


class HearsAsk(BaseModel):
    """Whether an outside agent may hear what a Heinzel read of the person's data."""

    agent: str = Field(description="What the agent is called.")
    company: str | None = Field(
        default=None, description="The AI company its program says it belongs to; null when hz knows none."
    )
    token: bool = Field(default=False, description="Whether a token proves its name; else it is only what it says.")
    kinds: list[DataKind] = Field(min_length=1, description="What the answers use.")
    task: str = Field(description="What it asked for.")
    answer: str = Field(description="The Heinzel's answer that waits; empty, as the task, for anyone but the person.")
    more: int = Field(default=0, description="How many more answers for this agent a yes lets out at once.")


__all__ = ["AgentKey", "Decided", "HearsAsk", "LastSeen", "OutsideAgent", "OutsideAgentList", "SeenAgent"]
