"""Whether the message typed here names a wish itself, once words from another computer are in the talk (ADR 0243).

Those words may ask for something later, and hz can't tell whose wish a change is then: it waits on a card
(`_came_through.py`). What a plain order typed here names is its person's own wish all the same. The thing has to be
what the order is about: “Make a Heinzel that ...” names one, “Make a list of my tasks” and “Make a Heinzel picture”
name none. So a sentence begins with the verb, then says for whom, then the thing, and nothing may stand between them
but a few words hz knows. hz goes by these short forms, never by what the model says. A name in the wish is what the
model says, too: it only counts beside the word for the thing, “the water-the-plants skill”. A wish in other words, or
in another language, is one press more.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._asked_for",
    "heinzel.modules.heinzel._plain_order",
]

import re
from collections.abc import Callable, Mapping
from typing import Any, Final, cast

from heinzel.modules.heinzel._asked_for import names_times, wished
from heinzel.modules.heinzel._plain_order import wants_a_yes

_SENTENCE: Final = re.compile(r"[^.!?\n]+[.!?]*")
_NONE: Final = re.compile(r"\b(?:no|without|ohne)\b", re.IGNORECASE)
_BEGINS: Final = (
    r"^\W*(?:\w+,\s+)?(?:(?:please|bitte|yes|ja|ok(?:ay)?|now|jetzt|then|dann|so|also|and|und|hey|hi|hello|hallo|"
    r"(?:can|could|will|would)\s+you)\W+)*"
)
"""What may stand before the verb: a name, a greeting, a “please”."""
_FILL: Final = r"(?:(?:please|bitte|now|jetzt|also|doch|mal)\s+)*"
_FOR_ME: Final = rf"{_FILL}(?:(?:me|us|mir|uns)\s+{_FILL})?"
_COLOUR: Final = (
    r"(?:red|green|blue|yellow|black|white|brown|gr[ae]y|pink|purple|orange|"
    r"(?:rot|grün|blau|gelb|schwarz|weiß|braun|grau)(?:e[nrs]?)?|rosa|lila)"
)
_ONE: Final = (
    rf"(?:(?:an?|one|two|three|four|five|\d+|another|more|new|second|third|little|small|own|daily|eine?[nrs]?|noch|zwei|"
    rf"drei|vier|fünf|weitere[nrs]?|neue[nrs]?|zweite[nrs]?|kleine[nrs]?|eigene[nrs]?|{_COLOUR})\s+)+"
)
"""“a”, “another”, “einen neuen”: all that may stand between the verb and a new thing."""
_ENDS: Final = r"\s*(?:[.!?:;]|[\u2013\u2014]|-\s|$)"
_GOES_ON: Final = r"(?:that|which|who|whose|for|called|named|please|bitte|now|jetzt|der|die|das|den|dem|für|namens)"
_AFTER: Final = rf"(?={_ENDS}|,?\s+{_GOES_ON}\b|\s+an{_ENDS})"
"""The thing itself ends there: in “a Heinzel picture” and “the task description” it only tells which picture."""
_TO: Final = rf"(?:{_AFTER}|(?=\s+(?:to|auf|so)\b))"

_MAKE: Final = r"(?:make|create|add|mach\w*|erstell\w*|leg\w*|(?:I|ich)\s+(?:need|want|brauche|möchte))"
_GIVE: Final = r"(?:give|make|set|create|gib|mach\w*|erstell\w*)"
_CHANGE: Final = r"(?:change|set|edit|änder\w*|setz\w*|stell\w*)"
_JOB: Final = r"(?:jobs?|task|aufgabe)"
_ROLE: Final = r"(?:role|rolle)"
_LOOK: Final = r"(?:look|hat|colou?r|beard|dress|aussehen|hut|farbe|bart|kleid)"
_TAGS: Final = r"(?:tags?|schlagw[oö]rte?r?)"
_MANY: Final[Mapping[str, int]] = {
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "zwei": 2,
    "drei": 3,
    "vier": 4,
    "fünf": 5,
}
_A: Final = re.compile(r"an?|one|another|eine?[nrs]?")
_LIMIT: Final = r"(?:daily\s+(?:limit|budget)|tageslimit|tagesbudget)"
"""Of a day: “Set yourself a limit of 200 words” is about an answer."""
_EFFORT: Final = r"(?:(?:thinking\s+)?effort|thinking|denken|nachdenken|denkaufwand)"
_WAKING: Final = r"(?:wake(?:-up)?\s+times?|weckzeit(?:en)?)"
_CLOCKS: Final = (
    r"(?:\W+(?:\d+(?:am|pm|uhr)?|at|to|from|and|instead|of|now|again|please|in|the|morning|afternoon|evening|o\Wclock|"
    r"am|pm|uhr|um|auf|von|ab|und|statt|jetzt|wieder|bitte))+\W*$"
)
"""Clock times and what stands around them, up to the end: “at 9, please”, “from 08:00 to 06:30”."""
_LAST: Final = r"(?:\W+(?:please|bitte|now|jetzt|again|wieder))*\W*$"
_WAKES: Final = re.compile(
    rf"{_BEGINS}(?:wake\s+(?:me|us)|weck\w*\s+(?:mich|uns)|(?:remind\s+(?:me|us)|erinner\w*\s+(?:mich|uns))\s+{_FILL}"
    r"(?:to|at|in|on|every|tomorrow|tonight|um|am|an|jeden|morgen|heute|daran))\b",
    re.IGNORECASE,
)
"""“Remind me to ...”; “Remind me what she said” wants an answer."""
_BESIDE: Final = frozenset({"why", "guessed", "name", "job", "pause_until", "do", "entry"})
"""What a change says beside what shall be different."""


def _is(sentence: str, words: str) -> bool:
    """Whether the order begins with these words."""
    return re.search(rf"{_BEGINS}(?:{words})", sentence, re.IGNORECASE) is not None


def _plain(name: object) -> str:
    """A name as a pattern, however its words are parted; one that is empty is never found."""
    parts = re.split(r"[\s-]+", str(name or "").strip())
    return r"(?:" + r"[\s-]+".join(map(re.escape, parts)) + r")(?!\w)" if any(parts) else r"(?!)"


def _whom(name: object) -> str:
    return _plain(name) if name else r"(?:you|yourself|dir|dich)(?:\s+selbst)?\b"


def _whose(name: object) -> str:
    return rf"{_plain(name)}(?:['\u2019]?s?)" if name else r"(?:your|dein(?:e[nrms]?)?)"


def _changes(sentence: str, thing: str, name: object = None) -> bool:
    """“Change your job”, “Give yourself a new job”: a thing of this Heinzel, or of the one with that `name`."""
    own = r"(?:(?:own|daily|eigene[nrs]?)\s+)?"
    return _is(
        sentence,
        rf"{_CHANGE}\s+{_FILL}{_whose(name)}\s+{own}{thing}{_TO}|"
        rf"{_GIVE}\s+{_FILL}{_whom(name)}\s+{_FILL}{_ONE}{thing}(?:{_AFTER}|(?=\s+(?:of|von)\s+\d))",
    )


def _only_times(sentence: str, wish: Mapping[str, Any]) -> bool:
    """Whether nothing but clock times would be different, and the order is about them and names each."""
    at, name = wish.get("at"), wish.get("name")
    parts = {part for part, value in wish.items() if value is not None} - _BESIDE
    if parts != {"at"} or not isinstance(at, list) or not at:
        return False
    whose = (
        rf"(?:{_CHANGE}|make|move|put|start|mach\w*|leg\w*|verschieb\w*)\s+{_FILL}{_whose(name)}\s+(?:{_JOB}|{_WAKING})"
    )
    own = r"(?:make|mach\w*)\s+(?:it|that|es|das)|wake\s+(?:me|us)(?:\s+up)?|weck\w*\s+(?:mich|uns)"
    about = whose if name else f"{whose}|{own}"
    return _is(sentence, rf"(?:{about}){_CLOCKS}") and names_times(sentence, map(str, cast("list[object]", at)))


def _how_many(sentence: str, thing: str) -> int:
    """How many new ones the order is for: “a”, “another two”, “3”; none when it doesn't say, as in “more”."""
    found = re.search(rf"{_BEGINS}{_MAKE}\s+(?:daraus\s+)?{_FOR_ME}(?P<many>{_ONE}){thing}", sentence, re.IGNORECASE)
    words = found["many"].casefold().split() if found else []
    return max(
        (int(each) if each.isdecimal() else _MANY.get(each, int(_A.fullmatch(each) is not None)) for each in words),
        default=0,
    )


