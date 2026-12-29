"""How a call that changed nothing is called in the list of what a Heinzel did: refused, needless or not possible.

"Make your hat red", when it is red already, was listed as "Not allowed", as if hz had forbidden it. The record says
"denied" of all three, for hz and older code read it, and beside it why. What is written down of the reason is one of
two fixed words, never what the call was about.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING, Final, Literal

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import JsonValue

    from heinzel import HeinzelError

type Ending = Literal["completed", "failed", "denied", "unchanged", "impossible"]

_SO_ALREADY: Final = ("It is so already", "This is so already", "That is so already", "It says so already")
_NO_SUCH_THING: Final = "This does not fit"
_WHY: Final[dict[str, Ending]] = {"so already": "unchanged", "no such thing": "impossible"}


def reason(exc: "HeinzelError") -> "dict[str, JsonValue]":
    """What the record gets beside "denied"; the beginning of a refusal is always hz's own words."""
    if str(exc).startswith(_SO_ALREADY):
        return {"why": "so already"}
    return {"why": "no such thing"} if str(exc).startswith(_NO_SUCH_THING) else {}


def ending(data: "Mapping[str, JsonValue]") -> Ending | None:
    """How a call ended, by its record; None while it has no end."""
    match data.get("status"):
        case "denied":
            return _WHY.get(str(data.get("why")), "denied")
        case "completed":
            return "completed"
        case "failed":
            return "failed"
        case _:
            return None


__all__ = ["Ending", "ending", "reason"]
