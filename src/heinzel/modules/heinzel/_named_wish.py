"""Whether the message typed here names a wish itself, once words from another computer are in the talk (ADR 0243).

Those words may ask for something later, and hz can't tell whose wish a change is then: it waits on a card
(`_came_through.py`). What a plain order typed here names is its person's own wish all the same. The thing has to be
what the order is about: “Make a Heinzel that ...” names one, “Make a list of my tasks” and “Make a Heinzel picture”
name none. So a sentence begins with the verb, then says for whom, then the thing, and nothing may stand between them
but a few words hz knows. hz goes by these short forms, never by what the model says. A name in the wish is what the
model says, too: it only counts beside the word for the thing, “the water-the-plants skill”. And it is compared with
what really stands there (`Meant`): an order for a new one changes none that was there, and an order to change one makes
none. A wish in other words, or in another language, is one press more.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._asked_for",
    "heinzel.modules.heinzel._plain_order",
]

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal, cast

from heinzel.modules.heinzel._asked_for import names_times, wished
from heinzel.modules.heinzel._plain_order import wants_a_yes


@dataclass(frozen=True, slots=True)
class Meant:
    """What a wish is about, by what stands there and never by what the wish says of it."""

    what: Literal["new", "made", "there", "unsure"]
    """One that was not there when the answer began, one that this answer has made, the one that was there, or one that
    hz can't tell from others: that is a card."""
    made: int = 0
    """How many others of this kind the answer has made."""


UNSURE: Final = Meant("unsure")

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
_MAKE_ME: Final = rf"{_MAKE}\s+(?:daraus\s+)?{_FOR_ME}"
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


def _alters(sentence: str, thing: str, name: object = None) -> bool:
    """“Change your job”: the one this Heinzel has, or the one with that `name`."""
    own = r"(?:(?:own|daily|eigene[nrs]?)\s+)?"
    return _is(sentence, rf"{_CHANGE}\s+{_FILL}{_whose(name)}\s+{own}{thing}{_TO}")


def _how_many(sentence: str, order: str, thing: str) -> int:
    """How many new ones the order is for: “a”, “another two”, “3”; none when it doesn't say, as in “more”."""
    found = re.search(rf"{_BEGINS}(?:{order})(?P<many>{_ONE}){thing}", sentence, re.IGNORECASE)
    words = found["many"].casefold().split() if found else []
    return max(
        (int(each) if each.isdecimal() else _MANY.get(each, int(_A.fullmatch(each) is not None)) for each in words),
        default=0,
    )


def _given(name: object = None) -> str:
    """How an order begins that gives it something: “Give yourself ...”."""
    return rf"{_GIVE}\s+{_FILL}{_whom(name)}\s+{_FILL}"


def _changes(sentence: str, thing: str, name: object = None) -> bool:
    """“Change your role”, “Give yourself a new role”: of what each Heinzel has one, so that both say the same."""
    new = rf"{_given(name)}{_ONE}{thing}(?:{_AFTER}|(?=\s+(?:of|von)\s+\d))"
    return _alters(sentence, thing, name) or _is(sentence, new)


def _names_new(meant: Meant, many: int, wanted: int = 1) -> bool:
    """Whether an order for so `many` new ones is for these, too: they are new, or this answer has made them."""
    return meant.what in {"new", "made"} and meant.made + wanted <= many


def _only_times(sentence: str, wish: Mapping[str, Any], thing: str) -> bool:
    """Whether nothing but clock times would be different, and the order is about them and names each."""
    at, name = wish.get("at"), wish.get("name")
    parts = {part for part, value in wish.items() if value is not None} - _BESIDE
    if parts != {"at"} or not isinstance(at, list) or not at:
        return False
    whose = rf"(?:{_CHANGE}|make|move|put|start|mach\w*|leg\w*|verschieb\w*)\s+{_FILL}{_whose(name)}\s+{thing}"
    own = r"(?:make|mach\w*)\s+(?:it|that|es|das)"
    if thing == _JOB:  # for a wake time it may be the order for one more
        own += r"|wake\s+(?:me|us)(?:\s+up)?|weck\w*\s+(?:mich|uns)"
    about = whose if name else f"{whose}|{own}"
    return _is(sentence, rf"(?:{about}){_CLOCKS}") and names_times(sentence, map(str, cast("list[object]", at)))


def _names_new_ones(sentence: str, wish: Mapping[str, Any], meant: Meant) -> bool:
    """Whether it is about new Heinzels, and for as many as there would be with those made already."""
    many = wish.get("heinzels", [wish])
    wanted = len(cast("list[object]", many)) if isinstance(many, list) else 1
    return _names_new(meant, _how_many(sentence, _MAKE_ME, rf"heinzel(?:s|männchen)?{_AFTER}"), wanted)


def _names_the_state(sentence: str, state: object, name: object = None, *, thing: str = _JOB, one: bool = True) -> bool:
    """These say it by themselves, and nothing else is in the sentence: “Pause the music” is none.

    `one`: whether “your job” can only be the one that is meant.
    """
    whom = _plain(name) if name else r"(?:it|that|this|yourself|es|das|dies|dich)\b"
    its = rf"{_whose(name)}\s+{thing}"
    maybe = rf"\s+(?:{whom}|{its})" if name else rf"(?:\s+(?:{whom}|{its}))?"
    # A bare “Continue.” or “Go on with it.” may be about an answer.
    paused = rf"(?:{'|'.join([whom] * bool(name) + [its] * one) or '(?!)'})"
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


