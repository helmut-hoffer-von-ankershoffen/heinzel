"""A look of its own for a Heinzel that is made in a chat: a hat and a shirt nobody here wears together.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._crew_words",
    "heinzel.modules.heinzel._new_look",
]

import hashlib
from typing import TYPE_CHECKING

from heinzel.modules.heinzel._crew_words import turned
from heinzel.modules.heinzel._new_look import HATS, SHIRTS

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic import JsonValue

    from heinzel.modules.heinzel._session_models import HeinzelAppearance


def own_look(name: str, said: "JsonValue", worn: "Sequence[HeinzelAppearance]") -> "dict[str, JsonValue]":
    """What was `said` of its look, and for the rest a hat and a shirt that no other one wears together."""
    look = dict(said) if isinstance(said, dict) else {}
    if {"hat", "shirt"} <= set(look):
        return look
    begin = int(hashlib.sha256(name.casefold().encode()).hexdigest()[:8], 16)
    hats = [str(look["hat"])] if "hat" in look else [*HATS]
    shirts = [str(look["shirt"])] if "shirt" in look else [*SHIRTS]
    pairs = [(hat, shirt) for shirt in turned(shirts, begin // len(HATS)) for hat in turned(hats, begin)]
    # One that never chose is drawn in a red hat and a green shirt.
    together: list[tuple[str, str]] = [(each.hat or HATS[0], each.shirt or SHIRTS[0]) for each in worn]
    hats_worn, shirts_worn = [each[0] for each in together], [each[1] for each in together]
    hat, shirt = min(pairs, key=lambda pair: (pair in together, hats_worn.count(pair[0]), shirts_worn.count(pair[1])))
    return {"hat": hat, "shirt": shirt, **look}


__all__ = ["own_look"]
