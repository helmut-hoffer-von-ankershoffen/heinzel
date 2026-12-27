"""What a chat session is made of: its context, its messages, the actions the agent proposed, and its costs."""

from datetime import datetime
from typing import Annotated, ClassVar, Literal

from pydantic import Field, JsonValue, StringConstraints

from heinzel import ModuleSettings
from heinzel.kernel import Billing, Effort
from heinzel.modules.system.runner.chat._action_value import ActionValue
from heinzel.modules.system.runner.chat._answered import FirstAnswer
from heinzel.modules.system.runner.chat._letter import Letter
from heinzel.modules.system.runner.chat._second_look import ActionLook
from heinzel.modules.system.runner.chat._words import Cleared
from heinzel.spec._in_sent import InSent
from heinzel.spec._model import BaseModel

ContextKind = Literal["route", "contract", "draft", "event", "text", "check-in", "heinzel"]
SessionId = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{16}$")]
"""16 hex characters: a session's directory name, so never a path."""
ActionId = Annotated[str, StringConstraints(pattern=r"^a[0-9]{1,4}$")]


class ChatSettings(ModuleSettings):
    """Settings of chat sessions: the `[system.runner.chat]` table or `HZ_SYSTEM_RUNNER_CHAT__*` variables.

    Each message may cost at most `[system.runner] ask_max_usd`; a session at most `session_max_usd` in all.
    """

    section_title: ClassVar[str | None] = "Chat"  # the heading in Settings

    session_max_usd: float = Field(
        default=2.0,
        gt=0,
        allow_inf_nan=False,
        title="Most per chat",
        description="Stops new messages at the recorded spending limit.",
        json_schema_extra={"x-unit": "usd"},
    )
    keep_days: int = Field(
        default=30,
        ge=1,
        le=3650,
        title="Keep chats for",
        description="Runner chats only; personal conversations are excluded.",
        json_schema_extra={"x-unit": "days"},
    )
    keep_sessions: int = Field(
        default=50,
        ge=1,
        le=1000,
        title="Chats kept",
        description="Beyond this, chats empty for a day go first, then the oldest; a waiting approval stays.",
    )

    tools: Literal["everyday", "all"] = Field(
        default="everyday",
        title="What the chat can use",
        description="Which operations the chat's Heinzel can use: the everyday ones, or all of them. Every tool "
        "is included with every message, so fewer make each message cheaper.",
        json_schema_extra={"x-expert": True},
    )

    ignored_in_project: ClassVar[frozenset[str]] = frozenset({"keep_days", "keep_sessions", "session_max_usd", "tools"})


class ChatContext(BaseModel):
    """What a chat was opened about: the screen, a contract, a draft or a notification event; it seeds the chat."""

    kind: ContextKind = Field(
        description="The context kind; `check-in` is created only by the durable-session flow, `heinzel` only for a "
        "Heinzel's own proposals (ADR 0162)."
    )
    ref: str = Field(
        default="",
        max_length=300,
        description="Which one: a route such as `/contracts/weekly`, a contract name, an id.",
    )
    detail: str = Field(
        default="",
        max_length=4000,
        description="What the opener knows about it, in words (a notification's title and body); email addresses are "
        "never shared with the Heinzel.",
    )
    request_id: str | None = Field(
        default=None, description="The idempotency key for opening a scoped durable check-in conversation."
    )
    owner_id: str | None = Field(default=None, description="Authenticated owner of a durable personal chat.")
    timezone: str | None = Field(
        default=None, max_length=128, description="The user's selected time zone for a proposed check-in schedule."
    )


