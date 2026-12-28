"""One value on a chat's action card.

A file of its own: an hz that updated itself still holds `_models` from before the card had values, and `_card`, which
it loads for the first card, takes the name from here (ADR 0180).
"""

from pydantic import Field

from heinzel.spec._model import BaseModel


class ActionValue(BaseModel):
    """One value an action would run with, as a person reads it."""

    name: str = Field(description="What it is, in plain words, e.g. `Title`.")
    value: str = Field(description="The value, in full; a character nobody sees is written out, e.g. `⟨U+202E⟩`.")
    own: bool = Field(default=False, description="Whether `value` is hz's word for none: `empty` or `nothing`.")
    guessed: bool = Field(default=False, description="Whether nobody said it: the Heinzel assumed it.")
