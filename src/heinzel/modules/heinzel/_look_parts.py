"""A look is many things: Undo of the glasses leaves the shirt that came later as it is (ADR 0198).

The record of a look holds all of it, for the drawing needs all of it. What a change is about is only what it made
different: the hat, its kind, the shirt, and each thing it carries for itself. So two changes of a look belong together
only where they touch the same part, as two changes of a job do.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._change_words",
    "heinzel.modules.heinzel._when_parts",
]

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any, Final

from heinzel.modules.heinzel._change_models import ChangePart
from heinzel.modules.heinzel._change_words import NOTHING, SHOWN, looks_of
from heinzel.modules.heinzel._look_words import ACCESSORIES, PARTS
from heinzel.modules.heinzel._when_parts import CLOCK, DAYS, WHEN, parts_of_when, when_with

if TYPE_CHECKING:
    from heinzel.modules.heinzel._change_models import What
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


def finest(touches: Iterable[str], before: Said, after: Said) -> set[str]:
    """The same with the time of the day and the days apart, for an Undo that names one of them."""
    found = {*touches}
    if WHEN in found and WHEN in before and WHEN in after:
        found = (found - {WHEN}) | parts_of_when(before[WHEN][0], after[WHEN][0])
    return found


def everything(shown: Iterable[str]) -> set[str]:
    """All that can be different, where nobody can tell what was."""
    return {*shown, *_EVERY}


def whole(fine: str) -> str:
    """The thing that this is, or is a part of."""
    return LOOK if fine.startswith(_PART) else WHEN if fine in {CLOCK, DAYS} else fine


def part_of(said: Said, fine: str, today: Said) -> tuple[Any, str] | None:
    """This thing as `said` has it; for a part of the look the look of `today` with only that part of it."""
    if fine in {CLOCK, DAYS} and WHEN in said and WHEN in today:
        return when_with(said[WHEN], fine, today[WHEN])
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


def parts_between(before: Said, after: Said, whats: Iterable[str]) -> list[ChangePart]:
    """How each of these things was and is, in words."""
    return [_part(before, after, what) for what in SHOWN if what in whats]


def _part(before: Said, after: Said, what: "What") -> ChangePart:
    was, now = (each.get(what, NOTHING) for each in (before, after))
    if what == LOOK:
        return ChangePart(what=what, was=looks_of(was[0], now[0]), now=looks_of(now[0], was[0]))
    return ChangePart(what=what, was=was[1], now=now[1])


__all__ = ["LOOK", "everything", "finely", "finest", "only", "part_of", "parts_between", "whole"]