class ChatAction(BaseModel):
    """An operation the agent proposed; it runs only when the person confirms it, with exactly these arguments."""

    id: ActionId = Field(description="The action's id in its session, e.g. `a1`.")
    tool: str = Field(description="The tool the agent called, e.g. `system_config_set`.")
    module: str = Field(description="The operation's module, e.g. `system.config`.")
    operation: str = Field(description="The operation's name, e.g. `set`.")
    command: str = Field(description="The same as a command line: what the person confirms.")
    does: str = Field(
        default="",
        description="What it would do, in plain words after `wants to`; empty when hz doesn't know the operation.",
    )
    more: str = Field(default="", description="What else the operation says about itself, e.g. that it costs money.")
    values: list[ActionValue] = Field(
        default_factory=list[ActionValue], description="Every value it would do it with, in full."
    )
    letter: Letter | None = Field(
        default=None, description="The text it would send to somebody, as it goes out; null when it sends none."
    )
    arguments: dict[str, JsonValue] = Field(default_factory=dict, description="The arguments it runs with.")
    guessed: list[str] = Field(
        default_factory=list[str],
        description="Those of the arguments whose value the person never said, such as an end or an address: the "
        "Heinzel says so, or hz found it. Only for showing; empty for a card from before hz looked.",
    )
    status: Literal["pending", "running", "done", "failed", "declined", "uncertain"] = Field(
        default="pending",
        description="`pending` until confirmed, declined, or reconciled after an interrupted confirmation; `uncertain` "
        "when it was handed over and nobody knows whether it was done.",
    )
    mcp_authorized: bool = Field(
        default=False,
        description="Whether a person explicitly authorized this exact pending action for one MCP confirmation.",
    )
    result: str = Field(
        default="",
        description="What it returned, why it failed, or why it is gone without a press; empty while pending.",
    )
    run: str = Field(
        default="",
        description="The job and its run that prepared it while nobody watched, as JOB/RUN; empty when a turn in the "
        "chat did. A newer one of the same job and operation takes its place, and after a week it is gone.",
    )
    place: str = Field(
        default="", description="For one a job prepared: the place whose tool it is, as on the Heinzel's card."
    )
    stamp: str = Field(
        default="",
        description="For one a job prepared with an MCP server: which program or address it was, as a digest. No other "
        "one behind the same name gets it.",
    )
    yes: int = Field(
        default=0, description="For one a job prepared: the number of the person's yes it was prepared under."
    )
    read: str = Field(
        default="", description="For one a job prepared: what of the person's data the run had read by then."
    )
    note: str = Field(
        default="",
        description="For one a job prepared: what the person has to know before the press, such as an answer that goes "
        "to another address than the one the mail came from.",
    )
    look: ActionLook | None = Field(
        default=None, description="For one a job prepared: the look-up it made there before, and the one hz made after."
    )
    instead: str = Field(
        default="", description="The action whose text this one has written anew; it takes that one's place."
    )
    before: FirstAnswer | None = Field(
        default=None,
        description="For an answer to a mail that waits: the answer the mail got before, from any Heinzel. Then only a "
        "press that says `again` sends this one, too.",
    )
    can_look: bool = Field(
        default=False, description="While `uncertain`: whether hz can look itself if it was done; `recover` does."
    )
    looked: datetime | None = Field(
        default=None, description="While `uncertain`: when hz last looked for it and did not find it."
    )
    in_sent: InSent | None = Field(
        default=None,
        description="While `uncertain`, for an answer to a mail: what hz found in the Sent folder when it last looked; "
        "its own mark was not there, so the person judges.",
    )
    shown: str = Field(
        default="",
        description="A digest of what the card shows, while it can be pressed. A press says which one it saw; if the "
        "card is another one by then, nothing is done.",
    )
    settled: bool = Field(
        default=False, description="Whether the person needs to hear no more of it, though nobody knows how it ended."
    )
    lapsed: bool = Field(
        default=False, description="Whether it is gone because nobody pressed it for a week; the chat says so for one."
    )
    cleared: Cleared | None = Field(
        default=None,
        description="For a text that was decided: when hz cleared its words, and their digest. The letter then says "
        "for whom and about what, with no text; null while hz has them.",
    )
    proposed: datetime = Field(description="When the agent proposed it.")
    decided: datetime | None = Field(default=None, description="When the person confirmed or declined it.")


