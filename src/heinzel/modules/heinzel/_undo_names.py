"""Which change the words of an "undo" name, and which part of it (ADR 0220).

A person says "undo the time", "undo the glasses" or "Nimm das blaue Hemd zurück". A change has the names of its parts,
in English and in German, and what it brought; those tell. What it replaced tells nothing, for who undoes the blue
shirt wants it gone and not back. And the words of a new job name it only by its title: its task may speak of anything.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._look_words"]

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Final

from heinzel.modules.heinzel._look_words import ACCESSORIES, USUAL, looks

_LOOK: Final = "look."
_AS_LONG: Final = 4
"""So many letters at the beginning make two words the same one: “funnier” and “funny”."""
_NAMED, _BROUGHT, _ABOUT = 5, 4, 1
"""What one word counts: the name of a part, something the change brought, and whom or which job it is about."""
_TIME: Final = "time times hour hours clock zeit zeiten uhrzeit uhrzeiten uhr"
_DAYS: Final = "day days weekday weekdays tag tage wochentag wochentage"
_NAMES: Final[Mapping[str, frozenset[str]]] = {
    part: frozenset(names.split())
    for part, names in {
        "role": "role purpose tone rolle tonfall aufgabe",
        "name": "name names called namen heißt heißen",
        "tags": "tag tags stichwort stichworte schlagwort schlagworte",
        "title": "name title called namen titel heißt heißen",
        "task": "task words wording text aufgabe auftrag wortlaut",
        "tell": "notification notifications notify notice alert alerts tell mitteilung mitteilungen benachrichtigung "
        "benachrichtigungen meldung meldungen",
        "thinking": "thinking think thinks deep effort denken nachdenken gründlichkeit",
        "effort": "thinking think thinks effort denken nachdenken gründlichkeit",
        "model": "model ai modell ki",
        "skill": "skill skills fähigkeit",
        "today": "today heute",
        "state": "pause paused break pausiert pausieren",
        "called": "name title called namen titel",
        "place": "place widget platz ort",
        "size": "size größe",
        "order": "order place reihenfolge platz",
        "look.age": "age alter",
        "look.build": "build figure figur statur",
        "look.beard": "beard shave shaved bart rasiert rasur",
        "look.hat": "hat hats hut mütze",
        "look.hat_kind": "hat hats hut mütze",
        "look.hair": "hair hairstyle haircut haar haare frisur",
        "look.hair_style": "hair hairstyle haircut haar haare frisur",
        "look.shirt": "shirt hemd",
        "look.pattern": "shirt pattern hemd muster",
        "look.trousers": "trousers pants hose",
        "look.boots": "boots shoes stiefel schuhe",
        "look.umbrella": "umbrella regenschirm schirm",
        "look.sunglasses": "sunglasses sonnenbrille",
        "look.glasses": "glasses spectacles brille",
        "look.scarf": "scarf schal",
        "look.feather": "feather feder",
    }.items()
}
"""How people call each part, in English and in German."""
_WHOLE_LOOK: Final = frozenset(
    ["look", "looks", "outfit", "clothes", "appearance", "aussehen", "kleidung", "klamotten"]
)
_ONLY_ITS_NAME: Final = frozenset({"tell", "today", "state", "thinking"})
"""What stands there is said in hz's words, such as "a notification every time": those name no change."""
_SAYS_NOTHING: Final = frozenset(
    [
        "a",
        "an",
        "the",
        "with",
        "without",
        "no",
        "and",
        "in",
        "on",
        "at",
        "of",
        "it",
        "is",
        "every",
        "day",
        "from",
        "to",
        "only",
        "when",
        "asked",
        "neither",
        "nor",
        "ein",
        "eine",
        "mit",
        "ohne",
        "kein",
        "weder",
        "noch",
    ]
)
_WEEK: Final = {
    said: day
    for day, names in {
        "mon": "mon monday mondays montag montags",
        "tue": "tue tuesday tuesdays dienstag dienstags",
        "wed": "wed wednesday wednesdays mittwoch mittwochs",
        "thu": "thu thursday thursdays donnerstag donnerstags",
        "fri": "fri friday fridays freitag freitags",
        "sat": "sat saturday saturdays samstag samstags sonnabend",
        "sun": "sun sunday sundays sonntag sonntags",
    }.items()
    for said in names.split()
}
_CLOCK: Final = re.compile(
    r"\b(?P<hour>[01]?\d|2[0-4])(?:[:.](?P<minutes>[0-5]\d)(?!\d))?\s*(?P<half>am|pm|uhr|o.?clock)?(?!\w)"
)


_NO_NAME: Final = frozenset(
    {
        *("undo", "revert", "take", "back", "that", "it", "this", "the", "a", "an", "last", "latest", "change"),
        *("changes", "please", "again", "of", "to", "my", "your", "and", "rückgängig", "mach", "mache", "nimm"),
        *("for", "me", "für", "mich", "once", "more", "noch", "einmal", "mal", "nochmal"),
        *("zurück", "das", "die", "der", "den", "es", "letzte", "letzten", "änderung", "bitte", "wieder"),
    }
)
"""Words that say no more than "undo" does."""


@dataclass(frozen=True, slots=True)
class Part:
    """One thing that a change made different."""

    fine: str
    """What it is, such as `when` or `look.shirt`."""
    names: frozenset[str]
    brought: frozenset[str] = frozenset()
    replaced: frozenset[str] = frozenset()


def _hour(found: "re.Match[str]") -> str:
    """A time of the day as hz writes it: "7 pm", "19 Uhr" and "19:00" are one."""
    minutes, half = found["minutes"], found["half"] or ""
    if minutes is None and not half:
        return found[0]
    hour = int(found["hour"]) % 24
    if half in {"am", "pm"}:
        hour = hour % 12 + (12 if half == "pm" else 0)
    return f" {hour:02}:{minutes or '00'} "


