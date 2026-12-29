"""How a Heinzel looks, in the words of somebody who sees it (ADR 0220).

The record holds only what somebody chose. What the person sees is more: a red hat and a green shirt where nobody chose
any, hair and a beard by its age, no hat on a baby. So every part has its words here, also the ones nobody chose, as
`web/src/components/heinzel.ts` draws them; `heinzel_look_words_test.py` holds both sides together. A theme that dresses
the Heinzels otherwise is a `Dress` (`_look_now`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from typing import TYPE_CHECKING, Final, get_args

from heinzel import HeinzelError
from heinzel.modules.heinzel._session_models import HeinzelAppearance

if TYPE_CHECKING:
    from pydantic import JsonValue

type Words = tuple[str, str]
"""In English and in German."""


@dataclass(frozen=True, slots=True)
class Dress:
    """What the app's theme draws otherwise; what somebody chose for a Heinzel still counts."""

    colours: Mapping[str, str] = field(default_factory=dict[str, str])
    """The colours of a hat, a shirt or a scarf nobody chose, as `#rrggbb`."""
    layers: frozenset[str] = frozenset()
    """Its own pictures that lie over the drawing, such as `hat-grown` or `outfit-old`."""
    snow: bool = False
    """It puts snow on every pointed hat, and a scarf on everybody."""


_COLOURS: Final[dict[str, Words]] = {
    "red": ("red", "Rot"),
    "rust": ("rust-coloured", "Rostrot"),
    "ochre": ("ochre", "Ocker"),
    "green": ("green", "Grün"),
    "teal": ("teal", "Türkis"),
    "blue": ("blue", "Blau"),
    "purple": ("purple", "Lila"),
    "slate": ("grey", "Grau"),
    "red-brown": ("red-brown", "Rotbraun"),
    "rose": ("pink", "Rosa"),
    "brown": ("brown", "Braun"),
    "black": ("black", "Schwarz"),
    "dark brown": ("dark brown", "Dunkelbraun"),
    # From here on only a theme has them.
    "white": ("white", "Weiß"),
    "yellow": ("yellow", "Gelb"),
    "orange": ("orange", "Orange"),
    "light blue": ("light blue", "Hellblau"),
    "dark blue": ("dark blue", "Dunkelblau"),
    "light green": ("light green", "Hellgrün"),
    "dark green": ("dark green", "Dunkelgrün"),
    "dark red": ("dark red", "Dunkelrot"),
    "light pink": ("light pink", "Hellrosa"),
    "light grey": ("light grey", "Hellgrau"),
}
_HAIR: Final[dict[str, Words]] = {
    "blond": ("blond", "blond"),
    "ginger": ("red", "rot"),
    "brown": ("brown", "braun"),
    "black": ("black", "schwarz"),
    "grey": ("grey", "grau"),
    "white": ("white", "weiß"),
    "light brown": ("light brown", "hellbraun"),
}
"""The colours of hair and beard; the German word still needs its ending."""
_SHADES: Final = (
    *(("#E8572A", "red"), ("#C0392B", "red"), ("#E53935", "red"), ("#8B1A1A", "dark red"), ("#B5532F", "rust")),
    *(("#B7841C", "ochre"), ("#FBC02D", "yellow"), ("#FB8C00", "orange"), ("#43A047", "green")),
    *(("#A5D6A7", "light green"), ("#1B5E20", "dark green"), ("#1F9488", "teal"), ("#1E88E5", "blue")),
    *(("#336699", "blue"), ("#90CAF9", "light blue"), ("#1A2F6B", "dark blue"), ("#8E5BD8", "purple")),
    *(("#64748B", "slate"), ("#808080", "slate"), ("#C3C8CC", "light grey"), ("#D9567C", "rose")),
    *(("#F4A6C0", "light pink"), ("#8D6248", "brown"), ("#3E2723", "dark brown"), ("#3A3D44", "black")),
    *(("#111111", "black"), ("#2B2B38", "black"), ("#6A1B9A", "purple"), ("#FFFFFF", "white"), ("#F3EFE4", "white")),
)
"""A colour that has no name here is called by the nearest of these."""
HAIR_SHADES: Final = (
    *(("#EDB22F", "blond"), ("#D9622B", "ginger"), ("#8B5A2B", "brown"), ("#B5651D", "light brown")),
    *(("#35302F", "black"), ("#9AA0A6", "grey"), ("#ECEAE3", "white")),
)
BY_AGE: Final[dict[str, Words]] = {
    "baby": ("blond", "none"),
    "young": ("blond", "none"),
    "grown": ("light brown", "short"),
    "old": ("white", "long"),
}
"""The colour of the hair and the beard that come with an age (`BY_AGE` in `heinzel.ts`)."""
USUAL: Final = {
    "hat": "red",
    "shirt": "green",
    "trousers": "brown",
    "boots": "dark brown",
    "hat_kind": "pointed",
    "hair_style": "short",
    "pattern": "plain",
}
"""What every Heinzel wears until somebody chooses, as `heinzel.ts` draws it."""
_BORN: Final = {"age": "grown", "build": "regular"}
_BABY: Final = "baby"

