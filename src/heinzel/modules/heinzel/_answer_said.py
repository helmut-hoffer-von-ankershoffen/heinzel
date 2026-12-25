"""What a person reads of an answer: one rule for the whole one and for its words while they are written.

An AI answers in up to three fields. Claude writes nearly every answer into `report`, the one that has to be there; when
it also asks something, the explanation stands in it and only the question in `question`. A long text stands in
`summary`, as hz asks for it, with its first sentence in `report`. So nothing written for a person is left out and
nothing is said twice: `summary`, then `report`, and the question last.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Mapping
from typing import Final

from heinzel import clean_text

ORDER: Final = ("summary", "report", "question")
"""The fields of an outcome that people read, in the order they read them; every other one is for hz alone."""
_STRAY: Final = re.compile(r"[^\W\d]+[^\w\s]*", re.ASCII)
"""One word of letters; a number, such as `7` or `23°C`, can be all a job wants, and so can a word without spaces."""


def is_stray(text: str) -> bool:
    """Whether `text` is one word and no more, or nothing a person can see."""
    text = clean_text(text).strip()
    return not text or _STRAY.fullmatch(text.strip("*_`\"'")) is not None


def _plain(text: str) -> str:
    """Its words alone: a mark, a line break or the “…” of a shortened one makes no other text."""
    return " " + " ".join(re.findall(r"\w+", text.casefold()))


def answer_of(fields: Mapping[str, object]) -> str:
    """The whole answer for the person, each field a paragraph of its own; empty when none of them has words.

    One that stands word for word in another is not said again. A lone word in `report`, such as “Answered”, is no
    answer beside a `summary`.
    """
    kept: list[str] = []
    for name in ORDER:
        text = fields.get(name)
        if not isinstance(text, str) or not text.strip():
            continue
        if name == "report" and isinstance(fields.get("summary"), str) and is_stray(text):
            continue
        words = _plain(text)
        if any(words in _plain(other) for other in kept):
            continue
        kept = [*(other for other in kept if _plain(other) not in words), text]
    return "\n\n".join(kept)


def growing(written: Mapping[str, object], whole: Mapping[str, object]) -> str:
    """The answer as far as it may stand on the screen: what stands there stays, and new words come at its end.

    `written` holds the fields as far as they are written, `whole` only those that have come to their end. A field that
    belongs in front of what stands there, or so far only says it again, waits until it is whole.
    """
    text = answer_of(written)
    being = next((name for name in ORDER if name in written and name not in whole), None)
    if being is None:
        return text
    stands = answer_of({**written, being: ""})
    return text if text.startswith(stands) else stands


__all__ = ["ORDER", "answer_of", "growing", "is_stray"]
