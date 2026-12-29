"""A look is many things: Undo of the glasses leaves the shirt that came later as it is (ADR 0198).

The record of a look holds all of it, for the drawing needs all of it. What a change is about is only what it made
different: the hat, its kind, the shirt, and each thing it carries for itself. So two changes of a look belong together
only where they touch the same part, as two changes of a job do.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any, Final

from heinzel.modules.heinzel._look_words import ACCESSORIES, PARTS

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_models import HeinzelAppearance

type Said = Mapping[Any, tuple[Any, str]]
"""Each thing of a change by its name: as it is kept, and in words."""
LOOK: Final = "look"
_PART: Final = "look."
_EVERY: Final = tuple(f"{_PART}{each}" for each in (*PARTS, *ACCESSORIES))


def _value(look: "HeinzelAppearance", part: str) -> object:
    return part in look.accessories if part in ACCESSORIES else getattr(look, part)


def _look(said: Said) -> "HeinzelAppearance | None":
    return said[LOOK][0] if LOOK in said else None


def finely(differs: Iterable[str], before: Said, after: Said) -> set[str]:
    """What is different, and of a look which parts of it."""
    found, was, now = {*differs}, _look(before), _look(after)
    if LOOK in found and was is not None and now is not None:
        parts = {each for each in _EVERY if _value(was, part := each.removeprefix(_PART)) != _value(now, part)}
        found = (found - {LOOK}) | (parts or {LOOK})  # the same things in another order are no part of it
    return found


def everything(shown: Iterable[str]) -> set[str]:
    """All that can be different, where nobody can tell what was."""
    return {*shown, *_EVERY}


def whole(fine: str) -> str:
    """The thing that this is, or is a part of."""
    return LOOK if fine.startswith(_PART) else fine


def part_of(said: Said, fine: str, today: Said) -> tuple[Any, str] | None:
    """This thing as `said` has it; for a part of the look the look of `today` with only that part of it."""
    look, now = _look(said), _look(today)
    if whole(fine) != LOOK or look is None or now is None or fine == LOOK:
        return said.get(whole(fine))
    part = fine.removeprefix(_PART)
    if part not in ACCESSORIES:
        return now.model_copy(update={part: getattr(look, part)}), ""
    left = {*now.accessories} - {part} | ({part} if part in look.accessories else set[str]())
    order = [*look.accessories, *now.accessories] if left == {*look.accessories} else [*ACCESSORIES]
    return now.model_copy(update={"accessories": [each for each in dict.fromkeys(order) if each in left]}), ""


def only(before: Said, after: Said, parts: Iterable[str]) -> dict[Any, tuple[Any, str]]:
    """`after` with no more of the look changed than these parts."""
    if LOOK not in before:
        return dict(after)
    shown = {**after, LOOK: before[LOOK]}
    for each in parts:
        if whole(each) == LOOK and (value := part_of(after, each, shown)) is not None:
            shown[LOOK] = value
    return shown


__all__ = ["LOOK", "everything", "finely", "only", "part_of", "whole"]
