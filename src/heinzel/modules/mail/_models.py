"""New mail as people and their Heinzels read it: names and words, no addresses."""

from pydantic import AwareDatetime, Field, PrivateAttr

from heinzel.spec._model import BaseModel

MAX_HOURS = 72
MAX_ADDRESSES = 20
"""The most an answer goes to."""
LISTED = 40
"""The newest mails a list shows; the rest is counted."""
OPENED = 20
"""The mails of a list that are opened for their first words."""
BEGINNING = 400
"""The most of a mail's first words; in a full list each gets less."""
ROOM = 19_000
"""Characters of all mails together: a Heinzel's AI gets 20,000 of one answer, and nobody hears of what is cut there."""
OPENING_SECONDS = 60
"""A mailbox that opens slowly gives fewer first words, not a run that ends without a report."""


class MailLine(BaseModel):
    """One mail."""

    mail: str = Field(default="", description="The sign hz gives it; `hz mail show` opens it by that.")
    sender: str = Field(description="Who wrote: the name they chose, and where the mail comes from. Never the address.")
    subject: str = Field(description="Its subject; empty if it has none.")
    received_at: AwareDatetime = Field(description="When it came.")
    day: str = Field(default="", description="The day it came, in words: Monday, 07 December.")
    unread: bool = Field(description="Whether you have not opened it yet.")
    others: int = Field(default=0, description="How many it went to besides one: 0 is a mail to you alone.")
    mailing_list: bool = Field(default=False, description="Whether it came through a mailing list or a newsletter.")
    beginning: str | None = Field(
        default=None, description="Its first words, without what it quotes; none if it was not opened."
    )
    url: str | None = Field(default=None, description="Where you open it; none if it has no web address.")
    account: str | None = Field(
        default=None, description="Which of your mailboxes it came to, by the name you gave it; none with only one."
    )
    _id_there: str = PrivateAttr(default="")


class NewMail(BaseModel):
    """What came into your inbox."""

    warnings: list[str] = Field(
        default_factory=list, description="What could not be read, a sentence each; say it when you report."
    )
    since: AwareDatetime = Field(description="What came before is not in the list.")
    covers: str = Field(default="", description="In words, from when to when your inbox was read.")
    left_out: int = Field(default=0, description="How many more came than the list shows.")
    unread: int = Field(default=0, description="How many of all that came you have not opened yet.")
    mails: list[MailLine] = Field(description="The mails, the newest first.")


class OneMail(BaseModel):
    """One mail with its whole text."""

    mail: str = Field(description="The sign hz gives it.")
    sender: str = Field(description="Who wrote: the name they chose, and where the mail comes from. Never the address.")
    subject: str = Field(description="Its subject; empty if it has none.")
    received_at: AwareDatetime = Field(description="When it came.")
    day: str = Field(default="", description="The day it came, in words: Monday, 07 December.")
    text: str = Field(description="What it says, with what it quotes.")
    cut: bool = Field(default=False, description="Whether it is longer than what stands here.")


class WhomToAnswer(BaseModel):
    """Whom an answer to one mail goes to."""

    message: str = Field(description="The mail, as the mailbox names it.")
    to: list[str] = Field(description="The addresses it goes to.")
    subject: str = Field(description="What stands over it.")
    note: str = Field(
        default="", description="Said before anybody approves it, when it does not go to the sender alone (Reply-To)."
    )
    mailbox: str = Field(default="", description="What connects the mailbox it leaves from, such as `google`.")
    account: str = Field(
        default="", description="The mailbox's address, or the name you gave it; empty if hz has neither."
    )


class SentAnswer(BaseModel):
    """An answer that was sent."""

    to: list[str] = Field(description="The addresses it went to.")
    subject: str = Field(description="What stands over it.")
    url: str | None = Field(default=None, description="Where you open it; none if it has no web address.")


__all__ = [
    "BEGINNING",
    "LISTED",
    "MAX_ADDRESSES",
    "MAX_HOURS",
    "OPENED",
    "OPENING_SECONDS",
    "ROOM",
    "MailLine",
    "NewMail",
    "OneMail",
    "SentAnswer",
    "WhomToAnswer",
]