def spoken(text: str) -> set[str]:
    """The words of a text; a time of the day and a weekday are one word, however they are said."""
    said: list[str] = re.findall(r"\d\d:\d\d|\w+", _CLOCK.sub(_hour, text.casefold()))
    return {_WEEK.get(each, each) for each in said}


def naming(words: str) -> set[str]:
    """Those of the `words` that name something."""
    return spoken(words) - _NO_NAME


def same(one: str, other: str) -> bool:
    """Whether two words are one with another ending: “funnier” and “funny”, “rote” and “rot”."""
    if one == other:
        return True
    if one[0].isdigit() or other[0].isdigit():
        clock, hour = sorted((one, other), key=len, reverse=True)
        return clock.endswith(":00") and hour.isdigit() and int(hour) == int(clock[:2])
    short, long = sorted((one, other), key=len)
    if len(short) >= _AS_LONG and one[:_AS_LONG] == other[:_AS_LONG]:
        return True
    return len(short) == _AS_LONG - 1 and long.startswith(short) and long[len(short) :] in {"e", "er", "es", "en", "em"}


def _in(word: str, among: Iterable[str]) -> bool:
    return any(same(word, each) for each in among)


@lru_cache(maxsize=512)
def _worn(part: str, value: str) -> frozenset[str]:
    """The words of one value of a look, without the thing itself: "blue" and "blau" of a blue shirt."""
    words = looks().get(part, {}).get(value, ("", ""))
    return frozenset(spoken(" ".join(words)) - _SAYS_NOTHING - _NAMES[f"{_LOOK}{part}"])


def _when(was: Any, now: Any) -> frozenset[str]:  # noqa: ANN401 - a `JobWhen`, or none
    """What of its times is different: the time of the day, the days, or both."""
    clock = [
        (each.times, each.every_minutes, each.first, each.last) if each is not None else None for each in (was, now)
    ]
    days = [(each.days, getattr(each, "but", None)) if each is not None else None for each in (was, now)]
    names = [text for text, (a, b) in ((_TIME, clock), (_DAYS, days)) if a != b]
    return frozenset(" ".join(names or [_TIME, _DAYS]).split())


def _said(was: str, now: str) -> tuple[frozenset[str], frozenset[str]]:
    """What a text brought, and what it replaced; one that was taken away is named by its own words."""
    before, after = spoken(was) - _SAYS_NOTHING, spoken(now) - _SAYS_NOTHING
    return (frozenset(after - before), frozenset(before - after)) if after else (frozenset(before), frozenset())


type Said = Mapping[Any, tuple[Any, str]]


def part(fine: str, before: Said, after: Said) -> Part:
    """What `fine` was and is, in the words that name it."""
    if fine.startswith(_LOOK):
        which, (was, now) = fine.removeprefix(_LOOK), (each["look"][0] for each in (before, after))
        if which in ACCESSORIES:
            return Part(fine, _NAMES[fine])
        then, today = (str(getattr(each, which) or USUAL.get(which, "")) for each in (was, now))
        brought, replaced = _worn(which, today), _worn(which, then)
        return Part(fine, _NAMES[fine], brought - replaced, replaced - brought)
    was, now = before.get(fine, (None, "")), after.get(fine, (None, ""))
    names = _when(was[0], now[0]) if fine == "when" else _NAMES.get(fine, frozenset())
    if fine in _ONLY_ITS_NAME or fine == "look":
        return Part(fine, names or _WHOLE_LOOK)
    return Part(fine, names, *_said(was[1], now[1]))


def came(title: str, *, back: bool = False) -> Part:
    """A job or the like that came or went: only its title names it. `back`: it is there no more."""
    return Part("gone" if back else "made", frozenset({"job"}), frozenset(spoken(title) - _SAYS_NOTHING))


def fits(parts: Iterable[Part], about: str, words: Iterable[str]) -> int:
    """How well `words` name a change with these `parts`; `about`: whose it is, and of which job. 0: not at all."""
    parts, whose, found, brought, replaced = tuple(parts), spoken(about), 0, False, False
    look = any(each.fine.startswith(_LOOK) for each in parts)
    for word in words:
        if any(_in(word, each.names) for each in parts) or (look and word in _WHOLE_LOOK):
            found += _NAMED
        elif any(_in(word, each.brought) for each in parts):
            found, brought = found + _BROUGHT, True
        elif any(_in(word, each.replaced) for each in parts):
            replaced = True
        elif _in(word, whose):
            found += _ABOUT
    return 0 if replaced and not brought else found


def named_parts(parts: Iterable[Part], words: Iterable[str]) -> frozenset[str]:
    """Which of the `parts` these words mean; empty when they mean the whole change.

    "The blue shirt" is the shirt as it is seen, its pattern too; "the dots" are the pattern alone.
    """
    parts, words = tuple(parts), {*words}
    if words & _WHOLE_LOOK:
        named = {each.fine for each in parts if each.fine.startswith(_LOOK)}
    else:
        by_name = [each for each in parts if any(_in(word, each.names) for word in words)]
        left = {word for word in words if not any(_in(word, {*each.names, *each.brought}) for each in by_name)}
        by_value = [each for each in parts if any(_in(word, each.brought) for word in left)]
        named = {each.fine for each in (*by_name, *by_value)}
        if "look.hat_kind" in named:  # a blue cap is one thing
            named |= {each.fine for each in parts if each.fine == "look.hat"}
    return frozenset() if len(named) == len(parts) else frozenset(named)


__all__ = ["Part", "came", "fits", "named_parts", "naming", "part", "same", "spoken"]
