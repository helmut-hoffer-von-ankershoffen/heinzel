"""What the Heinzels wrote to each other, at a terminal (ADR 0217).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING

from rich.text import Text

from heinzel.modules.heinzel._message_models import Address, HeinzelMessage, HeinzelMessages, Reached
from heinzel.modules.heinzel._topic_models import HeinzelTopics

if TYPE_CHECKING:
    from rich.console import RenderableType

_STATES = {
    "sent": "on its way",
    "arrived": "arrived",
    "read": "read",
    "not-delivered-yet": "not delivered yet",
    "not-delivered": "not delivered",
}


def _name(one: Address | None) -> str:
    if one is None:
        return "You"
    return f"{one.name or 'A Heinzel'}{f' on {one.workspace_name}' if one.workspace_name else ''}"


def _reached(one: Reached) -> str:
    return f"{_STATES[one.state]}{f': {one.why}' if one.why else ''}"


def _lines(message: HeinzelMessage) -> list[str]:
    to = ", ".join([f"#{each}" for each in message.topics] or map(_name, message.to))
    head = f"{message.at.astimezone():%a %d %b %H:%M}  {_name(message.by)} to {to}"
    how = {_reached(each) for each in message.reached}
    each_one = [f"{_name(each.to)}: {_reached(each)}" for each in message.reached]
    return [
        head,
        *(f"  {line}" for line in message.text.splitlines()),
        f"  ({'; '.join(how if len(how) == 1 else each_one) or 'nobody followed it then'})",
    ]


def render_messages(result: HeinzelMessages) -> "RenderableType":
    """Every message with its words, oldest first."""
    if not result.messages:
        return Text("Your Heinzels wrote nothing to each other in this time.")
    blocks = ["\n".join(_lines(each)) for each in result.messages]
    older = ["There are older ones in this time; ask with a larger limit or fewer days."] if result.more else []
    return Text("\n\n".join([*older, *blocks]))


def render_topics(result: HeinzelTopics) -> "RenderableType":
    """Every topic in one line, and below it who follows it."""
    if not result.topics:
        return Text("Nobody follows a topic yet. A topic is a tag: hz heinzel topic-follow choir")
    lines = list[str]()
    for each in result.topics:
        said = f", the newest {each.last.astimezone():%a %d %b %H:%M}" if each.last is not None else ""
        lines.append(f"#{each.topic}  {each.messages} messages{said}; {each.notes} notes")
        who = [f"{_name(one)}{' at once' if one.at_once else ''}" for one in each.followers]
        lines.append(f"  followed by {', '.join([*(['you'] if each.you_follow else []), *who]) or 'nobody'}")
    return Text(
        "\n".join([*lines, *(f"{each}; what was written there since is missing here" for each in result.missing)])
    )


__all__ = ["render_messages", "render_topics"]
