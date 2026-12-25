"""New mail as people and their Heinzels read it: names and words, no addresses."""

from pydantic import AwareDatetime, Field

from heinzel.spec._model import BaseModel

MAX_HOURS = 72
LISTED = 60
"""The newest mails a list shows; the rest is counted."""
OPENED = 25
"""The mails of a list that are opened for their first words: a mailbox answers one at a time."""
BEGINNING = 600


class MailLine(BaseModel):
    """One mail."""

    sender: str = Field(description="Who wrote: the name, or only where the mail comes from. Never the address.")
    subject: str = Field(description="Its subject; empty if it has none.")
    received_at: AwareDatetime = Field(description="When it came.")
    unread: bool = Field(description="Whether you have not opened it yet.")
    others: int = Field(default=0, description="How many it went to besides one: 0 is a mail to you alone.")
    mailing_list: bool = Field(default=False, description="Whether it came through a mailing list or a newsletter.")
    beginning: str | None = Field(
        default=None, description="Its first words, without what it quotes; none if it was not opened."
    )
    url: str | None = Field(default=None, description="Where you open it; none if it has no web address.")


class NewMail(BaseModel):
    """What came into your inbox."""

    mails: list[MailLine] = Field(description="The mails, the newest first.")
    since: AwareDatetime = Field(description="What came before is not in the list.")
    left_out: int = Field(default=0, description="How many more came than the list shows.")
    unread: int = Field(default=0, description="How many of all that came you have not opened yet.")
    problem: str | None = Field(
        default=None, description="What could not be read, in one sentence; say it when you report. None if nothing."
    )


__all__ = ["BEGINNING", "LISTED", "MAX_HOURS", "OPENED", "MailLine", "NewMail"]
