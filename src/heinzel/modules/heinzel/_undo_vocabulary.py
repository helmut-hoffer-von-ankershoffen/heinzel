"""How people call what a Heinzel wears, in English and in German: each part, and each thing it can be (ADR 0220).

hz itself says “a dotted shirt” and “Schirmmütze”; a person says “the dots”, “die Punkte” or “the cap”. And some words
tell which side of a thing is meant: the colour of the hair is not its style.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._look_words"]

from collections.abc import Mapping
from functools import lru_cache
from typing import Final

from heinzel.modules.heinzel._look_words import looks

LOOK: Final = "look."
WORN: Final[Mapping[str, frozenset[str]]] = {
    f"{LOOK}{part}": frozenset(names.split())
    for part, names in {
        "age": "age alter",
        "build": "build figure figur statur",
        "beard": "beard bart shave rasur",
        "hat": "hat hats hut hüte mütze",
        "hat_kind": "hat hats hut hüte mütze",
        "hair": "hair hairs haar haare",
        "hair_style": "hair hairs haar haare hairstyle haircut hairdo frisur haarschnitt",
        "shirt": "shirt hemd",
        "pattern": "shirt hemd pattern muster",
        "trousers": "trousers pants hose",
        "boots": "boots shoes stiefel schuhe",
        "umbrella": "umbrella regenschirm schirm",
        "sunglasses": "sunglasses shades sonnenbrille",
        "glasses": "glasses spectacles brille",
        "scarf": "scarf schal",
        "feather": "feather feder",
    }.items()
}
"""Each part. The shirt is seen with its pattern and the hat with its kind, so “shirt” and “hat” name both."""
OUTFIT: Final = frozenset(
    ["look", "looks", "outfit", "clothes", "appearance", "aussehen", "kleidung", "klamotten", "styling"]
)
COLOUR: Final = frozenset(["colour", "colours", "color", "colors", "farbe", "farben"])
COLOURED: Final = frozenset(f"{LOOK}{part}" for part in ("hat", "hair", "shirt", "trousers", "boots"))
STYLE: Final = frozenset(["style", "st\x69l", "kind", "shape", "form", "type"])
STYLED: Final = frozenset(f"{LOOK}{part}" for part in ("hat_kind", "hair_style", "pattern"))
HAIR_STYLE: Final = f"{LOOK}hair_style"
_HEADS: Final = {
    "hut": "hut",
    "mütze": "hut",
    "mützen": "hut",
    "hemd": "hemd",
    "hose": "hose",
    "stiefel": "stiefel",
    "schuhe": "stiefel",
    "brille": "brille",
    "schirm": "schirm",
    "bart": "bart",
    "frisur": "frisur",
    "muster": "muster",
}
"""What a long German word ends with tells what it is: a “Lesebrille” is one, and a “Schirmmütze” no umbrella."""
_NOT_WORN: Final = frozenset(["bildschirm", "handschuhe", "fallschirm"])
_AT_LEAST: Final = 2
"""So many letters before the end: “those” is no “Hose”."""
_ALSO: Final[Mapping[tuple[str, str], str]] = {
    ("pattern", "stripes"): "stripe stripes striped streifen gestreift",
    ("pattern", "dots"): "dot dots dotted spots spotted polka punkt punkte punkten pünktchen tupfen gepunktet",
    ("pattern", "checks"): "check checks checked checkered chequered plaid karo karos kariert",
    ("pattern", "plain"): "plain einfarbig",
    ("hat_kind", "pointed"): "pointed pointy zipfel zipfelmütze zipfelhut spitz",
    ("hat_kind", "bobble"): "bobble pompom beanie woolly bommel bommelmütze pudelmütze strickmütze",
    ("hat_kind", "cap"): "cap caps baseball peaked kappe cappy basecap schirmmütze",
    ("hat_kind", "straw"): "straw stroh strohhut",
    ("hat_kind", "top-hat"): "top tophat zylinder",
    ("hat_kind", "none"): "hatless bareheaded",
    ("hair_style", "curls"): "curl curls curly locken lockig",
    ("hair_style", "braids"): "braid braids braided plaits pigtails zopf zöpfe",
    ("hair_style", "long"): "long lang lange langes",
    ("hair_style", "short"): "short kurz kurze kurzes",
    ("beard", "none"): "beardless shaved shaven rasiert bartlos glattrasiert",
    ("beard", "short"): "short stubble kurz kurzer",
    ("beard", "medium"): "medium mittellang mittellanger",
    ("beard", "long"): "long lang langer",
    ("age", "baby"): "baby",
    ("age", "young"): "young jung",
    ("age", "grown"): "grown adult erwachsen",
    ("age", "old"): "old elderly grandma grandpa oma opa alt",
    ("build", "slim"): "slim thin skinny schlank dünn",
    ("build", "regular"): "regular",
    ("build", "round"): "round chubby plump fat rund rundlich dick",
    ("hair", "blond"): "blond blonde",
    ("hair", "ginger"): "ginger red rot",
}
"""What people say of one thing beside the words hz has for it. Those of an age and a build stand here alone: hz calls
the usual build “neither slim nor round”, which would name the other two."""
_COLOURS: Final = {
    "slate": "grey gray grau",
    "grey": "grey gray grau",
    "ochre": "ochre yellow gold golden ocker gelb",
    "rust": "rust orange rostrot",
    "rose": "rose pink rosa",
    "purple": "purple violet lila violett",
    "teal": "teal turquoise türkis",
}
"""The same for a colour, whatever has it."""
_OF_HZ: Final = (
    "a an and at coloured dark e\x69n eine hat hell in kein light medium mit neither no noch nor of ohne on the und up "
    "weder with without dunkel"
)
_SAYS_NOTHING: Final = frozenset(_OF_HZ.split())
"""Words of hz's own lines that tell one value from no other."""