def _names_new_ones(sentence: str, wish: Mapping[str, Any], made: int) -> bool:
    """Whether it is about new Heinzels, and for as many as there would be with those `made` already."""
    many = wish.get("heinzels", [wish])
    wanted = len(cast("list[object]", many)) if isinstance(many, list) else 1
    return made + wanted <= _how_many(sentence, rf"heinzel(?:s|männchen)?{_AFTER}")


def _names_the_state(sentence: str, state: object, name: object = None) -> bool:
    """These say it by themselves, and nothing else is in the sentence: “Pause the music” is none."""
    whom = _plain(name) if name else r"(?:it|that|this|yourself|es|das|dies|dich)\b"
    thing = rf"(?:{whom}|{_whose(name)}\s+(?:{_JOB}|{_WAKING}))"
    maybe = rf"\s+{thing}" if name else rf"(?:\s+{thing})?"
    # A bare “Continue.” or “Go on with it.” may be about an answer.
    paused = thing if name else rf"{_whose(name)}\s+(?:{_JOB}|{_WAKING})"
    forms = {
        "undo": r"undo(?:\s+(?:it|that|this|(?:the|your)\s+(?:last\s+)?change))?|take\s+(?:it|that|this)\s+back|"
        r"(?:mach|nimm)\w*\s+(?:es|das|dies)\s+(?:wieder\s+)?(?:rückgängig|zurück)",
        "pause": rf"(?:pause|pausier\w*){maybe}",
        "resume": rf"(?:resume|continue|start|starte|go\s+on\s+with|(?:mach\w*\s+)?weiter\s+mit)\s+{paused}|"
        rf"setz\w*\s+{paused}\s+fort",
        "retire": rf"retire\s+{whom}|schick\w*\s+{whom}\s+in\s+(?:den\s+)?(?:ruhestand|rente)",
    }
    return (form := forms.get(str(state))) is not None and _is(sentence, rf"(?:{form}){_LAST}")