_OTHERS: Final[dict[str, dict[str, Words]]] = {
    "beard": {
        "none": ("no beard", "kein Bart"),
        "short": ("a short beard", "kurzer Bart"),
        "medium": ("a medium beard", "mittellanger Bart"),
        "long": ("a long beard", "langer Bart"),
    },
    "age": {
        "baby": ("a baby", "e\x69n Baby"),
        "young": ("young", "jung"),
        "grown": ("grown up", "erwachsen"),
        "old": ("old", "alt"),
    },
    "build": {
        "slim": ("slim", "schlank"),
        "regular": ("neither slim nor round", "weder schlank noch rund"),
        "round": ("round", "rundlich"),
    },
    "hat_kind": {
        "pointed": ("a pointed hat", "Zipfelmütze"),
        "bobble": ("a knitted hat with a bobble", "Bommelmütze"),
        "cap": ("a peaked cap", "Schirmmütze"),
        "straw": ("a straw hat", "Strohhut"),
        "top-hat": ("a top hat", "Zylinder"),
        "none": ("no hat on", "ohne Hut"),
    },
    "hair_style": {
        "short": ("short hair", "kurzes Haar"),
        "long": ("long hair", "langes Haar"),
        "curls": ("curls", "Locken"),
        "braids": ("braids", "Zöpfe"),
    },
    "pattern": {
        "plain": ("a plain shirt", "Hemd ohne Muster"),
        "stripes": ("a striped shirt", "gestreiftes Hemd"),
        "dots": ("a dotted shirt", "gepunktetes Hemd"),
        "checks": ("a checked shirt", "kariertes Hemd"),
    },
}
ACCESSORIES: Final[dict[str, Words]] = {
    "umbrella": ("an umbrella", "Regenschirm"),
    "sunglasses": ("sunglasses", "Sonnenbrille"),
    "glasses": ("glasses", "Brille"),
    "scarf": ("a scarf", "Schal"),
    "feather": ("a feather", "Feder"),
}
CARRIED: Final = {"umbrella": "blue", "sunglasses": "black", "glasses": "black", "scarf": "red", "feather": "green"}
"""The colours of what it carries, which nobody chooses (`heinzel.ts`)."""


def _an(words: str) -> str:
    return f"{'an' if words[0] in 'aeiou' else 'a'} {words}"


def _coloured(part: str, colour: str) -> Words:
    english, german = _COLOURS[colour]
    match part:
        case "hat":
            return f"{_an(english)} hat", f"Mütze in {german}"
        case "shirt":
            return f"{_an(english)} shirt", f"Hemd in {german}"
        case "trousers":
            return f"{english} trousers", f"Hose in {german}"
        case _:
            return f"{english} boots", f"Stiefel in {german}"


def _word(part: str, value: str) -> Words:
    """One part alone."""
    if part in _OTHERS:
        return _OTHERS[part][value]
    if part == "hair":
        return f"{_HAIR[value][0]} hair", f"{_HAIR[value][1]}es Haar"
    return _coloured(part, value)


def _hat(kind: str, colour: str) -> Words:
    english, german = _COLOURS[colour] if colour else ("", "")
    if kind == "straw":
        return f"a straw hat with {_an(english)} band", f"Strohhut mit Band in {german}"
    if kind == "none":
        return _OTHERS["hat_kind"]["none"]
    of_it = _OTHERS["hat_kind"][kind]
    return f"{_an(english)} {of_it[0].removeprefix('a ')}", f"{of_it[1]} in {german}"


