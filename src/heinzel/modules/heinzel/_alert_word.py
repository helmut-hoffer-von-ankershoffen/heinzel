"""Whether the message the person has just typed asks for an alert to one topic (ADR 0231).

A plugin's answer or a page marks a chat as holding somebody else's words, and the mark stays. There the wish counts at
once only where hz finds it in the message itself, by the fixed words below and without the AI: “alert me” and the one
topic it is for. A question, a “no”, what somebody else said, and what stands in quotes, in code or in a link is no
wish; the topic's name alone may be quoted.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._asked_for",
]

import re
from typing import Final

from heinzel.modules.heinzel._asked_for import _split as split  # pyright: ignore[reportPrivateUsage] - one rule for a wish
from heinzel.modules.heinzel._asked_for import _wished as wished  # pyright: ignore[reportPrivateUsage] - as above

_SHORT: Final = 3
_LINK: Final = re.compile(r"\b(?:https?://|www\.)\S+", re.IGNORECASE)
_QUOTED: Final = re.compile(  # the quotes of every language; a single one only around a word or two
    r"```.*?(?:```|\Z)|`[^`]*`|^\s*>.*?$|[“„«\u2039\u2018\u201a].*?(?:[”“»\u203a\u2019\u2018]|\Z)|\"[^\"]*(?:\"|\Z)"
    r"|(?<!\w)'[^'\n]{1,40}'(?!\w)",
    re.DOTALL | re.MULTILINE,
)
_NAME: Final = r"[^\W_]+(?:-[^\W_]+)*"
_TAG: Final = re.compile(rf"(?<!\w)#({_NAME})")
_AFTER_ITS_WORD: Final = re.compile(rf"\b(?:topics?|tags?|thema|schlagwort)\s+({_NAME})", re.IGNORECASE)
_BEFORE_ITS_WORD: Final = re.compile(rf"\b({_NAME})[\s-]+topic\b", re.IGNORECASE)
"""“the topic mood”, “the mood topic”; a name without that and without # may be any word."""
_NO_NAME: Final = frozenset(
    ("the", "this", "that", "a", "an", "and", "is", "was", "with", "to", "das", "dem", "dieses", "diesem", "und", "mit")
)
_ALERT: Final = re.compile(r"\b(?:alert(?!ed|s)\w*|alarmier\w*|alarm)\b", re.IGNORECASE)
_OFF: Final = re.compile(
    r"\b(?:no\s+longer|any\s?more|no|off|less|weniger|seltener|alarm\s+aus|(?:schalt|stell|mach)\w*\b.*\b(?:ab|aus))\b",
    re.IGNORECASE | re.DOTALL,
)
"""“Turn off”, “no alert to me”: ways to say no that a time of day has no need of."""
_PASSED_ON: Final = re.compile(r"^\s*(?:fwd?|wg)\s*:", re.IGNORECASE | re.MULTILINE)
_ME: Final = re.compile(r"\b(?:me|mich|mir)\b", re.IGNORECASE)
_WHEN: Final = re.compile(r"\bwhen\b", re.IGNORECASE)
"""“Can you alert me when something is new there?” asks for no time."""
_OTHERS: Final = re.compile(
    r"(?<!\bi )\b(?:says|said|tells|told|writes|wrote|asks|asked|thinks|wants|sagt|sagte|schreibt|schrieb|meint|meinte"
    r"|fragt|fragte|bittet|bat|soll\s+ich|should\s+i)\b",
    re.IGNORECASE,
)
"""“She says you should alert me”: somebody else's wish, told by the person."""


_SOUND: Final = re.compile(
    r"\b(?:with\s+(?:an?\s+|some\s+)?(?:\w+\s+)?|mit\s+(?:einem\s+|etwas\s+)?(?:\w+\s+)?"
    r"|(?:make|play|add|give|use)\s+(?:me\s+)?(?:an?|some)\s+(?:\w+\s+)?"
    r"|(?:mach|spiel|gib|lass)\w*\s+(?:\w+\s+){0,2}?(?:einen|e[i]n)\s+(?:\w+\s+)?)"
    r"(?:sounds?|chime|ding|beep|ton|signalton|klang|klingelton|geräusch)\b",
    re.IGNORECASE,
)
"""“With a sound”, “make a short sound”, “mit Ton”; not “when it sounds good” or “without a sound”."""


def _named(text: str) -> set[str]:
    """The topics that stand in it: those with #, and only without any the ones that are called a topic."""
    for form in (_TAG, _AFTER_ITS_WORD, _BEFORE_ITS_WORD):
        if found := {_root(each) for each in form.findall(text) if each.casefold() not in _NO_NAME}:
            return found
    return set()


def _root(name: str) -> str:
    """The whole name, one or many: “moods” is “mood”, and “moody” is not."""
    name = name.casefold()
    return name.removesuffix("s") if len(name) > _SHORT else name


def _own_wish(piece: str) -> bool:
    """Whether it is a wish and the person's own: somebody else says it only where they stand before the alert."""
    ahead = piece[: found.start()] if (found := _ALERT.search(piece)) else piece
    return wished(_WHEN.sub(" ", piece)) and not _OFF.search(piece) and not _OTHERS.search(ahead)


def asks_alert(message: str, topic: str) -> bool:
    """Whether the person asks here to be alerted, to this topic and clearly to no other one."""

    def only_a_name(found: re.Match[str]) -> str:
        inner = found[0].strip("`“”„«»\u2018\u2019\u201a'\u2039\u203a\"# \n")
        return f" #{topic} " if _root(inner.replace(" ", "-")) == _root(topic) else " "

    own = _QUOTED.sub(only_a_name, _LINK.sub(" ", message))
    asking = [each for each in split(own) if _ALERT.search(each) and _ME.search(each) and _own_wish(each)]
    named = _named(" . ".join(asking)) or _named(own)
    return bool(asking) and named == {_root(topic)} and not _PASSED_ON.search(message)


def asks_sound(message: str) -> bool:
    """Whether the person asks here for a sound: they themselves, in words of their own."""
    own = _QUOTED.sub(" ", _LINK.sub(" ", message))

    def theirs(piece: str) -> bool:
        found = _SOUND.search(piece)
        return found is not None and wished(_WHEN.sub(" ", piece)) and not _OTHERS.search(piece[: found.start()])

    return any(map(theirs, split(own))) and not _PASSED_ON.search(message)


__all__ = ["asks_alert", "asks_sound"]
