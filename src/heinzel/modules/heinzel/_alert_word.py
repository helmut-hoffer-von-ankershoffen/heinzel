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

from heinzel.modules.heinzel._asked_for import _named as clock_times  # pyright: ignore[reportPrivateUsage] - as below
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


_LIKE: Final = (
    r"(?:(?:short|little|small|tiny|soft|quiet|gentle|low|loud|clear|nice|single|brief"
    r"|kurze[nmrs]?|kleine[nmrs]?|leise[nmrs]?|laute[nmrs]?|sanfte[nmrs]?|schöne[nmrs]?)\s+)?"
)
"""What may stand before the sound. No other word: it may be the one that says no, as in “with no sound”."""
_IT: Final = r"(?:sounds?|chime|ding|beep|ton|signalton|klang|klingelton|geräusch)\b"
_NO_MORE: Final = (
    r"\s+(?:(?:turned|switched|set|to|is|all|please|i[s]t|ganz|bitte)\s+){0,2}"
    r"(?:off|muted?|silenced|disabled|aus|weg|stumm\w*|no\s+(?:more|longer)|any\s?more|mehr)\b"
)
_SOUND: Final = re.compile(
    r"\b(?:with\s+(?:an?\s+|some\s+)?|mit\s+(?:einem\s+|etwas\s+)?"
    r"|(?:make|play|add|give|use)\s+(?:me\s+)?(?:an?|some)\s+"
    r"|(?:mach|spiel|gib|lass)\w*\s+(?:\w+\s+){0,2}?(?:einen|e[i]n)\s+)"
    rf"{_LIKE}{_IT}(?!{_NO_MORE})",
    re.IGNORECASE,
)
"""“With a sound”, “make a short sound”, “mit Ton”; not “when it sounds good” or “with the sound off”."""
_NO_SOUND: Final = re.compile(
    rf"\b(?:(?:with\s+)?no|without|ohne|kein\w*)\s+(?:an?\s+|any\s+|the\s+|more\s+|einen\s+|den\s+)?{_LIKE}{_IT}"
    rf"|\b(?:not|never|nicht|nie|niemals|rather\s+than|of|(?:an)?statt)\s+(?:again\s+|mehr\s+|wieder\s+)?"
    rf"(?:with|mit)\s+(?:an?\s+|any\s+|the\s+|einem\s+|dem\s+)?{_LIKE}{_IT}"
    rf"|\b(?:don.?t|do\s+not|never)\s+(?:make|play|add|give|use)\s+(?:me\s+)?(?:an?|any|the)\s+{_LIKE}{_IT}"
    rf"|\b(?:mute|silence|(?:turn|switch)\s+off)\s+(?:the\s+|its\s+|that\s+)?{_IT}"
    rf"|\b(?:schalt|stell|dreh)\w*\s+(?:den|die|das)\s+{_IT}\s+ab\b"
    rf"|\b{_IT}{_NO_MORE}",
    re.IGNORECASE,
)
"""“With no sound”, “turn the sound off”, “mach keinen Ton”: a clear no. “Less sound” is neither a yes nor a no."""
_TOLD_OF: Final = re.compile(
    r"\b(?:has|have|had|is|was|are|were|makes?|made|there.s|hat|hatte|haben|i[s]t|war|gibt|macht)\s+$", re.IGNORECASE
)
"""“The video has no sound”: how something is, and no wish."""
_ELSEWHERE: Final = re.compile(
    r"\b(?:wake|weck\w*|remind\w*|erinner\w*|timer|alarm\s+clock)\b"
    r"|\b(?:alert|alarmier\w*|notify|tell|ping|call|benachrichtig\w*|sag\w*|meld\w*)\s+(?:me|mich|mir)\b[^.!?;]*?"
    r"\b(?:(?<!now )on|about|of|when\w*|if|for|at|in|once|bei|über|wenn|falls|sobald|um|zu[mr]?)\b"
    r"|\b(?:at|by|um|gegen)\s+(?:half\s+|halb\s+)?(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|noon"
    r"|midnight|eins?|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn|elf|zwölf|mitternacht)\b"
    r"|\bin\s+(?:\d+|an?|half\s+an|eine[rm]?)\s+(?:minute|hour|stunde)\w*"
    r"|\b(?:tomorrow|tonight|daily|täglich|every\s+(?!time\b)\w+|jede[nrs]?\s+(?!mal\b)\w+)\b",
    re.IGNORECASE,
)
"""“Wake me at seven”, “alert me when it rains”: an alert of its own or a time; not “alert me with a sound”."""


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


def sound_said(message: str) -> bool | None:
    """What the person says here of a sound, in words of their own: a yes, a clear no, or None for neither.

    A no wins over a yes in the same message: too quiet is seen in hz's answer, too loud is heard by others.
    """
    if _PASSED_ON.search(message):
        return None
    said = set[bool]()
    for piece in split(_QUOTED.sub(" ", _LINK.sub(" ", message))):
        no = _NO_SOUND.search(piece)
        found = no or _SOUND.search(piece)
        if found is None or _OTHERS.search(ahead := piece[: found.start()]) or _TOLD_OF.search(ahead):
            continue
        rest = ahead + piece[found.end() :] if no else piece  # its own “don't” says no to the sound, not to the wish
        if wished(_WHEN.sub(" ", rest)):
            said.add(no is None)
    return min(said, default=None)


def asks_elsewhere(message: str) -> bool:
    """Whether the message may ask for another alert or a time too: a sound in it may then be meant for that one.

    In doubt it does: the alerts that stand stay as they are, for too loud is heard by others.
    """
    own = _LINK.sub(" ", message)
    return bool(_named(own) or clock_times(own) or _ELSEWHERE.search(own))


def asks_sound(message: str) -> bool:
    """Whether the person asks here for a sound: they themselves, in words of their own."""
    return sound_said(message) is True


__all__ = ["asks_alert", "asks_elsewhere", "asks_sound", "sound_said"]
