"""What the tools that look at the crew are called with, and which words of a chat are the person's own."""

from typing import TYPE_CHECKING, Final

from pydantic import ConfigDict, Field

from heinzel.modules.heinzel._job_records import PRESSES
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel import SessionEvent

_THEIR_WAYS: Final = PRESSES | {"cli"}
"""Ways in that the person takes. An agent, a program and a way that was not written down are none of them. Nor is a
line in their chat elsewhere, like Slack: a yes there is only a message; what it leads to is approved in the app
(ADR 0160)."""
_BY_HZ: Final = ("message-run-", "message-data-answer-", "message-search-answer-")
"""How the keys of messages begin that hz writes in the person's place."""


def own_words(accepted: "SessionEvent", text: str) -> str:
    """What the person has just written here themselves: nothing they passed on, and nothing an agent or hz wrote."""
    from heinzel.modules.heinzel._connected_heard import passed_on  # noqa: PLC0415 - it names the tools' own class

    key = accepted.key or ""
    way = accepted.data.get("origin")
    theirs = isinstance(way, str) and way in _THEIR_WAYS and "sent_by" not in accepted.data
    return text if theirs and not key.startswith(_BY_HZ) and not passed_on(accepted) else ""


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


__all__ = ["About", "Whom", "Words", "own_words"]
