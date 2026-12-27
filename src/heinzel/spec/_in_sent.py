"""What hz finds in a Sent folder when nobody knows whether an answer left (ADR 0197).

Only hz's own mark on a mail there says that it was sent. The same words, a time near the press or a folder's name say
nothing: then the person gets what went out since the press, and judges.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import hashlib

from pydantic import AwareDatetime, Field

from heinzel.spec._model import BaseModel


class SentLine(BaseModel):
    """One mail in the Sent folder."""

    whom: list[str] = Field(description="Who it went to: each by name, or by address without one.")
    subject: str = Field(description="What stands over it; empty when it has nothing.")
    at: AwareDatetime = Field(description="When it was sent, as the mailbox has it.")


class InSent(BaseModel):
    """What a look in the Sent folder found."""

    found: bool = Field(default=False, description="Whether the very answer is there, by hz's own mark.")
    sees: bool = Field(
        default=False, description="Whether hz can tell what was sent there at all; without it the list says nothing."
    )
    since: list[SentLine] = Field(
        default_factory=list[SentLine], description="What went out since the press, oldest first; at most ten."
    )
    more: int = Field(default=0, description="How many more went out than the list has.")


def card_mark(chat: str, card: str) -> str:
    """The mark a mail gets from its card: a digest, with the chat's random number in it.

    So it tells whoever gets the mail nothing about the person or the chat.
    """
    return hashlib.sha256(f"card:{chat}/{card}".encode()).hexdigest()[:24]


__all__ = ["InSent", "SentLine", "card_mark"]
