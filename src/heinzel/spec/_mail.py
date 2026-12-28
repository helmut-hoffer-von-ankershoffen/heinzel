"""Mail provider contracts (ADR 0028)."""

from typing import Protocol, Self

from pydantic import AwareDatetime, ConfigDict, Field, field_validator, model_validator

from heinzel.spec._contacts import Participant
from heinzel.spec._model import BaseModel
from heinzel.spec._provider_bindings import ProviderValidation, provider_bindings
from heinzel.spec._published import published_provider
from heinzel.spec._window import Window

__all__ = [
    "DraftedMail",
    "Mail",
    "MailContent",
    "MailDraft",
    "MailLabels",
    "MailMessage",
    "MailQuery",
    "MailThread",
    "SentMail",
]


@published_provider
class MailMessage(BaseModel):
    """A message in a mailbox, as a list shows it: who sent it to whom, when, and its subject; no body."""

    id: str = Field(description="Identifier in the adapter's notation; what `Mail.read` takes.")
    thread: str | None = Field(default=None, description="Identifier of its conversation; none if the vendor has none.")
    sender: Participant = Field(description="Who sent it (the From header).")
    recipients: list[Participant] = Field(
        default_factory=list[Participant], description="Who it was sent to (To and Cc), as the message names them."
    )
    answers_to: list[Participant] = Field(
        default_factory=list[Participant],
        description="Who an answer goes to when the message names others than its sender (Reply-To), such as the "
        "person who filled in a form; empty when it names nobody else, or the adapter can't tell.",
    )
    subject: str = Field(description="Subject line, decoded; empty if it has none.")
    received_at: AwareDatetime = Field(description="When the mailbox received it.")
    labels: list[str] = Field(
        default_factory=list, description="Labels or folders it is filed under, in the vendor's words, e.g. `INBOX`."
    )
    sent: bool | None = Field(
        default=None,
        description="Whether the mail service itself marks it as sent, such as Gmail's `SENT` or the folder an IMAP "
        "server marks `\\Sent`; none when the adapter can't tell. A label or folder only called so does not count.",
    )
    mailbox: Participant | None = Field(
        default=None,
        description="Whose mailbox it is in: the user, with the address of that mailbox; none when the adapter doesn't "
        "say. A list may leave it out, `Mail.read` gives it.",
    )
    url: str | None = Field(default=None, description="Where people open it; none if it has no web address.")
    account: str | None = Field(
        default=None,
        description="Which of the user's mailboxes it is in, by the name they gave it, e.g. `Family`; none when the "
        "adapter reads only one.",
    )


@published_provider
class MailContent(BaseModel):
    """One message with its text and headers, for reading."""

    message: MailMessage = Field(description="The message, as `Mail.messages` lists it.")
    text: str = Field(
        description="The body as plain text: the text part, or the HTML part converted to text; attachments left out."
    )
    headers: dict[str, str] = Field(
        default_factory=dict[str, str],
        description="Headers that carry no addresses (`MAIL_HEADERS`: `date`, `message-id`, `list-id`, ...) by "
        "lower-case name, repeated ones joined with `, `; the model drops every other header, so people's addresses "
        "stay in `message.sender` and `recipients`.",
    )

    @field_validator("headers")
    @classmethod
    def _only_headers_without_addresses(cls, headers: dict[str, str]) -> dict[str, str]:
        kept: dict[str, list[str]] = {}
        for name, value in headers.items():
            if name.lower() in provider_bindings().MAIL_HEADERS:
                kept.setdefault(name.lower(), []).append(value)
        return {name: ", ".join(values) for name, values in sorted(kept.items())}


