"""Which change the words of an "undo" name, and which part of it (ADR 0220).

A person says "undo the time", "undo the glasses" or "Nimm das blaue Hemd zurück". A change has the names of its parts,
in English and in German, and what it brought; those tell. What it replaced tells nothing, for who undoes the blue
shirt wants it gone and not back. And the words of a new job name it only by its title: its task may speak of anything.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._look_words",
    "heinzel.modules.heinzel._undo_vocabulary",
    "heinzel.modules.heinzel._when_parts",
]

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final

from heinzel.modules.heinzel._look_words import ACCESSORIES, USUAL, looks
from heinzel.modules.heinzel._undo_vocabulary import (
    COLOURED,
    HAIR_STYLE,
    OUTFIT,
    STYLE,
    STYLED,
    WORN,
    coloured,
    named_by,
    of_value,
    said_of,
    same,
)
from heinzel.modules.heinzel._when_parts import CLOCK, DAYS, WHEN

_LOOK: Final = "look."
_NAMED, _BROUGHT, _ABOUT = 5, 4, 1
"""What one word counts: the name of a part, something the change brought, and whom or which job it is about."""
_TIME: Final = "time times hour hours clock zeit zeiten uhrzeit uhrzeiten uhr"
_DAYS: Final = "day days weekday weekdays tag t\x61ge wochentag wochentage"
_OF_TIMES: Final = frozenset(f"{_TIME} {_DAYS}".split())
_NAMES: Final[Mapping[str, frozenset[str]]] = {
    part: frozenset(names.split())
    for part, names in {
        "role": "role purpose tone rolle tonfall aufgabe",
        "name": "name names called namen heißt heißen",
        "tags": "tag tags stichwort stichworte schlagwort schlagworte",
        "title": "name title called namen t\x69tel heißt heißen",
        "task": "task words wording text aufgabe auftrag wortlaut",
        "tell": "notification notifications notify notice alert alerts tell mitteilung mitteilungen benachrichtigung "
        "benachrichtigungen meldung meldungen",
        "thinking": "thinking think thinks deep effort denken nachdenken gründlichkeit",
        "effort": "thinking think thinks effort denken nachdenken gründlichkeit",
        "model": "model ai mod\x65ll ki",
        "runs_on": "model ai mod\x65ll ki",
        "with_sound": "sound sounds",
        "skill": "skill skills fähigkeit",
        "today": "today heute",
        "state": "pause paused break pausiert pausieren",
        "called": "name title called namen t\x69tel",
        "place": "place widget platz ort",
        "size": "size größe",
        "reach": "distance radius",
        "order": "order place reihenfolge platz",
    }.items()
}
"""How people call each part but those of a look (`_undo_vocabulary`), in English and in German."""
_ONLY_ITS_NAME: Final = frozenset({"tell", "with_sound", "today", "state", "thinking"})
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
        "e\x69n",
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
_AND: Final = re.compile(r"(?i),|;|\+|&|\b(?:and|und|sowie)\b")
"""What stands between two things that are named."""
_CAP, _CAP_COLOUR = f"{_LOOK}hat_kind", f"{_LOOK}hat"
_NOON: Final = {"noon": "12:00", "midday": "12:00", "midnight": "00:00"}


@dataclass(frozen=True, slots=True)
class Part:
    """One thing that a change made different."""

    fine: str
    """What it is, such as `when` or `look.shirt`."""
    names: frozenset[str]
    brought: frozenset[str] = frozenset()
    replaced: frozenset[str] = frozenset()
    says: str = ""
    """What it is now in hz's own words, for a part of a look."""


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
    return {_NOON.get(each, _WEEK.get(each, each)) for each in said}


def naming(words: str) -> set[str]:
    """Those of the `words` that name something."""
    return spoken(words) - _NO_NAME


def _in(word: str, among: Iterable[str]) -> bool:
    return any(same(word, each) for each in among)


def _said(was: str, now: str) -> tuple[frozenset[str], frozenset[str]]:
    """What a text brought, and what it replaced; one that was taken away is named by its own words."""
    before, after = spoken(was) - _SAYS_NOTHING, spoken(now) - _SAYS_NOTHING
    return (frozenset(after - before), frozenset(before - after)) if after else (frozenset(before), frozenset())


type Said = Mapping[Any, tuple[Any, str]]