def _names_the_change(sentence: str, wish: Mapping[str, Any], meant: Meant) -> bool:
    """Whether it names whom, and every part of it: one that is not named may come from elsewhere."""
    name = wish.get("name")
    if wish.get("undo"):
        whose = not name or re.search(rf"(?<!\w){_plain(name)}", sentence, re.IGNORECASE) is not None
        return whose and _names_the_state(sentence, "undo")
    there = meant.what == "there"
    if there and _only_times(sentence, wish, _JOB):
        return True
    named: dict[str, Callable[[], bool]] = {
        "new_name": lambda: _names_the_name(sentence, wish.get("new_name"), name),
        "role": lambda: _names_the_role(sentence, name),
        "look": lambda: _names_the_look(sentence, name),
        "tags": lambda: _names_the_tags(sentence, name),
        "state": lambda: _names_the_state(sentence, wish.get("state"), name, one=there),
        "job_is": lambda: wish.get("job_is") == "new" and _names_the_job(sentence, name, meant),
    }
    parts = [part for part, value in wish.items() if value is not None and part not in _BESIDE]
    if not parts:  # a pause that only says until when
        return False
    return all(named[part]() if part in named else _names_the_job(sentence, name, meant) for part in parts)


def _names_the_job(sentence: str, name: object, meant: Meant) -> bool:
    """“Change your job” is about the one that is there, “Give yourself a new job” about one more."""
    if meant.what == "there":
        return _alters(sentence, _JOB, name)
    return _names_new(meant, _how_many(sentence, _given(name), _JOB + _AFTER))


def _names_a_waking(sentence: str, wish: Mapping[str, Any], meant: Meant) -> bool:
    """A reminder is for one more wake time, however many the answer wants, and changes none that is there."""
    there = meant.what == "there"
    if (do := wish.get("do")) in {"pause", "resume"}:
        return _names_the_state(sentence, do, thing=_WAKING, one=there)
    if there:
        return _alters(sentence, _WAKING) or _only_times(sentence, wish, _WAKING)
    many = 1 if _WAKES.search(sentence) else _how_many(sentence, _given(), _WAKING + _AFTER)
    at = wish.get("at")
    times = list(map(str, cast("list[object]", at))) if isinstance(at, list) else []
    return _names_new(meant, many) and (len(times) <= 1 or names_times(sentence, times))


def _the_skill(name: object) -> str:
    """A skill that is there, by its name and the word: “the shopping list” and “the skill list” may be anything.

    After the word a name has to look like one: “the skill water-the-plants”, “the skill called plants”.
    """
    plain, slug = _plain(name), str(name or "")
    after = rf"(?:called|named|namens)\s+{plain}|[\"'\u2018\u201c\u201e]{plain}[\"'\u2018\u2019\u201c\u201d]"
    if "-" in slug:
        after += rf"|{re.escape(slug)}(?!\w)"
    return rf"(?:(?:the|your|den|deinen)\s+)?(?:{plain}\s+skill|skill\s+(?:{after}))"


def _names_a_skill(sentence: str, wish: Mapping[str, Any], meant: Meant) -> bool:
    """As many new ones as it says, or the one that is there, and what it is called then."""
    if wish.get("undo"):  # it may put one into the trash, or take one out
        return False
    if meant.what == "there":
        new = wish.get("new_name")
        called = not new or re.search(rf"(?<!\w){_plain(new)}", sentence, re.IGNORECASE) is not None
        return called and _is(sentence, rf"(?:{_CHANGE}|update)\s+{_the_skill(wish.get('name'))}{_TO}")
    of_it = r"(?=\s+(?:(?:of|from|out\s+of)\s+(?:it|this|that)|daraus)\b)"
    return _names_new(meant, _how_many(sentence, _MAKE_ME, rf"skills?(?:{_AFTER}|{of_it})"))


def _names_the_effort(sentence: str) -> bool:
    return _changes(sentence, _EFFORT) or _is(sentence, rf"{_CHANGE}\s+how\s+(?:hard|much)\s+you\s+think{_TO}")


def _names_the_old_skill(sentence: str, wish: Mapping[str, Any], meant: Meant) -> bool:
    return meant.what == "there" and _is(sentence, rf"(?:retire|end)\s+{_the_skill(wish.get('name'))}{_LAST}")


def _names_the_own_job(sentence: str, wish: Mapping[str, Any], meant: Meant) -> bool:
    return meant.what == "there" and (_only_times(sentence, wish, _JOB) or _alters(sentence, _JOB))


_KINDS: Final[Mapping[str, Callable[[str, Mapping[str, Any], Meant], bool]]] = {
    "heinzel_make": _names_new_ones,
    "heinzel_propose": _names_new_ones,
    "heinzel_change": _names_the_change,
    "wake_me": _names_a_waking,
    "job_change": _names_the_own_job,
    "role_change": lambda sentence, _, __: _names_the_role(sentence, None),
    "day_limit": lambda sentence, _, __: _changes(sentence, _LIMIT),
    "think_change": lambda sentence, _, __: _names_the_effort(sentence),
    "skill_write": _names_a_skill,
    "skill_retire": _names_the_old_skill,
}
"""How each kind of wish is named; any other kind waits on a card."""


def names_the_wish(message: str, tool: str, wish: Mapping[str, Any], meant: Meant) -> bool:
    """Whether the person's own `message` orders just this: hz carries it out, whatever else stands in the talk.

    One sentence has to be a plain order, say no to nothing, and name all that would be different. `meant`: what the
    wish is about, as it stands there.
    """
    return (names := _KINDS.get(tool)) is not None and any(
        wished(each) and not _NONE.search(each) and not wants_a_yes(each) and names(each, wish, meant)
        for each in _SENTENCE.findall(message)
    )


__all__ = ["UNSURE", "Meant", "names_the_wish"]
