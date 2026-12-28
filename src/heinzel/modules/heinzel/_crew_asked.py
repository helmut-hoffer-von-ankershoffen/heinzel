"""What every turn of a chat hears about the crew, and what the tools that look at it are called with."""

from typing import Final

from pydantic import ConfigDict, Field

from heinzel.spec._model import BaseModel

CREW_SAYS: Final = (
    "What your person wants to be different about you is heinzel_change without a name: what you are there for and how "
    "you are, your name, your look, your jobs. About another Heinzel it is heinzel_change with its name; but when "
    "they say you should tell, ask or write to one or to all, it is message_send with all they said, and each finds "
    "out itself what fits, so don't ask back for a time. What you yourself shall do later, at times or again and again "
    "is wake_me. For new Heinzels use heinzel_make, one call for all of them. Do these only when they ask for it, then "
    "at once and without asking back; an idea of your own you say in words. Who is there, how they are and what they "
    "did, also in other workspaces, only heinzel_list and heinzel_read know. For other ongoing work propose its "
    "contract with agent:propose if that is listed, before anything that depends on it. "
)
"""Part of what every turn of a chat hears."""


class Words(BaseModel):
    """What a tool is called with: nothing but its own fields."""

    model_config = ConfigDict(extra="forbid")


class Whom(Words):
    """One of the Heinzels, and a day."""

    name: str = Field(default="", max_length=100)
    when: str = Field(default="", max_length=40)


class About(Words):
    """What somebody is looked for by."""

    about: str = Field(default="", max_length=100)


__all__ = ["CREW_SAYS", "About", "Whom", "Words"]
