"""How a call that changed nothing is called in the list of what a Heinzel did: refused, needless or not possible.

"Make your hat red", when it is red already, was listed as "Not allowed", as if hz had forbidden it. The record says
"denied" of all three, for hz and older code read it, and beside it why. What is written down of the reason is one of
two fixed words, never what the call was about.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._crew_words"]

from typing import TYPE_CHECKING, Final, Literal

from heinzel import HeinzelError
from heinzel.modules.heinzel._crew_words import once_said
from heinzel.modules.heinzel._look_words import ON_NO_BABY

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from pydantic import JsonValue

type Ending = Literal["completed", "failed", "denied", "unchanged", "impossible"]

_SO_ALREADY: Final = ("It is so already", "This is so already", "That is so already", "It says so already")
_NO_SUCH_THING: Final = ("This does not fit", ON_NO_BABY)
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


def each_done(steps: "Iterable[Callable[[], str]]") -> str:
    """What several steps of one call say, for the model: one that is refused hides nothing of what the others did.

    Raises:
        HeinzelError: If none of them did anything.
    """
    said, wrong = list[str](), list[HeinzelError]()
    for step in steps:
        try:
            said.append(step())
        except HeinzelError as exc:
            wrong.append(exc)
    if not said:
        raise wrong[0] if len(wrong) == 1 else HeinzelError(". ".join(str(each) for each in wrong))
    return once_said([*said, *(f"But not done: {each}." for each in wrong)])


__all__ = ["Ending", "each_done", "ending", "reason"]
