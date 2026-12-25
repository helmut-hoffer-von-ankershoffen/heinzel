"""What a run of a job could not read, written under its report in hz's own words (ADR 0194).

Nobody watched the run, so "nothing needs you" must not stand there when a calendar or the mail was not read. The
Heinzel hears of it and may say so; hz says it whether or not it does. A run that read nothing of what it asked for has
failed.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._data_journal"]

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from heinzel import clean_text
from heinzel.modules.heinzel._data_journal import WORDS
from heinzel.spec._private_data import DataKind
from heinzel.spec._text import redact_emails

_MOST: Final = 8
"""How many lines stand under a report."""
_ROOM: Final = 240
_TO_THE_MODEL: Final = ("Not read: ", "Tell the person. ")
"""Words of hz's answer to the model which are not for the person."""


@dataclass(frozen=True, slots=True)
class _Answer:
    kinds: tuple[DataKind, ...]
    missing: tuple[str, ...]
    got: bool


class Unread:
    """How each read of one run ended; the same call again counts as it ended the last time."""

    def __init__(self) -> None:
        """Nothing was asked yet."""
        self._answers: dict[str, _Answer] = {}

    def note(self, call: str, kinds: Sequence[DataKind], missing: Sequence[str], *, got: bool) -> None:
        """Keep how `call` ended: what it could not read, and whether it read anything."""
        if kinds:
            self._answers[call] = _Answer(tuple(kinds), tuple(filter(None, map(_line, missing))), got)

    def lines(self) -> list[str]:
        """What was not read, each thing once."""
        found = dict[str, None]()
        for answer in self._answers.values():
            what = " and your ".join(WORDS[kind] for kind in answer.kinds)
            found |= dict.fromkeys(f"Your {what}: {missing}" for missing in answer.missing)
        return list(found)

    def nothing(self) -> str:
        """Why the run read nothing of all it asked for; empty when it read something, or asked for nothing."""
        answers = self._answers.values()
        if not answers or any(answer.got for answer in answers):
            return ""
        return f"Nothing was read. {next(iter(self.lines()), 'It is not known why.')}"

    def under(self, text: str) -> str:
        """The report with a line for each thing that was not read."""
        lines = self.lines()
        if not lines:
            return text
        more = [f"- And {len(lines) - _MOST} more."] if len(lines) > _MOST else []
        return "\n".join(
            [text, "", "hz could not read everything:", "", *(f"- {each}" for each in lines[:_MOST]), *more]
        )


def _line(text: str) -> str:
    """The words of a service or of hz as one plain line, without an address."""
    for words in _TO_THE_MODEL:
        text = text.replace(words, "")
    text = " ".join(redact_emails(clean_text(text)).split())
    return text if len(text) <= _ROOM else f"{text[: _ROOM - 1].rstrip()}…"
