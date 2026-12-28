"""The world a plugin gives a workspace: what its projects are and how they belong together (ADR 0229).

A Heinzel hears the short text at the start of a talk, as the plugin's data and never as an order. The whole of it stays
behind one of the plugin's own read-only operations.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from pydantic import ConfigDict, Field, field_validator

from heinzel.spec._basic_lets import Let, published_let
from heinzel.spec._model import BaseModel

MOST_WORDS: Final = 120
"""How many words of a world go into a talk; they are paid with every talk."""
_MOST_LETTERS: Final = 1_200


class World(BaseModel):
    """What a Heinzel hears of the world its person's work belongs to."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str = Field(min_length=1, max_length=60, description="What the world is called, e.g. `Birchwood`.")
    text: dict[str, str] = Field(
        description="The short text by language, at most 120 words each: `en` always, `de` and others if you have them."
    )
    whole: str = Field(
        default="",
        max_length=120,
        description="The read-only operation of the same plugin that has the whole text, e.g. `birch.world.show`.",
    )

    @field_validator("text")
    @classmethod
    def _short(cls, text: dict[str, str]) -> dict[str, str]:
        if "en" not in text:
            msg = "A world needs its text in English, under `en`"
            raise ValueError(msg)
        for language, words in text.items():
            if len(language) != len("en") or not language.isalpha() or not language.islower():
                msg = f"{language!r} is no language: use two small letters, e.g. `de`"
                raise ValueError(msg)
            if not words.strip() or len(words.split()) > MOST_WORDS or len(words) > _MOST_LETTERS:
                msg = f"The text of a world has 1 to {MOST_WORDS} words, here in {language!r} {len(words.split())}"
                raise ValueError(msg)
        return text


@published_let
@dataclass(frozen=True, kw_only=True, slots=True)
class WorldLet(Let):
    """The world a module gives its person's workspace (`@module.world`); a Heinzel hears it at the start of a talk.

    The provider may ask for injected services and returns a `World`, or None while there is none. hz calls it in the
    background, never while an answer waits; one that fails leaves the talk without a world.
    """

    __module__ = "heinzel.kernel._lets"

    provider: Callable[..., World | None]


World.__module__ = "heinzel.kernel._lets"
