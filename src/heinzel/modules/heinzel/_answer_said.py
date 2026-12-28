"""What a person reads of an answer: one rule for the whole one and for its words while they are written.

An AI answers in up to three fields. `report`, the one that has to be there, is the answer. A `summary` beside it is a
note about it: "Proposed Helga, every day at 07:00; waiting for the person's press", often in another language. Nobody
reads that, also when the answer is shorter: "It is 13:07." Only a long text stands in `summary`; hz asks a job's run
for it, with its first sentence in `report`. When the AI also asks something, `report` explains and only the question
stands in `question`: both are read, the question last. Now and then the whole answer stands in `question`, and the note
in `report`: "No sign-up was made. The person needs to contact the study team themselves."

Found in 822 answers of Claude's API: 26 had a `summary`, 21 of them such notes. Of 99 that asked something two had the
whole answer in `question`, with more than 1,100 letters; the longest question of the others had 187.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Mapping
from typing import Final

from heinzel import clean_text

FIELDS: Final = ("report", "summary", "question")
"""The fields of an outcome that people may read; every other one is for hz alone."""
_FAR_LONGER: Final = 2
_NO_NOTE: Final = 300
"""A `summary` that is so many times as long as the `report`, and longer than so many letters, is no note about it but
the whole text. The longest note of those 21 had 256."""
_NO_QUESTION: Final = 600
"""The same for a `question`. One with its choices is long too, and what was done stands above it."""
_FORMAL: Final = re.compile(r"[^\W\d]+", re.ASCII)
"""A word and no more, without even a full stop: “Answered” only fills the field, “Paris.” is an answer."""
_STRAY: Final = re.compile(r"[^\W\d]+[^\w\s]*", re.ASCII)
"""One word of letters; a number, such as `7` or `23°C`, can be all a job wants, and so can a word without spaces."""


_CHANGED: Final = "Done."
"""The whole answer to a change: hz's own line takes its place when the answer is stored (`_said_changes`)."""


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


def _is_formal(text: str) -> bool:
    return _FORMAL.fullmatch(text.strip()) is not None


def _answer(report: str, summary: str, *, run: bool) -> str:
    if not report or not summary:
        return report or summary
    if _is_formal(report) or _plain(report) in _plain(summary):
        return summary
    # A run hears from hz to put the whole text into `summary` when there is more than one sentence of it.
    return summary if len(summary) > (len(report) if run else _more_than_a_note(report)) else report


def _more_than_a_note(report: str, *, question: bool = False) -> int:
    return max(_NO_QUESTION if question else _NO_NOTE, _FAR_LONGER * len(report))


def answer_of(fields: Mapping[str, object], *, run: bool = False) -> str:
    """The whole answer for the person, with the question as its last paragraph; empty when nothing is written for them.

    A question that stands word for word in the answer is not asked again. `run`: it is the report of a job's run.
    """
    answer, question = _answer(_text(fields, "report"), _text(fields, "summary"), run=run), _text(fields, "question")
    if not answer or not question:
        return answer or question
    if _plain(question) in _plain(answer):
        return answer
    whole = len(question) > _more_than_a_note(answer, question=True) or _plain(answer) in _plain(question)
    return question if whole else f"{answer}\n\n{question}"


def growing(written: Mapping[str, object], whole: Mapping[str, object]) -> str:
    """The answer as far as it may stand on the screen: what stands there stays, and new words come at its end.

    `written` holds the fields as far as they are written, `whole` only those that have come to their end. A field that
    belongs in front of what stands there or takes its place, or so far only says it again, waits until it is whole. So
    does a lone word in `report`, such as “Answered”: the text for the person may follow in `summary`. The “Done.” after
    a change is never shown while it is written.
    """
    if (_is_formal(said := _text(written, "report")) or said.strip() == _CHANGED) and not isinstance(
        written.get("question"), str
    ):
        written = {**written, "report": ""}
    text = answer_of(written)
    being = next((name for name in FIELDS if name in written and name not in whole), None)
    if being is None:
        return text
    stands = answer_of({**written, being: ""})
    last = being == "question" or (being == "summary" and not _text(written, "question"))
    if last and len(_text(written, being)) > _more_than_a_note(stands, question=being == "question"):
        return text  # it can only get longer: it is the text itself, to be read along
    return text if text.startswith(stands) else stands


__all__ = ["FIELDS", "answer_of", "growing", "is_stray"]