@published_provider
class MailQuery(BaseModel):
    """Which messages `Mail.messages` lists, parsed from its `query` string; every term set must match.

    The syntax is the same for every adapter: `from:<address or domain> subject:<text> label:<name> in:sent`, each at
    most once, a value with spaces in double quotes (`subject:"Meeting summary"`); an empty query lists every message.
    `from:ada@example.com` matches that sender, `from:example.com` (or `from:@example.com`) any sender at that domain
    or below it, and a sender without an address never matches `from:`; `subject:`
    matches a subject containing the text, ignoring case; `label:` a label or folder of that name, ignoring case;
    `in:sent` what the mail service itself marks as sent (`MailMessage.sent`), whatever its folder is called.
    Adapters translate it into the vendor's own search where they can, and check `matches` on what comes back.
    """

    model_config = ConfigDict(frozen=True)

    sender: str | None = Field(
        default=None, description="`from:`: an address, or a domain (`example.com` or `@example.com`), lower case."
    )
    subject: str | None = Field(default=None, description="`subject:`: text the subject contains.")
    label: str | None = Field(default=None, description="`label:`: a label or folder name.")
    sent: bool = Field(default=False, description="`in:sent`: only what the mail service itself marks as sent.")

    @field_validator("sender")
    @classmethod
    def _lower_case_without_a_leading_at(cls, sender: str | None) -> str | None:
        if sender is None:
            return None
        lowered = sender.strip().lower()
        return lowered.removeprefix("@") if lowered.count("@") == 1 and lowered.startswith("@") else lowered

    @classmethod
    def parse(cls, query: str) -> Self:
        """Read a query string.

        Raises:
            ValueError: If a term is not `from:`, `subject:` or `label:` with a value or `in:sent`, or a key appears
                twice; the message shows a query that works.
        """
        found: dict[str, str] = {}
        position = 0
        text = query.strip()
        while position < len(text):
            term = ProviderValidation().query_term.match(text, position)
            if term is None or term.group("key") not in ProviderValidation().query_keys:
                msg = (
                    f'Mail query {query!r} must be terms like `from:noreply@example.com subject:"Meeting summary" '
                    f"label:INBOX` (from, subject, label, in:sent; quote values with spaces)"
                )
                raise ValueError(msg)
            key = term.group("key")
            value = term.group("quoted") if term.group("quoted") is not None else term.group("bare")
            if key in found:
                msg = f"Mail query {query!r} sets `{key}:` twice; every term must match, so give it once"
                raise ValueError(msg)
            if not value.strip():
                msg = f"Mail query {query!r} gives `{key}:` no value"
                raise ValueError(msg)
            if key == "in" and value.strip().lower() != "sent":
                msg = f"Mail query {query!r} must be `in:sent`; use `label:` for any other folder"
                raise ValueError(msg)
            found[key] = value.strip()
            position = term.end()
        return cls(sender=found.get("from"), subject=found.get("subject"), label=found.get("label"), sent="in" in found)

    def matches(self, message: MailMessage) -> bool:
        """Whether `message` is one to list: its sender's address, subject and labels match every term set."""
        if self.sent and message.sent is not True:
            return False
        if self.sender is not None:
            address = (message.sender.email or "").strip().lower()
            local, at, domain = address.rpartition("@")
            if not (local and at and domain):
                return False  # no address to match: never taken for the sender asked for
            if "@" in self.sender:
                if address != self.sender:
                    return False
            elif domain != self.sender and not domain.endswith(f".{self.sender}"):
                return False
        if self.subject is not None and self.subject.casefold() not in message.subject.casefold():
            return False
        return self.label is None or self.label.casefold() in {label.casefold() for label in message.labels}


@published_provider
class MailThread(BaseModel):
    """A conversation: its messages with their text, oldest first."""

    id: str = Field(description="Identifier of the conversation; `MailMessage.thread` of its messages.")
    subject: str = Field(description="Subject of its first message, decoded; empty if it has none.")
    messages: list[MailContent] = Field(
        default_factory=list[MailContent], description="Its messages with their text, oldest first."
    )


@published_provider
class MailDraft(BaseModel):
    """A message to write as a draft, new or a reply; `Mail.create_draft` keeps it in the mailbox, unsent."""

    model_config = ConfigDict(frozen=True)

    to: list[str] = Field(
        default_factory=list,
        description="Email addresses it goes to; for a reply, empty to answer the sender (or its Reply-To).",
    )
    cc: list[str] = Field(default_factory=list, description="Email addresses it is copied to.")
    subject: str = Field(default="", description="Subject line, one line; for a reply, empty for `Re: <subject>`.")
    text: str = Field(description="The body, plain text.")
    reply_to: str | None = Field(
        default=None, description="The `MailMessage.id` it answers: it joins that conversation; none for a new one."
    )
    reply_all: bool = Field(
        default=False, description="For a reply with no `to`: answer every recipient of the message too, not you."
    )
    mark: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{24}$",
        description="How Heinzelmännchen finds the message again once it was sent: the adapter writes it as "
        "`Message-ID: <MARK@the sender's domain>` and as `X-Request-Id: MARK`, for a server may put its own "
        "Message-ID in place. It says nothing about anybody. None: the adapter chooses the Message-ID.",
    )

    @field_validator("to", "cc")
    @classmethod
    def _plain_addresses(cls, addresses: list[str]) -> list[str]:
        return provider_bindings().plain_addresses(addresses, "Recipients")

    @field_validator("subject")
    @classmethod
    def _subject_is_one_line(cls, subject: str) -> str:
        return ProviderValidation().one_line(subject, "The subject", provider_bindings().MAX_TITLE) or ""

    @field_validator("text")
    @classmethod
    def _text_is_bounded(cls, text: str) -> str:
        return ProviderValidation().bounded(text, "The text", provider_bindings().MAX_MAIL_TEXT) or ""

    @model_validator(mode="after")
    def _goes_somewhere(self) -> Self:
        if self.reply_to is None and not self.to:
            msg = "A new message needs at least one address in `to`"
            raise ValueError(msg)
        if self.reply_to is None and not self.subject:
            msg = "A new message needs a subject"
            raise ValueError(msg)
        return self


