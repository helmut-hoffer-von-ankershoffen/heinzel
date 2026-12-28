"""What a run of a job could not read, or did not look at, and what it left for a press, in hz's own words (ADR 0194).

Nobody watched the run, so "nothing needs you" must not stand there when a calendar or the mail was not read. The
Heinzel hears of it and may say so; hz says it whether or not it does, for a stranger's mail can talk an AI out of
looking. A run that read nothing of what it asked for has failed.

The names of calendars and the words of a service are a stranger's too. So these lines are plain: no address, no link,
and in the chat, where they stand in Markdown, no mark that counts. They come before the report, because an open
comment in what an AI wrote would hide everything behind it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._job_looked",
    "heinzel.modules.heinzel._two_places",
]

import re
from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from heinzel import clean_text
from heinzel.modules.heinzel._data_journal import WORDS
from heinzel.modules.heinzel._job_looked import Looked
from heinzel.modules.heinzel._two_places import theirs
from heinzel.spec._private_data import DATA_KINDS, DataKind
from heinzel.spec._text import redact_emails

_MOST: Final = 8
"""How many lines stand before a report."""
_ROOM: Final = 240
_LEFT: Final = 50
"""How many mails a run may leave for the next one."""
_SECONDS_LATER: Final = timedelta(minutes=2)
"""A run reads some seconds after it began, and so did the one before it: a gap as short as that is none."""
_TO_THE_MODEL: Final = ("Not read: ", "Tell the person. ")
"""Words of hz's answer to the model which are not for the person."""
_ADDRESS: Final = re.compile(r"\b[a-z][a-z0-9+.-]*://|\bwww\.", re.IGNORECASE)
"""What makes an app draw a link where nobody wrote one."""
_MARKS: Final = re.compile(r"([\\`*_\[\]<>&~|$])")
HEAD: Final = "Not everything was read:"
WAITS: Final = "Prepared for your press in this chat:"
ANSWER: Final = "Your mail: an answer"
"""How an answer to a mail stands among what waits."""


def called(kind: DataKind) -> str:
    """The kind as the app's pages call it, for a line a person reads."""
    return "issues" if kind == "work-items" else WORDS[kind]


def unmarked(text: str) -> str:
    """`text` for a place that reads Markdown, where every character of it is only itself."""
    return _MARKS.sub(r"\\\1", text)


@dataclass(frozen=True, slots=True)
class _Answer:
    kinds: tuple[DataKind, ...]
    missing: tuple[str, ...]
    got: bool
    since: datetime | None = None
    place: str = ""
    """The place that was asked, when it was no kind of the person's data."""


