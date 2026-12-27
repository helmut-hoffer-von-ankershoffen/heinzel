"""How a new Heinzel looks when its person did not say (ADR 0194).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import hashlib
from collections.abc import Mapping
from typing import Final

from pydantic import JsonValue

from heinzel.modules.heinzel._session_models import HeinzelAppearance

HATS: Final = ("red", "rust", "ochre", "green", "teal", "blue", "purple", "slate")
SHIRTS: Final = ("green", "blue", "purple", "red-brown", "ochre", "teal", "slate", "rose")
LOOK: Final[JsonValue] = {
    "type": "object",
    "properties": {
        "beard": {"type": "string", "enum": ["none", "short", "medium", "long"]},
        "hat": {"type": "string", "enum": [*HATS]},
        "shirt": {"type": "string", "enum": [*SHIRTS]},
    },
    "additionalProperties": False,
    "description": "How it looks. A beard only for a man's name, like Otto, or if the person said so; if you are not "
    "sure, leave it out: then it has none. Colours only if they named them.",
}


def look_for(name: str, said: Mapping[str, JsonValue]) -> HeinzelAppearance:
    """A look for a new Heinzel: what was said, and colours picked by its name for the rest."""
    number = int(hashlib.sha256(name.casefold().encode()).hexdigest()[:8], 16)
    picked: dict[str, JsonValue] = {
        "beard": "none",  # else the age decides, and a grown one has a full beard, whatever it is called
        "hat": HATS[number % len(HATS)],
        "shirt": SHIRTS[number // len(HATS) % len(SHIRTS)],
    }
    return HeinzelAppearance.model_validate(picked | dict(said))
