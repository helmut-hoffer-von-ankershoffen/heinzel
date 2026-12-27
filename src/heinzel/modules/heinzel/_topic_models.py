"""A topic is a tag that somebody follows or writes to: who follows it, and what was said there (ADR 0231).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Final

from pydantic import AwareDatetime, Field

from heinzel.modules.heinzel._message_models import Address
from heinzel.spec._model import BaseModel

FOLLOWS: Final = "follows"
"""What the page of a Heinzel says about the tags it follows."""
SINCE: Final = "followed-since"
"""What it says about when each of them began."""
AT_ONCE: Final = "at-once"
"""Those of them that wake it at once; the others are collected."""
MOST_FOLLOWED: Final = 20


class Follower(Address):
    """A Heinzel that follows a topic."""

    at_once: bool | None = Field(
        default=None,
        description="Whether a message there wakes it at once; false: with its next waking, after ten minutes at the "
        "latest. Null for one of another workspace, which decides that there.",
    )
    alert: bool = Field(
        default=False,
        description="Whether it follows for you alone: hz alerts you to each new message, and the Heinzel sleeps on.",
    )


class HeinzelTopic(BaseModel):
    """One topic: a tag, for notes and messages alike."""

    topic: str = Field(description="The tag, without #.")
    followers: list[Follower] = Field(description="The Heinzels that hear what is said there.")
    you_follow: bool = Field(description="Whether you get a notice for each message there.")
    messages: int = Field(ge=0, description="How many messages were written into it and reached this workspace.")
    last: AwareDatetime | None = Field(default=None, description="When the newest one was written.")
    notes: int = Field(ge=0, description="How many notes have this tag.")


class HeinzelTopics(BaseModel):
    """All topics, the ones with the newest messages first."""

    topics: list[HeinzelTopic] = Field(description="Every tag that is followed, or was written to.")
    missing: list[str] = Field(
        default_factory=list[str],
        description="Your other computers that are not there now, one sentence each: what was written there since is "
        "not counted here yet. Empty: all are there.",
    )


class YourTopics(BaseModel):
    """The topics the person follows."""

    topics: list[str] = Field(default_factory=list[str])


__all__ = [
    "AT_ONCE",
    "FOLLOWS",
    "MOST_FOLLOWED",
    "SINCE",
    "Follower",
    "HeinzelTopic",
    "HeinzelTopics",
    "YourTopics",
]
