"""What is left of a text in a later one, for what a Heinzel wrote after it had read something (`_changes`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from typing import Final

LOST: Final = ""
"""Stands for the words of a text that was written after a read and can't be read any more."""
_LONG: Final = 4
"""A word of so many letters is also found inside another one: “dinner” in “dinners”."""
_WIDE: Final = "\u2e80"
"""From here on a sign is a word or nearly one, as in Chinese or Japanese, and no blank stands between them."""


def words_in(text: str) -> set[str]:
    """Every word of a text, once."""
    return set(re.findall(r"\w+", text.casefold()))


def still_there(words: set[str], text: str) -> set[str]:
    """Those of `words` that stand in `text`, also with a letter more or less.

    A long word is still there as long as one half of it is: so in a language without spaces, or in a title of one
    word, a sign put anywhere does not make it another text.
    """
    text = text.casefold()
    now = words_in(text)

    if LOST in words:  # nobody can tell which words it brought, so it may be any of them
        return now

    def there(word: str) -> bool:
        half = len(word) // 2
        least = 2 if any(each >= _WIDE for each in word) else 5
        return (
            word in now
            or (len(word) >= _LONG and word in text)
            or (half >= least and (word[:half] in text or word[half:] in text))
        )

    return {word for word in words if there(word)}


__all__ = ["LOST", "still_there", "words_in"]
