"""Which small picture stands for what a turn does now: it thinks, reads, searches, writes, works, waits or gets help.

The picture belongs to a real step: it is looked up by the name of the call, never guessed from words. A tool nobody has
sorted works, which is true of every tool.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Mapping
from typing import Final, Literal

Doing = Literal["think", "read", "search", "write", "work", "wait", "helpers"]
"""What the picture shows."""

THINKS: Final = "say:Thinking"
"""The name under which a turn says that no tool of it runs: the model is at work. An hz from before shows its words."""

_OWN: Final[Mapping[str, Doing]] = {
    "agent:current": "read",
    "agent:propose": "write",
    "conversation:summary": "read",
    "connected_read": "read",
    "connected_read_set": "read",
    "file:find": "search",
    "file:read": "read",
    "heinzel:list": "read",
    "workspace:list": "read",
    "heinzel:propose": "write",
    "heinzel:read": "read",
    "hz:helper": "helpers",
    "hz:tool-search": "search",
    "job:change": "write",
    "job:list": "read",
    "job:tell": "write",
    "message:list": "read",
    "message:send": "write",
    "mcp:external-schema": "read",
    "mcp:external-servers": "read",
    "mcp:external-tools": "search",
    "note:read": "read",
    "note:search": "search",
    "note:write": "write",
    "notification:propose": "write",
    "notification:send": "write",
    "playbook:list": "read",
    "playbook:preview": "read",
    "playbook:propose": "write",
    "profile:current": "read",
    "profile:propose": "write",
    "processes": "read",
    "schedule:current": "read",
    "schedule:propose": "write",
    "skill:propose-draft": "write",
    "source:current": "read",
    "source:propose": "write",
    "source-set:current": "read",
    "source-set:propose": "write",
    "tag:list": "read",
    "transcript:read": "read",
    "transcript:search": "search",
    "web:read": "read",
    "web:search": "search",
}
"""The turn's own tools (`_WORDS` in `_turn_progress.py`); those that are missing here work."""
_SEARCHES: Final = frozenset({"search", "find", "lookup"})


def doing_of(name: str, *, only_reads: bool = False) -> Doing:
    """The picture for the call with the activity name `name`; `only_reads`: hz knows that it changes nothing."""
    if name.startswith("say:"):
        # hz says so itself while a message waits for its answers (`_message_tools.py`).
        return "think" if name == THINKS else "wait"
    if (known := _OWN.get(name)) is not None:
        return known
    if not only_reads:
        return "work"
    return "search" if _SEARCHES & set(name.replace(":", "-").split("-")) else "read"
