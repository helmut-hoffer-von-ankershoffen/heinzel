"""What a note is given as it is written: its id, a few places of it, something at its end, where it is from (ADR 0218).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
import secrets
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from pydantic import JsonValue

from heinzel import HeinzelError, clean_text

_SOURCES: Final = 10
_ADDRESS: Final = 500
_POINT: Final = re.compile(r"\s*(?:[-*+]|\d{1,9}[.)])\s")
_ALPHABET: Final = "0123456789abcdefghijklmnopqrstuvwxyz"


def new_id() -> str:
    """An id for a new note."""
    return "n-" + "".join(secrets.choice(_ALPHABET) for _ in range(10))


@dataclass(frozen=True, slots=True)
class Change:
    """A place in a text, and what shall stand there."""

    replace: str
    by: str


def with_changes(text: str, changes: Sequence[Change]) -> str:
    """The text with a few places replaced.

    Raises:
        HeinzelError: If a place is not there exactly once.
    """
    for change in changes:
        if (times := text.count(change.replace)) != 1:
            msg = f"“{change.replace[:80]}” stands there {times} times; name a place that stands there once"
            raise HeinzelError(msg)
        text = text.replace(change.replace, change.by)
    return text


def with_more(text: str, add: str) -> str:
    """The text with something at its end; one more point of a list stands right below the others."""
    text, add = text.rstrip(), add.strip()
    if not text or not add:
        return text or add
    in_a_list = _POINT.match(text.rpartition("\n")[2]) and _POINT.match(add)
    return f"{text}\n{add}" if in_a_list else f"{text}\n\n{add}"


def with_source(more: Mapping[str, JsonValue], source: str) -> dict[str, JsonValue]:
    """What stands in the head, with one more place the text is from."""
    if not (said := clean_text(source).strip()[:_ADDRESS]):
        return dict(more)
    there = more.get("sources")
    there = there if isinstance(there, list) else []
    new: JsonValue = {"resource": said}
    all_: list[JsonValue] = [*(each for each in there if each != new), new]
    return {**more, "sources": all_[-_SOURCES:]}


__all__ = ["Change", "new_id", "with_changes", "with_more", "with_source"]