def _of_look(fine: str, before: Said, after: Said) -> Part:
    which, (was, now) = fine.removeprefix(_LOOK), (each["look"][0] for each in (before, after))
    if which in ACCESSORIES:
        on = which in now.accessories
        return Part(fine, WORN[fine], says=ACCESSORIES[which][0] if on else f"without {ACCESSORIES[which][0]}")
    then, today = (str(getattr(each, which) or USUAL.get(which, "")) for each in (was, now))
    brought, replaced = of_value(which, today), of_value(which, then)
    says = looks().get(which, {}).get(today, ("", ""))[0]
    return Part(fine, WORN[fine], brought - replaced, replaced - brought, says)


def _of_when(fine: str, was: str, now: str) -> Part:
    """The time of the day or the days alone, each with those words of the times that are its own."""
    brought, replaced = (
        frozenset(each for each in said if fine == WHEN or (each in _WEEK) is (fine == DAYS))
        for said in _said(was, now)
    )
    names = {CLOCK: _TIME, DAYS: _DAYS}.get(fine, f"{_TIME} {_DAYS}")
    return Part(fine, frozenset(names.split()), brought, replaced)


def parts_of(touches: Iterable[str], before: Said, after: Said) -> tuple[Part, ...]:
    """What each of these was and is, in the words that name it."""
    return tuple(_part(fine, before, after) for fine in sorted(touches))


def _part(fine: str, before: Said, after: Said) -> Part:
    if fine.startswith(_LOOK):
        return _of_look(fine, before, after)
    (_, was), (_, now) = (each.get(WHEN if fine in {CLOCK, DAYS} else fine, (None, "")) for each in (before, after))
    if fine in {WHEN, CLOCK, DAYS}:
        return _of_when(fine, was, now)
    if fine in _ONLY_ITS_NAME or fine == "look":
        return Part(fine, _NAMES.get(fine, OUTFIT))
    return Part(fine, _NAMES.get(fine, frozenset()), *_said(was, now))


def came(title: str, *, back: bool = False) -> Part:
    """A job or the like that came or went: only its title names it. `back`: it is there no more."""
    return Part("gone" if back else "made", frozenset({"job"}), frozenset(spoken(title) - _SAYS_NOTHING))


# What the words mean --------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Phrase:
    """What stands between two “and”: which parts of a look it names, and how it says they are."""

    words: frozenset[str]
    named: Mapping[str, frozenset[str]]
    """Each word that is the name of a part, with the parts it can mean here: “hair colour” is not its style."""
    values: Mapping[str, frozenset[str]]
    """Each word that says how a part looks, with the parts of those that are named it can be said of."""

    def without(self, words: Iterable[str]) -> "Phrase":
        """The same without these words."""
        return _phrase(self.words - {*words})


def _phrase(words: frozenset[str]) -> Phrase:
    named, colour, style = dict[str, frozenset[str]](), False, bool(words & STYLE)
    for word in words:
        its, of = coloured(word)
        colour = colour or its
        if found := named_by(of or word) if of or not its else frozenset[str]():
            named[word] = found
    for side in [*([COLOURED] if colour else []), *([STYLED] if style else [])]:
        named = {word: (parts & side) or parts for word, parts in named.items()}
    if colour and not any(parts & COLOURED for parts in named.values()):
        named["colour"] = COLOURED
    if words & {"style", "st\x69l"} and not any(parts & STYLED for parts in named.values()):
        named["style"] = frozenset([HAIR_STYLE])
    # “The shirt pattern”: of two words for one thing the closer one counts.
    named = {word: min((each for each in named.values() if each <= parts), key=len) for word, parts in named.items()}
    of_them = frozenset(part for parts in named.values() for part in parts)
    values = {word: parts & of_them if named else parts for word in words if (parts := said_of(word))}
    return Phrase(words, named, {word: parts for word, parts in values.items() if parts})


def phrases(text: str) -> tuple[Phrase, ...]:
    """What a text means, phrase by phrase."""
    return tuple(_phrase(frozenset(said)) for each in _AND.split(text) if (said := naming(each)))


def telling(words: Iterable[str]) -> set[str]:
    """Those of the `words` that name a part or a value of a look, however short: “hat”, “rot”."""
    return {word for word in words if named_by(word) or said_of(word)}


