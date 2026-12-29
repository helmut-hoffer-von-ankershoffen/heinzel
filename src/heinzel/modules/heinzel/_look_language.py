"""In which language somebody wishes for a look: by the words of the look itself.

"Strohhut!", "Sei schlank." and "Karos" hold none of the small words that tell a language, so hz's line above the
answer was English in a German talk. What hz can say of a look it knows in both languages, and those words tell it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._look_words"]

import re
from functools import lru_cache
from typing import Final

from heinzel.modules.heinzel._look_words import ACCESSORIES, looks

_WORD: Final = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
_SHORTEST: Final = 3
_ENDING: Final = re.compile(r"(?<=\w{3})(?:e[mnrs]?|n)$")
"""How German words end: "karierte" and "kariertes" are one word here."""
_COMPOUND: Final = re.compile(r"\w(?:haarig\w*|bart|mütze|hemd|stiefel|brille|locken|zöpfe)$")
"""One long word for what another language says in two, such as "rothaarig" or "Vollbart"."""
_MORE: Final = (
    (
        "be become look looks turn bald thin fat chubby skinny tall small older younger adult striped stripes dotted "
        "dots checked checks chequered plain moustache bearded orange before previous back again undo"
    ),
    (
        "sei seid werd werde bleib rund dick dünn klein groß älter jünger kahl glatze schnurrbart bärtig karo karos "
        "punkt punkte streif streifen gemustert einfarbig bunt vorher früher zurück wie rückgängig zopf mütze kappe "
        "lila rosa grau golden orange"
    ),
)
"""How people say what hz says otherwise, in English and in German."""


def _stem(word: str) -> str:
    return _ENDING.sub("", word)


@lru_cache(maxsize=1)
def _known() -> tuple[frozenset[str], frozenset[str]]:
    """The words of a look in English and the stems of the German ones, without those that both languages have."""
    said = [words for values in (*looks().values(), ACCESSORIES) for words in values.values()]
    english, german = (
        {word for words in said for word in _WORD.findall(words[at].casefold()) if len(word) >= _SHORTEST}
        | {*_MORE[at].split()}
        for at in (0, 1)
    )
    both = {word for word in english if word in german or _stem(word) in {_stem(each) for each in german}}
    return frozenset(english - both), frozenset(
        {_stem(word) for word in german - both} - {_stem(each) for each in both}
    )


def language_of_look(text: str) -> str:
    """The language of a wish for a look by its English name; empty when its words don't tell."""
    english, german = _known()
    words = _WORD.findall(text.casefold())
    in_english = sum(word in english for word in words)
    in_german = sum(_stem(word) in german or _COMPOUND.search(word) is not None for word in words)
    if in_english == in_german:
        return ""
    return "English" if in_english > in_german else "German"


__all__ = ["language_of_look"]
