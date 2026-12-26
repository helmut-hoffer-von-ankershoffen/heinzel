"""What a person reads of an answer: one rule for the whole one and for its words while they are written.

An AI answers in up to three fields. `report`, the one that has to be there, is the answer. A `summary` beside it is a
note about it: "Proposed Helga, every day at 07:00; waiting for the person's press", often in another language, and
always the shorter one. Nobody reads that. Only a long text stands in `summary`, as hz asks for it, with its first
sentence in `report`. When the AI also asks something, `report` explains and only the question stands in `question`:
both are read, the question last.

Found in 822 answers of Claude's API: 26 had a `summary`, 21 of them such notes.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Mapping
from typing import Final

from heinzel import clean_text

FIELDS: Final = ("report", "summary", "question")
"""The fields of an outcome that people may read; every other one is for hz alone."""
_FAR_LONGER: Final = 2
"""A `summary` that is so many times as long as the `report` is no note about it, but the whole text."""
_STRAY: Final = re.compile(r"[^\W\d]+[^\w\s]*", re.ASCII)
"""One word of letters; a number, such as `7` or `23°C`, can be all a job wants, and so can a word without spaces."""


def is_stray(text: str) -> bool:
    """Whether `text` is one word and no more, or nothing a person can see."""
    text = clean_text(text).strip()
    return not text or _STRAY.fullmatch(text.strip("*_`\"'")) is not None


def _plain(text: str) -> str:
    """Its words alone: a mark, a line break or the “…” of a shortened one makes no other text."""
    return " " + " ".join(re.findall(r"\w+", text.casefold()))


def _text(fields: Mapping[str, object], name: str) -> str:
    text = fields.get(name)
    return text if isinstance(text, str) and text.strip() else ""


def _answer(report: str, summary: str) -> str:
    if not report or not summary:
        return report or summary
    whole = _plain(report) in _plain(summary) or len(summary) > _FAR_LONGER * len(report)
    return summary if whole or is_stray(report) else report


def answer_of(fields: Mapping[str, object]) -> str:
    """The whole answer for the person, with the question as its last paragraph; empty when nothing is written for them.

    A question that stands word for word in the answer is not asked again.
    """
    answer, question = _answer(_text(fields, "report"), _text(fields, "summary")), _text(fields, "question")
    if not answer or not question:
        return answer or question
    if _plain(question) in _plain(answer):
        return answer
    return question if _plain(answer) in _plain(question) else f"{answer}\n\n{question}"


def growing(written: Mapping[str, object], whole: Mapping[str, object]) -> str:
    """The answer as far as it may stand on the screen: what stands there stays, and new words come at its end.

    `written` holds the fields as far as they are written, `whole` only those that have come to their end. A field that
    belongs in front of what stands there or takes its place, or so far only says it again, waits until it is whole. So
    does a lone word in `report`, such as “Done.”: the text for the person may follow in `summary`.
    """
    if is_stray(_text(written, "report")) and not isinstance(written.get("question"), str):
        written = {**written, "report": ""}
    text = answer_of(written)
    being = next((name for name in FIELDS if name in written and name not in whole), None)
    if being is None:
        return text
    stands = answer_of({**written, being: ""})
    return text if text.startswith(stands) else stands


__all__ = ["FIELDS", "answer_of", "growing", "is_stray"]