@dataclass(frozen=True, slots=True)
class Fit:
    """How well a change is meant."""

    score: int = 0
    """0: not at all."""
    parts: frozenset[str] = frozenset()
    """Those of its parts that the words told."""


def fits(parts: Iterable[Part], about: str, said: Iterable[Phrase]) -> Fit:
    """How well a change with these `parts` is meant by all of what is `said`; `about`: whose it is, of which job.

    What names a thing to wear has to be in the change, whatever else fits: “the blue shirt” is no blue trousers, and
    “the black hair” no curls.
    """
    known, whose, score, found = {each.fine: each for each in parts}, spoken(about), 0, set[str]()
    for phrase in said:
        one = _fit(known, whose, phrase)
        if one is None:
            return Fit()
        score, found = score + one.score, found | one.parts
    return Fit(score, frozenset(found))


def _fit(known: Mapping[str, Part], whose: set[str], phrase: Phrase) -> Fit | None:
    """How well one phrase means it; None when it names something else."""
    look = {fine for fine in known if fine.startswith(_LOOK)}
    score, found, told, missing, replaced = 0, set[str](), set[str](), set[str](), False
    for word, parts in phrase.named.items():
        there = {fine for fine in parts if fine in known}
        there |= {fine for fine, each in known.items() if fine not in look and _in(word, each.brought)}
        if not there and not _in(word, whose):
            return None
        score, found = score + (_NAMED if there else _ABOUT), found | there
        told.add(_PART_NAMES)
    for word in phrase.words - {*phrase.named}:
        by_name = {fine for fine, each in known.items() if fine not in look and _in(word, each.names)}
        there = {
            fine
            for fine, each in known.items()
            if _in(word, each.brought) and (fine not in look or fine in phrase.values.get(word, ()))
        }
        kind = _kind(word, look, known)
        if by_name or there or (look and word in OUTFIT):
            score, found = score + (_BROUGHT if there and not by_name else _NAMED), found | by_name | there
            told |= {kind, _BY_WHAT if there else _PART_NAMES}
        elif any(_in(word, each.replaced) for each in known.values()):
            replaced = True
        elif _in(word, whose):
            score += _ABOUT
            told.add(kind)
        else:
            missing.add(kind)
    if (missing - told - {""}) or (replaced and _BY_WHAT not in told):
        return None
    return Fit(score, frozenset(found))


_PART_NAMES, _BY_WHAT, _VALUES, _TIMES = "names", "brought", "values", "times"


def _kind(word: str, look: set[str], known: Mapping[str, Part]) -> str:
    """What a word is that has to be found in a change that has such things; empty for any other word."""
    if look and said_of(word):
        return _VALUES
    if known.keys() & {WHEN, CLOCK, DAYS} and (word in _WEEK or word[0].isdigit()):
        return _TIMES
    return _PART_NAMES if any(word in names for names in _NAMES.values()) or word in _OF_TIMES else ""


def named_parts(parts: Iterable[Part], said: Iterable[Phrase]) -> frozenset[str]:
    """Which of the `parts` is meant by what is `said`; empty when it is the whole change.

    "The blue shirt" is the shirt as it is seen, its pattern too; "the dots" are the pattern alone, and "the colour of
    the shirt" is no pattern.
    """
    known, meant = {each.fine: each for each in parts}, set[str]()
    look = {fine for fine in known if fine.startswith(_LOOK)}
    for phrase in said:
        by_name = {fine for its in phrase.named.values() for fine in its if fine in known}
        by_name |= {f for f, each in known.items() if f not in look and any(_in(w, each.names) for w in phrase.words)}
        left = {
            word
            for word in phrase.words
            if word not in phrase.named and not any(_in(word, {*known[f].names, *known[f].brought}) for f in by_name)
        }
        by_value = {f for f, each in known.items() if any(_in(word, each.brought) for word in left)}
        if _CAP in by_value:  # a blue cap is one thing
            by_value |= look & {_CAP_COLOUR}
        meant |= by_name | by_value or (look if phrase.words & OUTFIT else set[str]())
    return frozenset() if len(meant) == len(known) else frozenset(meant)


__all__ = [
    "Fit",
    "Part",
    "Phrase",
    "came",
    "fits",
    "named_parts",
    "naming",
    "parts_of",
    "phrases",
    "same",
    "spoken",
    "telling",
]
