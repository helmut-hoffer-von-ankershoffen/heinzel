"""A look in a call of a Heinzel: when its own counts at once, and what a new one gets that nobody dressed (ADR 0220).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._look_words",
    "heinzel.modules.heinzel._new_look",
    "heinzel.modules.heinzel._session_models",
]

import hashlib
from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._look_words import wished
from heinzel.modules.heinzel._new_look import HATS, SHIRTS
from heinzel.modules.heinzel._session_models import HeinzelAppearance

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from pydantic import JsonValue

    from heinzel.modules.heinzel._other_heinzels import Others

_BESIDE: Final = frozenset({"name", "look", "why"})
"""What a call may say that is about a look alone; why it is so changes nothing."""


def its_look_alone(message: str, said: "Mapping[str, JsonValue]", is_itself: "Callable[[str], bool]") -> bool:
    """Whether a call changes its own look and nothing else, in an answer to what the person has typed here themselves.

    That counts at once also after somebody else's words: it holds a few parts of a closed list and no words of its
    own, leaks nothing, is seen at once and has its Undo. Everything else waits on a card then, as before.

    `message`: what the person has just typed here (`own_words`), else empty. `said`: all that the call says.
    """
    name = said.get("name") or ""
    if not message.strip() or not said.get("look") or not isinstance(name, str):
        return False
    return {each for each, value in said.items() if value not in (None, "")} <= _BESIDE and is_itself(name)


def look_of_a_new_one(name: str, said: "JsonValue", worn: "Sequence[HeinzelAppearance]") -> "dict[str, JsonValue]":
    """What was said of its look, and for the rest a hat and a shirt that nobody here wears together."""
    look = wished(said, HeinzelAppearance()) if isinstance(said, dict) else {}
    if {"hat", "shirt"} <= set(look):
        return look
    begin = int(hashlib.sha256(name.casefold().encode()).hexdigest()[:8], 16)
    hats = [str(look["hat"] or HATS[0])] if "hat" in look else [*HATS]
    shirts = [str(look["shirt"] or SHIRTS[0])] if "shirt" in look else [*SHIRTS]
    pairs = [(hat, shirt) for shirt in _turned(shirts, begin // len(HATS)) for hat in _turned(hats, begin)]
    # One that never chose is drawn in a red hat and a green shirt.
    together: list[tuple[str, str]] = [(each.hat or HATS[0], each.shirt or SHIRTS[0]) for each in worn]
    hats_worn, shirts_worn = [each[0] for each in together], [each[1] for each in together]
    hat, shirt = min(pairs, key=lambda pair: (pair in together, hats_worn.count(pair[0]), shirts_worn.count(pair[1])))
    return {"hat": hat, "shirt": shirt, **look}


def worn_here(others: "Others", session: str) -> "list[HeinzelAppearance]":
    """How everybody of this workspace looks, the one of `session` too."""
    own = others.one(session)
    return [one.profile.appearance for one in (*others.living(), own) if one is not None]


def _turned(values: list[str], by: int) -> list[str]:
    """The same values, begun `by` places further on."""
    at = by % len(values)
    return [*values[at:], *values[:at]]


__all__ = ["its_look_alone", "look_of_a_new_one", "worn_here"]