def _hair(style: str, colour: str) -> Words:
    english, german = _HAIR[colour]
    if style in {"curls", "braids"}:
        return f"{english} {style}", f"{german}e {_OTHERS['hair_style'][style][1]}"
    return f"{style} {english} hair", f"{_OTHERS['hair_style'][style][1].removesuffix(' Haar')} {german}es Haar"


def _shirt(pattern: str, colour: str) -> Words:
    english, german = _coloured("shirt", colour)
    if pattern == "plain":
        return f"{english} without a pattern", f"{german} ohne Muster"
    how, wie = _OTHERS["pattern"][pattern]
    return f"{_an(_COLOURS[colour][0])} {how.removeprefix('a ')}", f"{wie} in {_COLOURS[colour][1]}"


def choices(part: str) -> list[str]:
    """What `HeinzelAppearance` takes for one part, without the nothing that stands for the usual."""
    found = list[str]()
    for each in get_args(HeinzelAppearance.model_fields[part].annotation) or ():
        kind = getattr(each, "__value__", each)  # `Cloth` has a name of its own, and its colours stand behind that
        found += [str(one) for one in get_args(kind) or (kind,) if isinstance(one, str)]
    return [*dict.fromkeys(found)]


PARTS: Final = tuple(name for name in HeinzelAppearance.model_fields if name != "accessories")


@lru_cache(maxsize=1)
def looks() -> dict[str, dict[str, Words]]:
    """Every value of every part that can be chosen, each alone."""
    return {part: {value: _word(part, value) for value in choices(part)} for part in PARTS}


# What the person sees ---------------------------------------------------------------------------------------------


def _channels(colour: str) -> tuple[int, int, int]:
    digits = colour.removeprefix("#")
    digits = "".join(each * 2 for each in digits) if len(digits) == len("rgb") else digits
    red, green, blue = (int(digits[at : at + 2], 16) for at in (0, 2, 4))
    return red, green, blue


def name_of(colour: str, shades: tuple[tuple[str, str], ...] = _SHADES) -> str:
    """What somebody who sees `#rrggbb` calls it: the name of the nearest of the `shades`."""
    red, green, blue = _channels(colour)

    def far(shade: tuple[str, str]) -> float:
        r, g, b = _channels(shade[0])
        middle = (red + r) / 2  # the eye takes red, green and blue for unlike much
        return (2 + middle / 256) * (red - r) ** 2 + 4 * (green - g) ** 2 + (2 + (255 - middle) / 256) * (blue - b) ** 2

    return min(shades, key=far)[1]


def _theirs(dress: Dress | None, part: str) -> str:
    """What the theme makes of a part nobody chose; empty when it leaves it as it is."""
    colour = dress.colours.get(part) if dress is not None else None
    return name_of(colour) if colour else ""


def _seen(look: HeinzelAppearance, dress: Dress | None) -> dict[str, str]:
    """Each part as it is drawn; a hat that isn't there has no colour."""
    hair, beard = BY_AGE[look.age]
    kind = "none" if look.age == _BABY else look.hat_kind or USUAL["hat_kind"]
    return {
        "age": look.age,
        "build": look.build,
        "hat_kind": kind,
        "hat": "" if kind == "none" else look.hat or _theirs(dress, "hat") or USUAL["hat"],
        "hair": look.hair or hair,
        "hair_style": look.hair_style or USUAL["hair_style"],
        "beard": "none" if look.age == _BABY else look.beard or beard,
        "shirt": look.shirt or _theirs(dress, "shirt") or USUAL["shirt"],
        "pattern": look.pattern or USUAL["pattern"],
        "trousers": look.trousers or USUAL["trousers"],
        "boots": look.boots or USUAL["boots"],
    }


