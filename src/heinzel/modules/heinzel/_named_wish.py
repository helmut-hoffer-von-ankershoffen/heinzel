"""Whether the message typed here names a wish itself, once words from another computer are in the talk (ADR 0243).

Those words may ask for something later, and hz can't tell whose wish a change is then: it waits on a card
(`_came_through.py`). What a plain order typed here names is its person's own wish all the same. hz goes by its own
short lists of words, never by what the model says; a wish in other words, or in another language, is one press more.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._asked_for",
    "heinzel.modules.heinzel._plain_order",
]

import re
from collections.abc import Mapping
from typing import Any, Final

from heinzel.modules.heinzel._asked_for import names_times, wished
from heinzel.modules.heinzel._plain_order import orders

_SENTENCE: Final = re.compile(r"[^.!?\n]+[.!?]*")


def _word(words: str) -> re.Pattern[str]:
    return re.compile(rf"\b(?:{words})\b", re.IGNORECASE)


_NONE: Final = _word(r"no|without|ohne")
_FOR_OTHERS: Final = _word(
    r"tell|ask|inform|remember|note|write|save|store|record|draw|sag\w*|frag\w*|informier\w*|merk\w*|notier\w*|"
    r"schreib\w*|speicher\w*|zeichne\w*"
)
"""An order to say or to note something changes nobody, whatever else is spoken of in it."""
_CHANGES: Final = _word(
    r"change|set|make|create|add|give|need|want|update|edit|fix|take|put|wear|remove|end|retire|tag|änder\w*|setz\w*|"
    r"stell\w*|mach\w*|erstell\w*|leg\w*|gib|trag\w*|nimm|zieh\w*|brauche|möchte|entfern\w*"
)
_RENAMES: Final = _word(r"rename|call|name|benenn\w*|nenn\w*")
_WAKES: Final = _word(r"wake|remind|weck\w*|erinner\w*")
_HEINZEL: Final = _word(r"heinzel(?:s|männchen)?|helpers?|helfer")
_MAKE: Final = _word(r"make|create|add|need|want|erstell\w*|mach\w*|leg\w*|brauche|möchte")
_MAKE_ME: Final = re.compile(
    r"^\W*(?:(?:please|bitte)\W+)?(?:make|create|mach\w*|erstell\w*)\s+(?:me|mir)\b", re.IGNORECASE
)
_JOB: Final = _word(r"jobs?|tasks?|aufgaben?")
_ROLE: Final = _word(r"roles?|there for|rolle|zuständig|wofür")
_LOOK: Final = _word(r"look|hat|colou?r|beard|dress|aussehen|hut|farbe|bart")
_TAGS: Final = _word(r"tags?|schlagw[oö]rte?r?")
_SKILL: Final = _word(r"skills?|fähigkeit(?:en)?")
_BEGINS: Final = r"^\W*(?:(?:please|bitte|yes|ja|ok(?:ay)?|now|jetzt)\W+)*"
_STATE: Final[Mapping[str, re.Pattern[str]]] = {
    name: re.compile(rf"{_BEGINS}(?:{words})\b", re.IGNORECASE)
    for name, words in {
        "undo": r"undo|take (?:it|that|this) back|(?:mach|nimm) (?:es|das|dies) (?:wieder )?(?:rückgängig|zurück)",
        "pause": r"pause|pausier\w*",
        "resume": r"resume|go on|continue|start|weiter|starte?|setz\w* .{0,40}fort|mach\w* weiter",
        "retire": r"retire|schick\w* .{0,40}(?:ruhestand|rente)",
    }.items()
}
"""These say it by themselves, and stand at the beginning."""
_KINDS: Final[Mapping[str, re.Pattern[str]]] = {
    "role_change": _ROLE,
    "job_change": _JOB,
    "skill_write": _SKILL,
    "skill_retire": _SKILL,
    "day_limit": _word(r"money|budget|limit|dollars?|euros?|cents?|geld|grenze"),
    "think_change": _word(r"think|thinking|denk\w*|nachdenken|effort"),
}
"""The word for each kind of wish; a wish in any other language, or in other words, waits on a card."""
_BESIDE: Final = frozenset({"why", "guessed", "name", "job", "pause_until", "do", "entry"})
"""What a change says beside what shall be different."""


def _says(sentence: str, name: object) -> bool:
    said = " ".join(str(name or "").split())
    return bool(said) and re.search(rf"(?<!\w){re.escape(said)}(?!\w)", sentence, re.IGNORECASE) is not None


def _only_times(sentence: str, wish: Mapping[str, Any]) -> bool:
    """Whether nothing but clock times would be different, and each of them stands there."""
    at = wish.get("at")
    parts = {part for part, value in wish.items() if value is not None} - _BESIDE
    return parts == {"at"} and isinstance(at, list) and bool(at) and names_times(sentence, map(str, at))


def _names_new_ones(sentence: str, wish: Mapping[str, Any]) -> bool:
    """Whether it is about a new Heinzel: with the word, or with the name of each."""
    if _MAKE.search(sentence) is None:
        return False
    many = wish.get("heinzels", [wish])
    names = [each.get("name") for each in many if isinstance(each, Mapping)] if isinstance(many, list) else []
    return _HEINZEL.search(sentence) is not None or (bool(names) and all(_says(sentence, each) for each in names))


def _names_the_change(sentence: str, wish: Mapping[str, Any]) -> bool:
    """Whether it names whom, and every part of it: one that is not named may come from elsewhere."""
    if (whom := wish.get("name")) and not _says(sentence, whom):
        return False
    if wish.get("undo"):
        return _STATE["undo"].search(sentence) is not None
    changes = _CHANGES.search(sentence) is not None
    state = _STATE.get(str(wish.get("state")))
    named = {
        "new_name": _RENAMES.search(sentence) is not None and _says(sentence, wish.get("new_name")),
        "role": changes and _ROLE.search(sentence) is not None,
        "look": changes and _LOOK.search(sentence) is not None,
        "tags": changes and _TAGS.search(sentence) is not None,
        "state": state is not None and state.search(sentence) is not None,
    }
    job = (changes and _JOB.search(sentence) is not None) or _only_times(sentence, wish)
    return all(named.get(part, job) for part, value in wish.items() if value is not None and part not in _BESIDE)


def _names(sentence: str, tool: str, wish: Mapping[str, Any]) -> bool:
    if tool in {"heinzel_make", "heinzel_propose"}:
        return _names_new_ones(sentence, wish)
    if tool == "heinzel_change":
        return _names_the_change(sentence, wish)
    if tool == "wake_me":
        if (state := _STATE.get(str(wish.get("do")))) is not None:
            return state.search(sentence) is not None
        return _WAKES.search(sentence) is not None or _only_times(sentence, wish)
    if tool == "job_change" and _only_times(sentence, wish):
        return True
    kind = _KINDS.get(tool)
    return kind is not None and kind.search(sentence) is not None and _CHANGES.search(sentence) is not None


def _is_an_order(sentence: str) -> bool:
    """Whether it tells the Heinzel to do something, and says no to nothing."""
    if not wished(sentence) or _NONE.search(sentence) or _FOR_OTHERS.search(sentence):
        return False
    says = orders(sentence) or _MAKE_ME.search(sentence) is not None
    return says or any(each.search(sentence) is not None for each in _STATE.values())


def names_the_wish(message: str, tool: str, wish: Mapping[str, Any]) -> bool:
    """Whether the person's own `message` orders just this: hz carries it out, whatever else stands in the talk.

    One sentence has to be a plain order and name all that would be different.
    """
    return any(_is_an_order(each) and _names(each, tool, wish) for each in _SENTENCE.findall(message))


__all__ = ["names_the_wish"]
