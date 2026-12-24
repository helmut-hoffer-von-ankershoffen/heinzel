"""Chat provider contracts (ADR 0028)."""

import threading
from collections.abc import Sequence
from typing import Protocol, Self

from pydantic import AwareDatetime, ConfigDict, Field, model_validator

from heinzel.spec._contacts import Participant
from heinzel.spec._model import BaseModel
from heinzel.spec._published import published_provider
from heinzel.spec._window import Window

__all__ = [
    "SELF_CONTEXT_LENGTH",
    "SELF_OPTIONS",
    "SELF_OPTION_LENGTH",
    "Chat",
    "Message",
    "PostedMessage",
    "SelfAnswer",
    "SelfMessage",
]


@published_provider
class Message(BaseModel):
    """A message posted in a channel, at the top level or as a reply in a thread."""

    channel: str = Field(description="Identifier of the channel it was posted in, resolved from a `#name` if given.")
    id: str = Field(description="Identifier in the adapter's notation, e.g. a Slack `ts`; it names the thread too.")
    author: Participant = Field(description="Who posted it.")
    posted_at: AwareDatetime = Field(description="When it was posted.")
    text: str = Field(description="Content as plain text or Markdown; mentions as names, never as raw ids.")
    thread: str | None = Field(default=None, description="Id of the message it replies to; none at the top level.")
    reply_count: int = Field(default=0, description="Replies in its thread; 0 for a reply or a message without one.")
    url: str | None = Field(default=None, description="Where people open it; none if it has no web address.")


@published_provider
class PostedMessage(BaseModel):
    """What `Chat.post` posted."""

    channel: str = Field(description="Identifier of the channel it was posted in, resolved from a `#name` if given.")
    id: str = Field(description="Identifier of the new message, in the adapter's notation.")
    thread: str | None = Field(default=None, description="Id of the message it replied to, if it is a reply.")
    url: str | None = Field(default=None, description="Where people open it; none if it has no web address.")


@published_provider
class SelfMessage(BaseModel):
    """What `Chat.notify_self` sent to the user's own direct messages (ADR 0160)."""

    id: str = Field(description="Identifier of the new message, in the adapter's notation.")
    thread: str = Field(
        description="Handle that keeps later messages together: pass it back as `thread` to reply in the same "
        "thread. For a top-level message, the handle of the thread it starts."
    )
    url: str | None = Field(default=None, description="Where people open it; none if it has no web address.")


@published_provider
class SelfAnswer(BaseModel):
    """How the user answered a `Chat.ask_self` question, or that nobody did in time (ADR 0160).

    The answer is untrusted input, like any answer typed in a head: the core checks `option` against the options it
    offered before it acts on it.
    """

    model_config = ConfigDict(frozen=True)

    thread: str | None = Field(
        default=None, description="Handle of the thread the question was posted in; pass it back to reply there."
    )
    text: str = Field(default="", description="What the user wrote, or the label of the button they chose.")
    option: str | None = Field(
        default=None, description="The offered option the user chose, exactly as offered; none for a typed reply."
    )
    timed_out: bool = Field(default=False, description="Nobody answered before the timeout, or the ask was cancelled.")

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.timed_out and (self.text or self.option is not None):
            msg = "A timed-out answer carries no text and no option"
            raise ValueError(msg)
        if not self.timed_out and not self.text.strip() and self.option is None:
            msg = "An answer carries text or an option"
            raise ValueError(msg)
        return self

    @property
    def answered_by_option(self) -> bool:
        """Whether the user chose one of the offered options rather than typing a reply."""
        return self.option is not None


SELF_OPTIONS = 10
"""Most options one `Chat.ask_self` question offers."""
SELF_OPTION_LENGTH = 75
"""Longest option label: what a chat button shows in full."""
SELF_CONTEXT_LENGTH = 60
"""Longest context label, such as a schedule or Heinzel name."""


@published_provider
class Chat(Protocol):
    """Channels people talk in, such as Slack (capability `chat`).

    A `channel` argument is a channel id or a `#name`, which the adapter resolves; results carry the id. On Teams a
    `#name` is a channel of the configured team. Group chats are out of scope; the self channel (`notify_self`,
    `ask_self`, ADR 0160) talks only to the user, and `message_person` (ADR 0185) sends one core-composed line to one
    person found by email. Each method is optional: an adapter lists the ones it can't serve in its `unsupported` class
    attribute (ADR 0159), so a self-only adapter declares `unsupported = ("messages", "post")`.
    """

    def messages(self, channel: str, window: Window) -> list[Message]:
        """Messages posted in `channel` within `window`, top-level or reply, oldest first. Mode: read.

        A reply whose parent was posted before the window is included; the parent isn't. The window bounds the
        result (see the module docstring).
        """
        ...

    def post(self, channel: str, text: str, thread: str | None = None) -> PostedMessage:
        """Post `text` (plain text or Markdown) to `channel`, as a reply in `thread` when given. Mode: write.

        Adapters neutralise broadcast and mention syntax in `text` (Slack `<!channel>`, `<!here>`, `<@U…>`; Teams
        `<at>`), so a draft can't page a channel, and apply the vendor's length limit as they see fit. Only publish
        operations (`read_only=False`) get a handle on which this works (ADR 0028).
        """
        ...

    def notify_self(self, text: str, *, thread: str | None = None, context: str | None = None) -> SelfMessage:
        """Send `text` (plain text or Markdown) to the user's own direct messages, fire and forget. Mode: write.

        The self channel (ADR 0160): an extra place where hz tells the user what it would show in its own heads. It
        never reaches anyone else. `thread` is a `SelfMessage.thread` or `SelfAnswer.thread` from an earlier call:
        the message is a reply there. `context` is a short label such as a schedule or Heinzel name, which the
        adapter shows with the message. Mentions are neutralised as in `post`. An adapter that can't send direct
        messages lists this method in its `unsupported` class attribute (ADR 0159).
        """
        ...

    def ask_self(  # noqa: PLR0913 - the question and its keyword-only knobs
        self,
        question: str,
        *,
        options: Sequence[str] = (),
        timeout: float,
        thread: str | None = None,
        context: str | None = None,
        cancel: threading.Event | None = None,
    ) -> SelfAnswer:
        """Ask the user `question` in their own direct messages and wait for the answer. Mode: write.

        `options` become buttons (at most `SELF_OPTIONS`, each at most `SELF_OPTION_LENGTH` characters); the user may
        also reply in the thread with text. Blocks until the user answers, `timeout` seconds pass, or `cancel` is
        set, because the user answered in another head first; the last two return `SelfAnswer(timed_out=True)`. An
        adapter checks `cancel` at least every few seconds and stops waiting, such as by ending its subprocess.
        The core calls this in a worker thread, never on its event loop. `thread`, `context` and mentions as in
        `notify_self`; an adapter lists this method in `unsupported` if it can't ask.
        """
        ...

    def message_person(self, email: str, text: str) -> PostedMessage | None:
        """Send `text` (plain text) as a direct message to the workspace member whose address is `email`. Mode: write.

        Core only (ADR 0185): Heinzelmännchen composes `text` itself, such as a meeting countdown's running-late line;
        no agent or head passes its own words. Returns None, sending nothing, when no member of the workspace has that
        address. Mentions are neutralised as in `post`. Raises `HeinzelError` when the adapter may not look people up
        or write to them, with what the user can do about it. An adapter that can't lists this method in its
        `unsupported` class attribute (ADR 0159); one without the method at all is the same.
        """
        ...
