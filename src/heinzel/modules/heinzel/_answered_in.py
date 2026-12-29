"""The language of the AI's answer decides hz's line above it where the wish itself tells none.

"Rasieren!", "Denk schneller" and "Rosa" hold no word that tells a language for sure, and no list of words ever has them
all. The answer does: a line of hz above it in another language sounds like another speaker. So hz makes its lines once
the answer is there, and then the words of the answer count before a guess from the wish (`_said_language.called`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._answer_language"]

import re
from dataclasses import dataclass
from itertools import chain
from typing import TYPE_CHECKING, Final, Self

from heinzel.modules.heinzel._answer_language import ANOTHER, written_in

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from heinzel.modules.heinzel._crew_words import Stand

_DONE: Final = {
    "English": re.compile(r"\b(?:done|sure|gladly|alright|undone|got it|with pleasure|my pleasure)\b"),
    "German": re.compile(
        r"\b(?:erledigt|fertig|gerne?|klar|gemacht|geschafft|pas\x73t|steht|sofort|natürlich|"
        r"\w{3,}(?:iert|ieren))\b"
    ),
}
"""What an answer of a word or two says when it is done."""


class Answered(str):
    """What the person wrote, with the language of the answer it got."""

    __slots__ = ("answered_in",)
    answered_in: str

    def __new__(cls, message: str, answer: str) -> Self:
        """The `message` as it is; `answer`: all the AI said."""
        made = super().__new__(cls, message)
        made.answered_in = answer_language(answer)
        return made


def answer_language(answer: str) -> str:
    """English or German, by its English name; empty when the answer tells neither."""
    if language := written_in(answer):
        return "" if language == ANOTHER else language
    told = [name for name, words in _DONE.items() if words.search(answer.lower())]
    return told[0] if len(told) == 1 else ""


def answered(message: str, answer: str) -> Answered:
    """The `message` of a turn once its `answer` is there; what tells nothing takes nothing back."""
    now = Answered(message, answer)
    return now if now.answered_in or not isinstance(message, Answered) else message


@dataclass(frozen=True, slots=True)
class Told:
    """What an answer has done with one Heinzel so far, for hz's lines above it."""

    before: "Stand | None"
    """How it stood; None for one that was made in this very answer."""
    lines: "Callable[[str], list[str]]"
    """In a language: the answer may tell which one, and it is written last."""


def all_lines(language: str, told: "Iterable[Told]", more: "Iterable[Callable[[str], str]]") -> list[str]:
    """Hz's lines about an answer in the language that is known by now."""
    return [*chain.from_iterable(each.lines(language) for each in told), *(say(language) for say in more)]


__all__ = ["Answered", "Told", "all_lines", "answer_language", "answered"]