@lru_cache(maxsize=512)
def of_value(part: str, value: str) -> frozenset[str]:
    """The words of one value of a look, without the thing itself: "blue" and "blau" of a blue shirt."""
    also = f"{_ALSO.get((part, value), '')} {_COLOURS.get(value, '') if f'{LOOK}{part}' in COLOURED else ''}".split()
    if part in {"age", "build", "beard", "hair_style"}:
        return frozenset(also)
    said = " ".join(looks().get(part, {}).get(value, ("", ""))).casefold().replace("-", " ").split()
    return frozenset({*said, *also} - _SAYS_NOTHING - WORN[f"{LOOK}{part}"])


@lru_cache(maxsize=1)
def _values() -> dict[str, frozenset[str]]:
    """Of each word that says how something looks: of which parts it can be said."""
    found = dict[str, set[str]]()
    for part, values in looks().items():
        for value in values:
            for word in of_value(part, value):
                found.setdefault(word, set()).add(f"{LOOK}{part}")
    return {word: frozenset(parts) for word, parts in found.items()}


def _ended(word: str, among: "Mapping[str, frozenset[str]]") -> frozenset[str]:
    """The same for a word with another ending than the known ones, such as “gestreiftes”."""
    return frozenset(part for known, parts in among.items() if same(word, known) for part in parts)


@lru_cache(maxsize=1)
def _names() -> dict[str, frozenset[str]]:
    words = {word for names in WORN.values() for word in names}
    return {word: frozenset(part for part, names in WORN.items() if word in names) for word in words}


_AS_LONG: Final = 4
"""So many letters at the beginning make two words the same one, with other endings: “funnier” and “funny”."""
_ENDING: Final = (2, 3)
"""So many letters more the shorter and the longer one may have: “Schirm” is no “Schirmmütze”."""


def same(one: str, other: str) -> bool:
    """Whether two words are one with another ending: “funnier” and “funny”, “rote” and “rot”."""
    if one == other:
        return True
    if one[0].isdigit() or other[0].isdigit():
        clock, hour = sorted((one, other), key=len, reverse=True)
        return clock.endswith(":00") and hour.isdigit() and int(hour) == int(clock[:2])
    short, long = sorted((one, other), key=len)
    alike = next((at for at, (a, b) in enumerate(zip(short, long, strict=False)) if a != b), len(short))
    if alike >= _AS_LONG:
        return len(short) - alike <= _ENDING[0] and len(long) - alike <= _ENDING[1]
    return len(short) == _AS_LONG - 1 and long.startswith(short) and long[len(short) :] in {"e", "er", "es", "en", "em"}


def named_by(word: str) -> frozenset[str]:
    """The parts of a look that this word is the name of; the exact word comes before one that is only alike."""
    if word in _names() or word in _values():
        return _names().get(word, frozenset())
    if word not in _NOT_WORN:
        for end in sorted(_HEADS, key=len, reverse=True):
            if word.endswith(end) and len(word) - len(end) >= _AT_LEAST:
                return _names()[_HEADS[end]]
    return _ended(word, _names())


def said_of(word: str) -> frozenset[str]:
    """The parts of a look that can be what this word says, such as “blue”."""
    if word in _values():
        return _values()[word]
    return frozenset() if named_by(word) else _ended(word, _values())


def coloured(word: str) -> tuple[bool, str]:
    """Whether the word asks for a colour, and of what: “Haarfarbe” is that of the hair."""
    if word in COLOUR:
        return True, ""
    for end in ("farben", "farbe"):
        if word.endswith(end):
            thing = word.removesuffix(end)
            return True, thing if named_by(thing) else thing.removesuffix("n")
    return False, ""


__all__ = [
    "COLOURED",
    "HAIR_STYLE",
    "LOOK",
    "OUTFIT",
    "STYLE",
    "STYLED",
    "WORN",
    "coloured",
    "named_by",
    "of_value",
    "said_of",
    "same",
]
