"""Whom a message goes to, found by the names tools give their arguments (ADR 0197).

A tool of a stranger's server has no field that says "this is the recipient", so hz goes by the usual names. Where it
finds none of them it says nothing: then nobody knows.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Iterable, Mapping
from typing import Final, cast

from heinzel.services.session._says_it_changes import act_of

WHOM: Final = ("to", "recipients", "recipient", "channel", "channel_name", "channel_id", "user", "user_id", "phone")
"""The arguments that say who gets a text, the likeliest first."""
COPIES: Final = {"cc": "Cc", "bcc": "Bcc"}
"""The arguments that say who gets a copy, with the word for it."""
_WHAT: Final = frozenset(
    {"attachments", "body", "caption", "comment", "content", "format", "html", "markdown", "message", "subject", "text"}
    | {"title"}
)
"""The arguments that say what is sent, and nothing of whom it goes to."""
NOBODY: Final = (
    "Nothing was prepared: this names nobody it goes to. Ask your person whom it goes to, and then propose it again."
)
"""What a Heinzel hears of a message without a recipient."""


def named(arguments: Iterable[str], names: Iterable[str]) -> str:
    """The argument whose name says it is that; the first of `names` that is there."""
    known = {_plain(name): name for name in arguments}
    return next((known[name] for name in names if name in known), "")


def goes_to_nobody(tool: str, arguments: Mapping[str, object], schema: Mapping[str, object]) -> bool:
    """Whether `tool` would send something, and its recipient is empty or left out although the tool needs one.

    An answer to a message often needs no recipient: one that is left out and not needed is no fault. A copy to
    somebody is enough. A tool may name the recipient in a way hz doesn't know: where it doesn't ask for the empty one,
    anything filled that is not the message itself may be it.
    """
    if act_of(tool) != "send":
        return False
    needs = schema.get("required")
    asked = {_plain(str(each)) for each in cast("list[object]", needs)} if isinstance(needs, list) else set[str]()
    given = {_plain(name): value for name, value in arguments.items()}
    whom = [name for name in WHOM if name in given or name in asked]
    if not whom or not all(_empty(given.get(name)) for name in (*whom, *COPIES)):
        return False
    return not asked.isdisjoint(whom) or all(
        name in _WHAT or isinstance(value, bool) or _empty(value) for name, value in given.items()
    )


def _plain(name: str) -> str:
    return name.replace("-", "_").casefold()


def _empty(value: object) -> bool:
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, list | tuple):
        return all(_empty(each) for each in cast("Iterable[object]", value))
    return value is None or value == {}


__all__ = ["COPIES", "NOBODY", "WHOM", "goes_to_nobody", "named"]
