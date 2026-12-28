"""What the AI is given with the next question of a chat, in tokens: the answer of `chat-context` (ADR 0203).

Numbers and names only: no word of the talk stands in it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from datetime import datetime
from typing import Literal

from pydantic import Field

from heinzel.kernel import Billing
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.spec._model import BaseModel

Kind = Literal["talk", "work", "files", "tools", "connectors", "itself", "rules", "around", "memory", "reserve", "free"]
What = Literal[
    "yours",
    "its",
    "run",
    "summary",
    "tool-answers",
    "file",
    "hz-tools",
    "plugin",
    "mcp-server",
    "role",
    "job",
    "other-heinzels",
    "rules",
    "note",
    "around",
    "answer-form",
    "notes",
    "profile",
    "instructions",
]
Can = Literal[
    "see-notes",
    "change-role",
    "open-job",
    "plugin-settings",
    "connection-settings",
    "remove",
    "change-profile",
    "see-instructions",
]


class ContextItem(BaseModel):
    """One thing in a part."""

    what: What = Field(description="What it is; the app has the words.")
    id: str | None = Field(default=None, description="Of the message, job, file, plugin or server, where it has one.")
    name: str | None = Field(
        default=None,
        description="Its own name: of a file, a job, a plugin or an MCP server; an instruction file with its folder.",
    )
    seq: int | None = Field(default=None, description="Where the message stands in the chat, as its `seq` there.")
    tokens: int = Field(ge=0, description="About how many tokens it takes.")
    tools: int | None = Field(default=None, ge=0, description="How many tools this place has.")
    on_demand: bool = Field(default=False, description="The AI knows only its names and fetches the rest when needed.")
    waits: int | None = Field(
        default=None, ge=0, description="About how many tokens it would take once it is fetched; null when not known."
    )
    can: Can | None = Field(default=None, description="What the person can do with it; null is nothing.")
    ref: str | None = Field(default=None, description="What `context-text` takes to show it word for word.")


class ContextPart(BaseModel):
    """One part of what the AI can hold."""

    kind: Kind = Field(
        description="Which part. `work` is there only while it answers: what its tools gave back. `tools` are hz's, "
        "`connectors` everybody else's; `rules` is how it works and talks, `itself` its task, `around` what it senses."
    )
    tokens: int = Field(ge=0, description="About how many tokens.")
    items: list[ContextItem] = Field(
        default=[], description="The 20 largest, or all: the largest first, messages in their order."
    )
    more: int = Field(default=0, ge=0, description="How many smaller ones are not listed.")


class TalkLength(BaseModel):
    """One length the talk may get to before its older part is summed up."""

    kb: int = Field(ge=1, description="What `sum-up-at` takes.")
    tokens: int = Field(ge=0, description="About how many tokens of talk that is.")


class ChatContext(BaseModel):
    """How full the AI's memory is with this chat, and with what."""

    session_id: SessionId = Field(description="The Heinzel.")
    model: str | None = Field(description="The model that answered last; null before the first answer.")
    limit: int | None = Field(description="The most tokens the model can hold; null when nobody says it.")
    used: int = Field(ge=0, description="What the next question takes along; while it answers, what it has now.")
    measured: bool = Field(description="Whether `used` starts from the AI's own count of its last request.")
    counted: int | None = Field(description="That count.")
    counted_at: datetime | None = Field(description="When it was counted.")
    answering: bool = Field(description="Whether an answer is being written.")
    parts: list[ContextPart] = Field(
        description="Estimates. All but `reserve` and `free` add up to `used`; with those two it is `limit`."
    )
    on_demand: int = Field(ge=0, description="How many tools it can fetch when it needs them.")
    waiting: list[ContextItem] = Field(
        default=[], description="Where those are: they take no room until then. The 20 largest, largest first."
    )
    waiting_more: int = Field(default=0, ge=0, description="How many such places are not listed.")
    talk: int = Field(ge=0, description="What the talk takes of `talk_room`, in tokens.")
    talk_room: int = Field(ge=0, description="When the talk outgrows this, its older part is summed up.")
    questions_left: int | None = Field(description="About how many questions until then; null when nobody can tell.")
    next_billing: Billing | None = Field(
        default=None, description="Who pays for the next question: `plan` or `api`; null while nobody can tell."
    )
    next_usd: float | None = Field(description="What the next question costs without its answer; null on a plan.")
    next_usd_cold: float | None = Field(description="The same once the AI no longer has the talk in its cache.")
    cached_until: datetime | None = Field(
        description="Until when it has, also when that is over; null when nothing was in it."
    )
    summed_up_at: datetime | None = Field(description="When the older part was summed up last; null if never.")
    summed_up: int = Field(ge=0, description="How many messages the summary stands for.")
    summed_up_to: int = Field(
        default=0, ge=0, description="The `seq` of the last message of yours that was summed up; 0 while there is none."
    )
    can_sum_up: bool = Field(description="Whether there is an older part to sum up now.")
    sums_up_at: int | None = Field(default=None, description="The length chosen for this chat in kB; null: by itself.")
    lengths: list[TalkLength] = Field(default=[], description="What can be chosen that its model holds.")


class SummaryLine(BaseModel):
    """A line of the person's own that is kept with the summary."""

    id: str = Field(description="Its id, to take it out again.")
    text: str = Field(description="What they wrote.")


class ChatSummary(BaseModel):
    """What a Heinzel knows of the older part of its chat."""

    session_id: SessionId = Field(description="The Heinzel.")
    text: str = Field(description="The summary; empty while there is none.")
    messages: int = Field(ge=0, description="How many messages it stands for.")
    incomplete: bool = Field(description="Whether the oldest ones were too many and are in no summary.")
    at: datetime | None = Field(description="When it took the place of the older part.")
    since: str = Field(default="", description="The first day it covers, e.g. 2026-12-24; empty for an older one.")
    until: str = Field(default="", description="The last day it covers.")
    added: list[SummaryLine] = Field(description="What the person added, oldest first.")
