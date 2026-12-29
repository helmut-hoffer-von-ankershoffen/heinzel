"""Tells a photo from a flag, arms, a logo or a map, by the kind and the name of a file (ADR 0257).

Wikipedia often names the arms or the flag as the picture of a town or a country, and the logo as that of a company.
Whoever asks for photos means none of them.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
import unicodedata
from collections.abc import Iterable
from typing import Final

_SIGN: Final = re.compile(
    r"\w*wappen\b|coat of arms|\bcoa\b|\bflag\b|\w*flagge\b|\w*logo\b|\bmap\b|\b(?:land|lage|stadt)?karte\b|"
    r"\b(?:stadt|lage)plan\b|\blocator\b|\bescudo\b|\bbandera\b|\bblason\b|\bdrapeau\b|\bstemma\b|\bbandiera\b",
    re.IGNORECASE,
)
_DRAWN: Final = frozenset({"svg", "png", "gif"})
_PHOTO: Final = frozenset({"jpg", "jpeg"})
_OLD: Final = re.compile(r"(?<!\d)1(?:[0-8]\d|9[0-4])\d(?!\d)")
"""A year up to 1949: such a file is often an old map or a print, and never how it looks now."""
_EVERYWHERE: Final = frozenset({"list", "the", "and", "liste", "der", "die", "das", "und"})
_BEGINS: Final = 4
"""From so many letters on any longer word counts, too: “Berliner” for “Berlin”."""
_ENDS: Final = 2
"""So much longer it may be for a shorter word: “Ulmer” for “Ulm”, but not “Romania” for “Rom”."""


def means_a_sign(words: str) -> bool:
    """Whether these words name a flag, arms, a logo or a map."""
    return _SIGN.search(words.replace("_", " ")) is not None


def may_be_drawn(file: str) -> bool:
    """Whether a file is probably no photo, by its name."""
    return _ending(file) in _DRAWN or means_a_sign(file.rpartition(".")[0])


def is_photo(file: str) -> bool:
    """Whether a file is probably a photo, by its name."""
    return _ending(file) in _PHOTO and not may_be_drawn(file)


def _ending(file: str) -> str:
    return file.rpartition(".")[2].casefold()


def roots(words: str) -> set[str]:
    """The words of three letters and more, without accents; what every list begins with is none of them."""
    bare = "".join(each for each in unicodedata.normalize("NFKD", words.casefold()) if not unicodedata.combining(each))
    return {each for each in re.findall(r"[^\W_]{3,}", bare) if each not in _EVERYWHERE}


def is_about(article: str, words: str) -> bool:
    """Whether `words` have one of the words of the title `article`."""
    said = roots(words)
    return any(
        other.startswith(each) and (len(each) >= _BEGINS or len(other) - len(each) <= _ENDS)
        for each in roots(article)
        for other in said
    )


def likely_first(article: str, files: Iterable[str]) -> list[str]:
    """The photos among `files`: those named like the article first, for a long one also shows its neighbours."""
    photos = [each for each in files if is_photo(each)]
    return sorted(photos, key=lambda each: (not is_about(article, each), _OLD.search(each) is not None))


__all__ = ["is_about", "is_photo", "likely_first", "may_be_drawn", "means_a_sign", "roots"]