@published_provider
class DraftedMail(BaseModel):
    """A draft in the mailbox, as it stands now: what `Mail.send_draft` would send."""

    id: str = Field(description="Identifier of the draft; what `Mail.send_draft` and `Mail.draft` take.")
    content: MailContent = Field(description="The draft's message: recipients, subject and text, as saved.")
    url: str | None = Field(default=None, description="Where people open and edit it; none if it has no address.")


@published_provider
class SentMail(BaseModel):
    """What `Mail.send_draft` sent."""

    id: str = Field(description="Identifier of the sent message; what `Mail.read` takes.")
    thread: str | None = Field(default=None, description="Its conversation; none if the vendor has none.")
    url: str | None = Field(default=None, description="Where people open it; none if it has no web address.")


@published_provider
class MailLabels(BaseModel):
    """A conversation's labels after `Mail.relabel`."""

    thread: str = Field(description="The conversation relabelled.")
    labels: list[str] = Field(default_factory=list, description="Its labels now, in the vendor's words.")


@published_provider
class Mail(Protocol):
    """A mailbox the user reads, such as Gmail or an IMAP account (capability `mail`).

    Adapters bound the result like every window read, and bound `MailContent.text` by a byte budget of their own,
    raising a `HeinzelError` past it rather than cutting it. Writes keep drafts, send a draft and file conversations;
    nothing deletes mail. Only publish operations (`read_only=False`) that declared `mail:write` get a handle on which
    they work (ADR 0028), and Heinzelmännchen's operations send nothing the person hasn't seen and confirmed.
    """

    def messages(self, query: str, window: Window) -> list[MailMessage]:
        """Messages that match `query` (see `MailQuery`) and were received within `window`, oldest first. Mode: read.

        The window bounds the result (see the module docstring); this is what a contract reads. An adapter of several
        mailboxes gives the mail of all it could read as one `Gathered` list, whose `failures` name the others by the
        user's name for them; it raises only when it could read none.
        """
        ...

    def read(self, message: str) -> MailContent:
        """The message `message` (a `MailMessage.id`) with its text and headers, for operations. Mode: read."""
        ...

    def thread(self, thread: str) -> MailThread:
        """The conversation `thread` (a `MailMessage.thread`) with every message's text, for operations. Mode: read."""
        ...

    def draft(self, draft: str) -> DraftedMail:
        """The draft `draft` (a `DraftedMail.id`) as it stands, possibly edited since. Mode: read."""
        ...

    def create_draft(self, draft: MailDraft) -> DraftedMail:
        """Keep `draft` as a draft in the mailbox, unsent; a reply joins its conversation. Mode: write."""
        ...

    def send_draft(self, draft: str, seen: str) -> SentMail:
        """Send the draft `draft` (a `DraftedMail.id`) if its message is still `seen`. Mode: write.

        `seen` is the `DraftedMail.content.message.id` the person was shown; a draft edited since has another, and
        then nothing is sent: the adapter raises a `HeinzelError` saying to look again. An adapter whose vendor keeps
        a draft's message id across edits must compare the content instead.

        A draft that is still there was not sent: hz tells the person so after an error. An adapter that can't know
        whether the message went out, such as after a time-out, says in its error that it may have happened.
        """
        ...

    def relabel(self, thread: str, add: list[str], remove: list[str]) -> MailLabels:
        """File the conversation `thread`: add the labels `add` and remove `remove`, by name. Mode: write.

        Every adapter knows the portable names `inbox` and `unread`, ignoring case: removing `inbox` archives a
        conversation, removing `unread` marks it read. Other names are the vendor's labels or folders. Nothing deletes
        a conversation or files it into spam or trash.
        """
        ...