def _carried(look: HeinzelAppearance, dress: Dress | None) -> list[str]:
    """What it carries, with its colours, in English."""
    scarf = _COLOURS[_theirs(dress, "scarf") or CARRIED["scarf"]][0]
    # On a green hat a green feather would not be seen.
    feather = "golden" if look.hat in {"green", "teal"} and _seen(look, dress)["hat"] else CARRIED["feather"]
    colours = {
        "umbrella": f"a {CARRIED['umbrella']} umbrella",
        "sunglasses": f"{CARRIED['sunglasses']} sunglasses",
        "glasses": f"glasses with {CARRIED['glasses']} rims",
        "scarf": f"{_an(scarf)} scarf with light stripes",
        "feather": f"a {feather} feather",
    }
    worn: list[str] = [each for each in ACCESSORIES if each in look.accessories]
    said = [colours[each] for each in worn]
    if dress is not None and dress.snow and "scarf" not in worn:
        said.append(f"{colours['scarf']} that the app's theme puts on")
    return said


def whole_look(look: HeinzelAppearance, dress: Dress | None = None, *, brief: bool = False) -> str:
    """All of how it looks, in English, for the model; a star stands behind what nobody chose.

    `brief`: one line of a list of many, without the stars and what is the same on nearly everybody.
    """
    seen, chosen = _seen(look, dress), {part for part in PARTS if getattr(look, part) != _BORN.get(part)}
    baby, layers = look.age == _BABY, dress.layers if dress is not None else frozenset[str]()
    hat, on_it = "no hat because a baby wears none" if baby else _hat(seen["hat_kind"], seen["hat"])[0], ""
    if seen["hat_kind"] == "pointed":
        on_it += " with snow on it" if dress is not None and dress.snow else ""
        on_it += " (the app's theme draws a picture of its own over it)" if f"hat-{look.age}" in layers else ""
    over = (
        " (the app's theme draws clothes of its own over shirt and trousers)" if f"outfit-{look.age}" in layers else ""
    )
    beard = "no beard" if seen["beard"] == "none" else f"a {seen['beard']} {_HAIR[seen['hair']][0]} beard"
    said: list[tuple[str, tuple[str, ...], str]] = [
        (hat, () if baby else ("hat", "hat_kind"), on_it),
        (_hair(seen["hair_style"], seen["hair"])[0], ("hair", "hair_style"), ""),
        (beard, () if baby else ("beard",), ""),
        (_shirt(seen["pattern"], seen["shirt"])[0], ("shirt", "pattern"), ""),
        *([] if brief else [("a brown belt with a golden buckle", (), "")]),  # nobody can choose it
        (_word("trousers", seen["trousers"])[0], ("trousers",), ""),
        (_word("boots", seen["boots"])[0], ("boots",), over),
        *((_word(part, seen[part])[0], (part,), "") for part in _BORN if part == "age" or part in chosen or not brief),
    ]
    usual = [not brief and bool(parts) and not chosen & set(parts) for _, parts, _ in said]
    words = [f"{text}{'*' if star else ''}{more}" for (text, _, more), star in zip(said, usual, strict=True)]
    beside = _carried(look, dress) or ([] if brief else ["nothing else on or in hand"])
    return f"{', '.join([*words, *beside])}{' (* the usual: nobody chose it)' if any(usual) else ''}"


# What is different ------------------------------------------------------------------------------------------------


_NOT_SEEN: Final[tuple[Words, ...]] = (
    ("(not seen on a baby)", "(bei einem Baby nicht zu sehen)"),
    ("(not seen while no hat is on)", "(ohne Hut nicht zu sehen)"),
)


_UNDER: Final[Words] = ("(under what the app's theme draws)", "(verdeckt vom Theme der App)")
"""The theme's own hat or clothes lie over it: little of it is seen, or nothing."""
_OVER: Final = {"hat": ("hat", "hat_kind"), "outfit": ("shirt", "pattern", "trousers")}
"""What each of a theme's own pictures lies over."""
_SCARF: Final[tuple[Words, Words]] = (
    ("a scarf (the app's theme puts one on anyway)", "Schal (das Theme der App zieht ohnehin einen an)"),
    (
        "without a scarf of its own (the app's theme still puts one on)",
        "ohne eigenen Schal (das Theme der App zieht weiter einen an)",
    ),
)
"""Put on and taken off where the theme dresses everybody in one: the picture stays the same."""


def _with(words: Words, more: Words) -> Words:
    return f"{words[0]} {more[0]}", f"{words[1]} {more[1]}"