class ChatMessage(BaseModel):
    """One message of a chat."""

    role: Literal["user", "assistant", "action"] = Field(
        description="`user`, `assistant`, or `action`: what a confirmed or declined action did."
    )
    text: str = Field(description="The message; for an assistant, empty when the run did not complete.")
    at: datetime = Field(description="When it was written.")
    request_id: str | None = Field(
        default=None, description="The stable client id for a retriable message; absent for older and generic chats."
    )
    status: str = Field(default="completed", description="For an assistant message: how the run ended.")
    detail: str = Field(default="", description="Why the run did not complete; empty when it did.")
    fix: str = Field(default="", description="A command that fixes why it did not complete, if there is one.")
    cost_usd: float | None = Field(default=None, description="What the answer cost in US dollars, if reported.")
    budget_usd: float | None = Field(
        default=None,
        description="The cap the answer ran with; what it counts as against the session's cap when no cost is "
        "reported.",
    )
    runner: str = Field(default="", description="The runner that answered, e.g. `claude-code`.")
    tools: dict[str, int] = Field(default_factory=dict, description="Tools the agent called, by name.")
    actions: list[str] = Field(default_factory=list, description="Ids of the actions the agent proposed in it.")
    warnings: list[str] = Field(default_factory=list, description="Limits the runner could not enforce.")
    access: str | None = Field(default=None, description="The AI access in use when it answered, e.g. `claude-code`.")
    model: str | None = Field(default=None, description="The model that answered, as the runner reported it.")
    effort: Effort | None = Field(default=None, description="The effort it was asked for; none: the default.")
    billing: Billing | None = Field(
        default=None,
        description="`plan`: on a subscription, so `cost_usd` is what it would cost at API prices, covered by the "
        "plan; `api`: billed per token; none when the runner can't tell.",
    )
    duration_seconds: float | None = Field(default=None, description="How long the answer took.")
    input_tokens: int | None = Field(default=None, description="Tokens sent, without cache reads, if reported.")
    output_tokens: int | None = Field(default=None, description="Tokens produced, if reported.")
    cache_read_tokens: int | None = Field(default=None, description="Input tokens read from the prompt cache.")
    cache_write_tokens: int | None = Field(default=None, description="Input tokens written to the prompt cache.")


class ChatCosts(BaseModel):
    """What a session has cost and may still cost: shown before every message."""

    spent_usd: float = Field(description="What its answers cost so far, as reported.")
    session_max_usd: float = Field(description="Most the whole session may cost.")
    message_max_usd: float = Field(description="Most the next message may cost: the per-message cap or what is left.")


class ChatSession(BaseModel):
    """A chat: its context, messages and actions, kept locally in the state directory."""

    id: SessionId = Field(description="The session's id, for `hz chat --session` and the web app.")
    title: str = Field(description="Its first message, shortened, or its context.")
    created: datetime = Field(description="When it was opened.")
    updated: datetime = Field(description="When it last changed.")
    context: ChatContext | None = Field(default=None, description="What it was opened about, if anything.")
    personal_session_id: str | None = Field(default=None, description="Owner-bound durable personal session, if any.")
    personal_owner_id: str | None = Field(
        default=None, description="Authenticated owner of the personal session, if any."
    )
    messages: list[ChatMessage] = Field(
        default_factory=list[ChatMessage], description="The conversation, oldest first."
    )
    actions: list[ChatAction] = Field(
        default_factory=list[ChatAction], description="What the agent proposed, oldest first."
    )
    costs: ChatCosts = Field(description="What it cost and may still cost.")
    model: str | None = Field(default=None, description="The model this chat asks for; none: the runner's default.")
    effort: Effort | None = Field(default=None, description="The effort this chat asks for; none: the default.")

    @property
    def pending(self) -> list[ChatAction]:
        """Actions waiting for the person."""
        return [action for action in self.actions if action.status == "pending"]


class ChatSummary(BaseModel):
    """A session in a list."""

    id: str = Field(description="The session's id.")
    title: str = Field(description="Its first message, shortened, or its context.")
    updated: datetime = Field(description="When it last changed.")
    messages: int = Field(description="How many messages it has.")
    pending: int = Field(description="Actions waiting for confirmation.")
    spent_usd: float = Field(description="What it cost so far.")
    context: ChatContext | None = Field(default=None, description="What this session was opened about, if anything.")