def _names_the_name(sentence: str, new: object, name: object) -> bool:
    ends = r"(?:\s+um)?(?:\W+(?:from\s+now\s+on|please|bitte|now))*\W*$"
    return _is(
        sentence,
        rf"(?:(?:re)?name|call|nenn\w*|benenn\w*)\s+{_whom(name)}\s+(?:(?:to|in|ab\s+jetzt|from\s+now\s+on)\s+)?"
        rf"{_plain(new)}{ends}|"
        rf"{_CHANGE}\s+{_whose(name)}\s+namen?\s+(?:to|in|auf|zu)\s+{_plain(new)}{ends}|"
        rf"(?:give|gib)\s+{_whom(name)}\s+(?:the\s+name|den\s+namen)\s+{_plain(new)}{ends}",
    )


def _names_the_role(sentence: str, name: object) -> bool:
    is_there = rf"{_plain(name)}\s+is" if name else r"you(?:\s+a|['\u2019])re"
    stands = rf"{_plain(name)}\s+(?:da|zuständig)\s+i[s]t" if name else r"du\s+(?:da|zuständig)\s+bist"
    return _changes(sentence, _ROLE, name) or _is(
        sentence, rf"{_CHANGE}\s+what\s+{is_there}\s+there\s+for{_TO}|änder\w*,?\s+wofür\s+{stands}{_AFTER}"
    )


def _names_the_look(sentence: str, name: object) -> bool:
    coloured = rf"(?:make|mach\w*)\s+{_whose(name)}\s+{_LOOK}\s+{_COLOUR}{_LAST}"
    worn = rf"|(?:wear|put\s+on)\s+{_ONE}{_LOOK}{_AFTER}"
    return _changes(sentence, _LOOK, name) or _is(sentence, coloured + ("" if name else worn))


def _names_the_tags(sentence: str, name: object) -> bool:
    given = rf"(?:give|gib)\s+{_whom(name)}\s+(?:the|das|die)\s+{_TAGS}\b|tag\s+{_whom(name)}\s"
    return _changes(sentence, _TAGS, name) or _is(sentence, given)