def _covered(look: HeinzelAppearance, dress: Dress | None) -> frozenset[str]:
    """The parts that a picture of the theme lies over; a hat of its own is drawn only on a pointed one."""
    if dress is None:
        return frozenset()
    pointed = _seen(look, dress)["hat_kind"] == "pointed"
    over = [each for each in _OVER if f"{each}-{look.age}" in dress.layers and (each != "hat" or pointed)]
    return frozenset(part for each in over for part in _OVER[each])


def _hidden(was: HeinzelAppearance, look: HeinzelAppearance, dress: Dress | None) -> Iterator[Words]:
    """What was chosen anew and can't be seen on this one.

    Yields:
        Each with the reason.
    """
    baby = look.age == _BABY
    if not baby and _seen(look, dress)["hat_kind"] != "none":
        return
    for part in ("hat", "hat_kind", "beard") if baby else ("hat",):
        before, value = (getattr(each, part) or USUAL.get(part, "none") for each in (was, look))
        if value not in {"none", before}:
            words, why = _word(part, value), _NOT_SEEN[0 if baby else 1]
            yield f"{words[0]} {why[0]}", f"{words[1]} {why[1]}"


def _pair(new: set[str], first: str, second: str, both: Words, seen: Mapping[str, str]) -> Iterator[Words]:
    """Two parts that are one thing to look at, such as the colour and the kind of a hat.

    Yields:
        Nothing, the one that is different, or both in one.
    """
    if {first, second} <= new:
        yield both
    elif found := new & {first, second}:
        [part] = found
        yield _word(part, seen[part])


def differs(was: HeinzelAppearance, look: HeinzelAppearance, dress: Dress | None = None) -> list[Words]:
    """What somebody who sees both finds different about `look`, and what is chosen anew but not seen on it."""
    before, now = _seen(was, dress), _seen(look, dress)
    new = {part for part, value in now.items() if value != before[part]}
    covered = _covered(look, dress)

    def drawn(part: str, words: Iterable[Words]) -> list[Words]:
        return [_with(each, _UNDER) if part in covered else each for each in words]

    said = [_word(part, now[part]) for part in ("age", "build") if part in new]
    kind, colour = now["hat_kind"], now["hat"]
    if kind == "none":
        said += [_hat(kind, colour)] if "hat_kind" in new else []
    elif "hat" in new and kind != "pointed":  # a straw hat has it as its band, and a cylinder is no cap
        said.append(_hat(kind, colour))
    else:
        said += drawn("hat", _pair(new, "hat", "hat_kind", _hat(kind, colour), now))
    said += _pair(new, "hair", "hair_style", _hair(now["hair_style"], now["hair"]), now)
    said += [_word("beard", now["beard"])] if "beard" in new else []
    said += drawn("shirt", _pair(new, "shirt", "pattern", _shirt(now["pattern"], now["shirt"]), now))
    for part in ("trousers", "boots"):
        said += drawn(part, [_word(part, now[part])] if part in new else [])
    themed = dress is not None and dress.snow
    said += [_put_on(each, themed=themed) for each in look.accessories if each not in was.accessories]
    said += [_without(each, themed=themed) for each in was.accessories if each not in look.accessories]
    return [*said, *_hidden(was, look, dress)]


def _put_on(accessory: str, *, themed: bool = False) -> Words:
    return _SCARF[0] if themed and accessory == "scarf" else ACCESSORIES[accessory]


def _without(accessory: str, *, themed: bool = False) -> Words:
    if themed and accessory == "scarf":
        return _SCARF[1]
    english, german = ACCESSORIES[accessory]
    return f"without {english}", f"ohne {german}"


_UNSEEN: Final = ("something that can't be seen now", "etwas, das man jetzt nicht sieht")


def look_words(look: HeinzelAppearance, was: HeinzelAppearance, language: str = "", dress: Dress | None = None) -> str:
    """What is different about a `look` beside the one before, in one line; empty when nothing is."""
    at = 1 if language == "German" else 0
    if new := differs(was, look, dress):
        return ", ".join(each[at] for each in new)
    # It looks the same, but somebody chose now what was the usual, or the other way round.
    seen = _seen(look, dress)
    chosen = [part for part in PARTS if getattr(look, part) != getattr(was, part)]
    said = ", ".join(_word(part, seen[part])[at] for part in chosen if seen[part])
    return said or (_UNSEEN[at] if look != was else "")