class Unread:
    """How each read of one run ended; the same call again counts as it ended the last time."""

    def __init__(self) -> None:
        """Nothing was asked yet."""
        self._answers: dict[str, _Answer] = {}
        self.waits: list[str] = []
        """The changes it prepared, each as words; they wait on cards in the chat (ADR 0197)."""
        self.wrote = list[str]()
        """The signs of the mails it wrote an answer to."""
        self.shown = set[str]()
        """The signs of the mails it was shown, and of those the run before left."""
        self.next_run = ""
        """When the next run comes, such as “at 14:00”."""
        self._left = list[str]()
        self._named_left = False
        self.knows = set[str]()
        """What of the person's it has read by now, in hz's words, for the card of a change it prepares."""
        self.looked = Looked()
        self.back_to: dict[DataKind, datetime] = {}
        """Since when the person knows nothing of a kind yet: an answer that goes back less far left something out."""

    def note(
        self,
        call: str,
        kinds: Sequence[DataKind],
        missing: Sequence[str],
        *,
        got: bool,
        since: datetime | None = None,
    ) -> None:
        """Keep how `call` ended: what it could not read, whether it read anything, and how far back it looked."""
        if kinds:
            self._answers[call] = _Answer(tuple(kinds), tuple(filter(None, map(_line, missing))), got, since)

    def _too_short(self) -> list[str]:
        """The kinds whose answers all begin later than what the person knows ends."""
        said = list[str]()
        for kind, known in self.back_to.items():
            begins = [a.since for a in self._answers.values() if a.got and kind in a.kinds and a.since is not None]
            if begins and (first := min(begins)) > known + _SECONDS_LATER:
                said.append(f"Your {called(kind)}: only what came since {theirs(first):%A, %H:%M} was read.")
        return said

    def note_place(self, name: str, why: str | None) -> None:
        """Keep that the place `name` answered, or `why` it did not, in hz's words; one answer outweighs failures."""
        key = f"place {name}"
        if why is None or key not in self._answers or not self._answers[key].got:
            self._answers[key] = _Answer((), () if why is None else (_line(why),), why is None, place=_line(name))

    def lines(self) -> list[str]:
        """What was not read, each thing once."""
        found = dict.fromkeys(self._too_short())
        for answer in self._answers.values():
            what = answer.place or "Your " + " and your ".join(called(kind) for kind in answer.kinds)
            found |= dict.fromkeys(f"{what}: {missing}" for missing in answer.missing)
        return list(found)

    def read(self) -> list[DataKind]:
        """The kinds of which it read something."""
        got = {kind for answer in self._answers.values() if answer.got for kind in answer.kinds}
        return [kind for kind in DATA_KINDS if kind in got]

    def never_looked_at(self, expected: Collection[DataKind]) -> list[DataKind]:
        """The `expected` kinds nothing was asked of."""
        looked = {kind for answer in self._answers.values() for kind in answer.kinds}
        return [kind for kind in DATA_KINDS if kind in expected and kind not in looked]

    def got_nothing_of(self) -> list[DataKind]:
        """The kinds it asked for and got nothing of."""
        looked, got = {kind for answer in self._answers.values() for kind in answer.kinds}, self.read()
        return [kind for kind in DATA_KINDS if kind in looked and kind not in got]

    def left_out(self, expected: Collection[DataKind]) -> str:
        """Why the run is done only partly: the whole kinds it knows nothing of; empty when there is none."""
        never, nothing = self.never_looked_at(expected), self.got_nothing_of()
        said = [
            f"It did not look at your {' and your '.join(map(called, never))}." if never else "",
            f"It could not read your {' and your '.join(map(called, nothing))}." if nothing else "",
        ]
        return " ".join(filter(None, said))

    def before_report(self, expected: Collection[DataKind] = ()) -> list[str]:
        """The lines before the report: what was not read, and which of the `expected` kinds it never looked at."""
        lines = self.lines()
        more = [f"And {len(lines) - _MOST} more."] if len(lines) > _MOST else []
        never = [f"Your {called(kind)}: this run did not look at it." for kind in self.never_looked_at(expected)]
        return [*never, *lines[:_MOST], *more]

    def nothing(self) -> str:
        """Why the run read nothing of all it asked for; empty when it read something, or asked for nothing."""
        answers = self._answers.values()
        if not answers or any(answer.got for answer in answers):
            return ""
        return f"Nothing was read. {next(iter(self.lines()), 'It is not known why.')}"

    def waiting(self) -> str:
        """The changes that wait for a press, as the beginning of the report; empty when there are none."""
        lines = [f"- {self._counted(each, n)}" for each, n in Counter(self.waits).items()]
        return "\n".join([WAITS, "", *lines]) if lines else ""

    def _counted(self, what: str, cards: int) -> str:
        if what == ANSWER and self.left:
            return f"Your mail: {cards} of {cards + len(self.left)} answered, the rest {self.next_run}"
        return f"{unmarked(what)}{f' ({cards} cards)' if cards > 1 else ''}"

    def begins_with(self, left: Sequence[str]) -> None:
        """Begin with the mails the run before `left` without an answer."""
        self._left = list(left)
        self.shown.update(left)

    def say_what_is_left(self, signs: Sequence[str]) -> None:
        """Keep which mails still want an answer, as the Heinzel says it now: hz counts only mails that are there."""
        self._left = [each for each in dict.fromkeys(signs) if each in self.shown][:_LEFT]
        self._named_left = True

    @property
    def left(self) -> list[str]:
        """The signs of the mails that still want an answer."""
        return [each for each in self._left if each not in self.wrote]

    def for_the_next(self, *, finished: bool) -> list[str]:
        """The mails the next run hears of; none when this one came to its end and had no answer to write."""
        return self.left if self.wrote or self._named_left or not finished else []


def said_first(lines: Sequence[str]) -> str:
    """The lines as the beginning of a message in a chat; empty when there are none."""
    return "\n".join([HEAD, "", *(f"- {unmarked(each)}" for each in lines)]) if lines else ""


def _line(text: str) -> str:
    """The words of a service or of hz as one plain line, without an address of a person or a page."""
    for words in _TO_THE_MODEL:
        text = text.replace(words, "")
    text = " ".join(_ADDRESS.sub("", redact_emails(clean_text(text))).split())
    return text if len(text) <= _ROOM else f"{text[: _ROOM - 1].rstrip()}…"