def _names_the_change(sentence: str, wish: Mapping[str, Any]) -> bool:
    """Whether it names whom, and every part of it: one that is not named may come from elsewhere."""
    name = wish.get("name")
    if wish.get("undo"):
        whose = not name or re.search(rf"(?<!\w){_plain(name)}", sentence, re.IGNORECASE) is not None
        return whose and _names_the_state(sentence, "undo")
    if _only_times(sentence, wish):
        return True
    named = {
        "new_name": lambda: _names_the_name(sentence, wish.get("new_name"), name),
        "role": lambda: _names_the_role(sentence, name),
        "look": lambda: _names_the_look(sentence, name),
        "tags": lambda: _names_the_tags(sentence, name),
        "state": lambda: _names_the_state(sentence, wish.get("state"), name),
    }
    parts = [part for part, value in wish.items() if value is not None and part not in _BESIDE]
    return all(named[part]() if part in named else _changes(sentence, _JOB, name) for part in parts)


def _names_a_waking(sentence: str, wish: Mapping[str, Any]) -> bool:
    if (do := wish.get("do")) in {"pause", "resume"}:
        return _names_the_state(sentence, do)
    return _WAKES.search(sentence) is not None or _changes(sentence, _WAKING) or _only_times(sentence, wish)


def _the_skill(name: object) -> str:
    """A skill that is there, by its name and the word: “the shopping list” and “the skill list” may be anything.

    After the word a name has to look like one: “the skill water-the-plants”, “the skill called plants”.
    """
    plain, slug = _plain(name), str(name or "")
    after = rf"(?:called|named|namens)\s+{plain}|[\"'\u2018\u201c\u201e]{plain}[\"'\u2018\u2019\u201c\u201d]"
    if "-" in slug:
        after += rf"|{re.escape(slug)}(?!\w)"
    return rf"(?:(?:the|your|den|deinen)\s+)?(?:{plain}\s+skill|skill\s+(?:{after}))"


def _names_a_skill(sentence: str, wish: Mapping[str, Any], made: int) -> bool:
    """As many new ones as it says, or one that is there."""
    of_it = r"(?=\s+(?:(?:of|from|out\s+of)\s+(?:it|this|that)|daraus)\b)"
    return made < _how_many(sentence, rf"skills?(?:{_AFTER}|{of_it})") or _is(
        sentence, rf"(?:{_CHANGE}|update)\s+{_the_skill(wish.get('name'))}{_TO}"
    )


def _names_the_effort(sentence: str) -> bool:
    return _changes(sentence, _EFFORT) or _is(sentence, rf"{_CHANGE}\s+how\s+(?:hard|much)\s+you\s+think{_TO}")


def _names_the_old_skill(sentence: str, wish: Mapping[str, Any]) -> bool:
    return _is(sentence, rf"(?:retire|end)\s+{_the_skill(wish.get('name'))}{_LAST}")


_NEW: Final[Mapping[str, Callable[[str, Mapping[str, Any], int], bool]]] = {
    "heinzel_make": _names_new_ones,
    "heinzel_propose": _names_new_ones,
    "skill_write": _names_a_skill,
}
_KINDS: Final[Mapping[str, Callable[[str, Mapping[str, Any]], bool]]] = {
    "heinzel_change": _names_the_change,
    "wake_me": _names_a_waking,
    "job_change": lambda sentence, wish: _only_times(sentence, wish) or _changes(sentence, _JOB),
    "role_change": lambda sentence, _: _names_the_role(sentence, None),
    "day_limit": lambda sentence, _: _changes(sentence, _LIMIT),
    "think_change": lambda sentence, _: _names_the_effort(sentence),
    "skill_retire": _names_the_old_skill,
}
"""How each kind of wish is named; any other kind waits on a card."""


def names_the_wish(message: str, tool: str, wish: Mapping[str, Any], made: int = 0) -> bool:
    """Whether the person's own `message` orders just this: hz carries it out, whatever else stands in the talk.

    One sentence has to be a plain order, say no to nothing, and name all that would be different. `made`: how many new
    ones of this kind the answer to it has made before.
    """
    return any(
        wished(each) and not _NONE.search(each) and not wants_a_yes(each) and _names(each, tool, wish, made)
        for each in _SENTENCE.findall(message)
    )


def _names(sentence: str, tool: str, wish: Mapping[str, Any], made: int) -> bool:
    if (new := _NEW.get(tool)) is not None:
        return new(sentence, wish, made)
    return (names := _KINDS.get(tool)) is not None and names(sentence, wish)


__all__ = ["names_the_wish"]