@lru_cache(maxsize=1)
def known_words() -> dict[str, tuple[str, Words]]:
    """Everything `look_words` can say, by its English words, with the part it is about: a change is kept in English."""
    known = dict[str, tuple[str, Words]]()
    said = [("hat_kind", _hat(kind, colour)) for kind in choices("hat_kind") for colour in _COLOURS]
    said += [("hair", _hair(style, colour)) for style in choices("hair_style") for colour in _HAIR]
    said += [("pattern", _shirt(pattern, colour)) for pattern in choices("pattern") for colour in _COLOURS]
    said += [("hair", _word("hair", colour)) for colour in _HAIR]
    said += [("accessories", words) for each in ACCESSORIES for words in (ACCESSORIES[each], _without(each))]
    said += [(part, _word(part, value)) for part, values in _OTHERS.items() for value in values]
    said += [(part, _coloured(part, colour)) for part in ("hat", "shirt", "trousers", "boots") for colour in _COLOURS]
    said += [("accessories", words) for words in _SCARF]
    said += [(part, _with(words, _UNDER)) for part, words in said if part in {"hat", "hat_kind", *_OVER["outfit"]}]
    for part, words in said:
        known[words[0]] = part, words
        if part in {"hat", "hat_kind", "beard"} and not words[0].endswith(_UNDER[0]):
            known |= {f"{words[0]} {en}": (part, (f"{words[0]} {en}", f"{words[1]} {de}")) for en, de in _NOT_SEEN}
    return known


# What was wished --------------------------------------------------------------------------------------------------

AS_BORN: Final = "usual"
"""What a tool takes for “as every new one has it”."""
_AS_BORN: Final = frozenset({AS_BORN, "default", "normal", "standard", "original", "üblich", "wie immer"})
_AS_LONG: Final = 3
"""So many letters a word has to have to name a value: “in” and “a” name nothing."""
_SPELLED: Final = {"gray": "grey", "orange": "rust", "gold": "ochre", "yellow": "ochre"}
NOT_ITS_SCARF: Final = (
    "Nothing was changed: that scarf is no choice of anybody, the app's theme puts it on every Heinzel. Say so, and "
    "that your person can choose another theme in Settings, under Appearance"
)
NOT_DRAWN: Final = (
    "That is all there is to choose. `hat` is the hat's colour, on a straw hat its band; a baby has no hat. "
    "There is no skirt or dress, no jewellery, no flower or bell or other thing on the hat but a feather, no picture "
    "or writing on a shirt, no pet. If they wish for something that isn't here, take the nearest there is and say in "
    "one short sentence what you left out. Only another theme of the app takes away what its theme puts on or draws "
    "over: your person chooses it in Settings, under Appearance."
)
"""What nobody can wear yet; the renderer (`web/src/components/heinzel.ts`) has no part for it."""


def look_schema(says: str) -> "dict[str, JsonValue]":
    """How a tool takes a look: every part that can be drawn."""
    parts: dict[str, JsonValue] = {part: {"type": "string", "enum": [*choices(part), AS_BORN]} for part in PARTS}
    parts["accessories"] = {
        "type": "object",
        "properties": {each: {"type": "boolean"} for each in ACCESSORIES},
        "additionalProperties": False,
        "description": "true puts it on, false takes it off; what you don't name stays as it is.",
    }
    return {
        "type": "object",
        "properties": parts,
        "additionalProperties": False,
        "description": f"{says} `{AS_BORN}` is a part as every new one has it. {NOT_DRAWN}",
    }


def _value(part: str, said: str) -> str | None:
    """The value a word means: one of the closed list, or a colour as somebody says it, in English or in German."""
    word = " ".join(said.casefold().split())
    if word in choices(part):
        return word
    if word in _AS_BORN:
        return _BORN.get(part)
    asked: list[str] = re.findall(r"[\w-]+", word)
    wanted = [_SPELLED.get(each, each) for each in asked]
    told = {value: re.findall(r"[\w-]+", " ".join(words).casefold()) for value, words in looks()[part].items()}
    same = [value for value, words in told.items() if {*wanted} <= {*words}]
    near = same or [v for v, words in told.items() if all(any(_alike(one, each) for each in words) for one in wanted)]
    return near[0] if len(near) == 1 else said


