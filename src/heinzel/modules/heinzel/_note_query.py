"""Build a search expression for one word in the note index (ADR 0218)."""

__lazy_modules__ = ["heinzel.modules.heinzel._note_text"]

from typing import Final

from heinzel.modules.heinzel._note_text import flat, stem

INSIDE: Final = 5
"""From so many letters on a word that no note has is looked for inside others: “allergie” in “Nussallergie”."""


def asked_for(word: str) -> str:
    """A word as the index is asked for it: a long one by its beginning, a short one also with an “s”."""
    begin, whole = stem(word), flat(word)
    if len(whole) >= INSIDE:
        return f'"{begin}"*'
    return f'("{whole}" OR "{begin}" OR "{begin}s")'