def _alike(one: str, other: str) -> bool:
    """Whether one is the other with an ending: grau and graues, blaue and blau."""
    short, long = sorted((one, other), key=len)
    return len(short) >= _AS_LONG and long.startswith(short) and len(long) - len(short) <= len("es")


def _worn(said: "JsonValue", today: HeinzelAppearance) -> "JsonValue":
    """The things it carries after a wish that puts some on and takes others off; a list is all of them."""
    if not isinstance(said, dict):
        return said
    worn = dict.fromkeys(today.accessories, True) | said
    return [each for each in dict.fromkeys([*ACCESSORIES, *worn]) if worn.get(each)]


def wished(said: "Mapping[str, JsonValue]", today: HeinzelAppearance) -> "dict[str, JsonValue]":
    """A look as a model said it, in the values of the record; what is none stays as it is, and is refused there."""
    look: dict[str, JsonValue] = {
        part: _value(part, value) if part in PARTS and isinstance(value, str) else value
        for part, value in said.items()
        if part not in ACCESSORIES
    }
    if loose := {part: value for part, value in said.items() if part in ACCESSORIES}:
        beside = look.get("accessories")
        look["accessories"] = loose | (beside if isinstance(beside, dict) else {})
    if "accessories" in look:
        look["accessories"] = _worn(look["accessories"], today)
    if look.get("hat") and "hat_kind" not in look and today.hat_kind == "none":
        look["hat_kind"] = None  # who wants a blue hat wants to see one
    return look


def new_in(
    today: HeinzelAppearance, said: "Mapping[str, JsonValue]", dress: Dress | None = None
) -> "dict[str, JsonValue]":
    """What of a wish can't be seen today: the usual hat is a red one, so “a red hat” is there already.

    Raises:
        HeinzelError: If all of it is to take off the scarf of the theme; the text is for the model.
        ValidationError: If a part or a value of it can't be drawn.
    """
    look = wished(said, today)
    all_of_it = HeinzelAppearance.model_validate(today.model_dump() | look)
    aged = today.model_copy(update={"age": all_of_it.age})

    def is_new(part: str) -> bool:
        if part == "age":
            return all_of_it.age != today.age
        if dress is not None and part in dress.colours and (getattr(today, part) is None) != (look[part] is None):
            return True  # the theme's own blue is hardly the blue that can be chosen
        return bool(differs(aged, aged.model_copy(update={part: getattr(all_of_it, part)}), dress))

    new = {part: value for part, value in look.items() if is_new(part)}
    if not new and dress is not None and dress.snow and _scarf_off(said) and "scarf" not in today.accessories:
        raise HeinzelError(NOT_ITS_SCARF)
    return new


ON_NO_BABY: Final = "A baby has no beard and no hat, so none was put on: that takes another age."
"""Why a wish for one of these is not kept, for the model."""


def never_seen(today: HeinzelAppearance, said: "Mapping[str, JsonValue]") -> frozenset[str]:
    """The parts of a wish that nobody could see on this one with the age that is wished along with them."""
    look = wished({part: value for part, value in said.items() if part == "age"}, today)
    baby = look.get("age", today.age) == _BABY
    return frozenset(said.keys() & {"beard", "hat", "hat_kind"}) if baby else frozenset()


def _scarf_off(said: "Mapping[str, JsonValue]") -> bool:
    worn = said.get("accessories")
    return said.get("scarf") is False or (isinstance(worn, dict) and worn.get("scarf") is False)


__all__ = [
    "ACCESSORIES",
    "AS_BORN",
    "BY_AGE",
    "CARRIED",
    "HAIR_SHADES",
    "NOT_DRAWN",
    "ON_NO_BABY",
    "PARTS",
    "USUAL",
    "Dress",
    "Words",
    "choices",
    "differs",
    "known_words",
    "look_schema",
    "look_words",
    "looks",
    "name_of",
    "never_seen",
    "new_in",
    "whole_look",
    "wished",
]
