"""What may end an entry of a Heinzel's own schedule while nobody watches: the end its person named (ADR 0206).

A run that had posted the plan of the week took “done” for the end and dropped the entry, so the next Friday nothing
came and nobody was told. So a run ends nothing that still comes, unless the person said until when in their own words.
hz keeps those words with the entry, and takes them only from what the person typed in this chat. The entry goes when
the run is through, and hz says so above the report, with Undo below it. What the person ends in a chat is not here.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._own_times",
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._typed_words",
]

import re
from datetime import datetime
from functools import partial
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_models import Tell
from heinzel.modules.heinzel._own_models import OwnEntry, OwnWhen
from heinzel.modules.heinzel._own_times import Kept, comes_less, in_plain_words, moment_of, next_at, when_of
from heinzel.modules.heinzel._said_language import called, language_of, quotation, say, times
from heinzel.modules.heinzel._typed_words import typed_here

if TYPE_CHECKING:
    from heinzel.modules.heinzel._change_models import Author
    from heinzel.modules.heinzel._own_journal import OwnJournal
    from heinzel.modules.heinzel._session_crud import SessionCrud

_RECENT: Final = 10
"""In so many of the person's newest messages the end may stand: it was said about this, not weeks ago."""
_FEWEST: Final = 3
"""“until it comes”: with fewer words nobody can tell what has to happen."""
_UNTIL: Final = re.compile(
    r"\b(?:until|till|as long as|stop (?:\w+ )?(?:when|once|as soon as)|bis|so ?lange|höre? auf,? (?:wenn|sobald)|"
    r"jusqu'\w*|tant que|hasta que|mientras|finché|fino a quando|até que|enquanto|totdat|zolang)(?!\w)"
)
"""How people name an end; without such a word a run ends nothing, which is the safe side in every other language."""
_TIMES: Final = re.compile(
    r"\d{1,4}(?:[:./-]\d{1,4})*\.?(?:am|pm|h|st|nd|rd|th)?|"
    r"at|the|on|in|of|end|next|this|o'clock|am|pm|sharp|noon|midnight|today|tonight|tomorrow|morning|afternoon|evening|"
    r"night|day|week|weekend|month|year|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|january|february|march|april|may|june|july|august|september|october|"
    r"november|december|"
    r"zum|zur|um|am|im|ende|nächste[nrs]?|kommenden|einschließlich|uhr|mittag|mitternacht|heute|morgen|früh|vormittag|"
    r"nachmittag|abend|nacht|tag|tages|woche|wochenende|monats?|jahr|jahres|eins|zwei|drei|vier|fünf|sechs|sieben|acht|"
    r"neun|zehn|elf|zwölf|(?:mon|diens|donners|frei|sams|sonn)tag|mittwoch|januar|februar|märz|mai|juni|juli|oktober|"
    r"dezember"
)
"""The words of a time. An end of nothing else is one hz keeps itself, with `until`."""


def _is_time(part: str) -> bool:
    return all(_TIMES.fullmatch(word) for word in part.replace(",", " ").split())


_NO_END: Final = frozenset({"further notice", "auf weiteres", "then", "dahin"})
_LOUD: Final[dict[Tell, int]] = {"never": 0, "needs-you": 1, "every-time": 2}


def _plain(text: str) -> str:
    return " ".join(text.casefold().replace("\u2019", "'").split()).strip(" .,;:!?\"'“”„«»()")


def named_end(crud: "SessionCrud", session: str, said: str) -> str | None:
    """The end the person named, in their own words; None when the model says there is none.

    Raises:
        HeinzelError: If they never said so here, it names no end, or the end is a time.
    """
    if not (words := _plain(said)):
        return None
    if not any(words in _plain(each) for each in typed_here(crud, session, anywhere=True)[:_RECENT]):
        msg = (
            "Not kept: ends_when is only for the end your person named, in the very words they typed in this chat. "
            "Repeat those, or leave ends_when out: then it goes on until they stop it"
        )
        raise HeinzelError(msg)
    after = [part.strip(" ,") for part in _UNTIL.split(words)[1:]]
    if any(after) and all(map(_is_time, after)):
        msg = "Not kept: this end is a time, so say it with until and leave ends_when out; hz ends it by itself then"
        raise HeinzelError(msg)
    if not any(each and each not in _NO_END for each in after) or len(words.split()) < _FEWEST:
        msg = "Not kept: these words name no end. Leave ends_when out: it goes on until your person stops it"
        raise HeinzelError(msg)
    return " ".join(said.split()).strip(' .,;:"“”„«»')


def refuse_to_end(each: Kept, do: str, when: OwnWhen | None, now: datetime, tell: Tell | None = None) -> None:
    """In a run nothing ends, pauses, gets rarer or quieter that still comes, unless its person named an end.

    `when`, `tell`: the new times and the new way of telling, if the run wants others.

    Raises:
        HeinzelError: If it stays; the text says what the run can do instead.
    """
    entry, comes = each.entry, next_at(each, now)
    if do == "drop" and entry.held_by_its_person(now, watched=False):
        msg = "Your person paused this, so it stays as it is; only they take it out or start it again"
        raise HeinzelError(msg)
    if comes is None or (entry.when.once is not None and entry.alone):
        return  # it is over by itself, or a look the Heinzel had set itself in a run
    if do == "drop" and entry.ends_when:
        return
    less = (when is not None and comes_less(each, when, now)) or _LOUD[tell or entry.tell] < _LOUD[entry.tell]
    if do == "resume" or (do == "change" and not less):
        return
    if entry.ends_when:
        how = f"Your person said “{entry.ends_when}”: only if that is so now, call drop"
    else:
        how = (
            "Your person named no end, so only they end or pause it, in the chat. That this time is done is no reason. "
            "If you think it could end, say so in your report"
        )
    msg = f"Nothing has changed: it comes {when_of(entry.when, now)}, next {moment_of(comes, now)}. {how}"
    raise HeinzelError(msg)


def goes_on(each: Kept, now: datetime) -> str:
    """What a run hears about the times after it."""
    comes, ends = next_at(each, now), each.entry.ends_when
    soon = f", next {moment_of(comes, now)}" if comes is not None else ""
    if not ends:
        return (
            f"It comes again by itself{soon}, also when this time is done: your person counts on it, and only they end "
            "it. If you think it could end, say so in your report."
        )
    return (
        f"It comes again by itself{soon}. Your person said “{ends}”: only if that is so now, drop it with wake_me; "
        "else it goes on."
    )


class Endings:
    """What one run ends: it goes when the run is through, so that a run which fails ends nothing unseen."""

    def __init__(self, crud: "SessionCrud", journal: "OwnJournal", session: str) -> None:
        """Keep where the entries stand."""
        self._crud, self._journal, self._session = crud, journal, session
        self._waiting = dict[str, tuple[OwnEntry, "Author"]]()
        self.through = False
        """Whether the turn came to its end by itself; one that was cut off ends nothing."""

    def add(self, entry: OwnEntry, author: "Author") -> str:
        """Let the entry go at the end of this run; what the model hears."""
        self._waiting[entry.entry_id] = entry, author
        return "It ends with this run; hz tells your person so, with an Undo. Say in your report what has come."

    def carry_out(self, now: datetime) -> list[str]:
        """Take them out now; hz's own words for each, which its person reads above the report.

        What the person paused or removed meanwhile is left to them.
        """
        lines = list[str]()
        if not self.through:
            self._waiting.clear()
        while self._waiting:
            entry_id, (entry, author) = self._waiting.popitem()
            try:
                if not self._journal.drop_entry(self._session, entry_id, author, watched=False):
                    continue
            except HeinzelError:
                continue
            lines.append(self._line(entry, now))
        return lines

    def _line(self, entry: OwnEntry, now: datetime) -> str:
        language = language_of(called(self._crud, self._session))
        what = f"{in_plain_words(entry.what)}, {when_of(entry.when, now, partial(times, language), language)}"
        line = say(language, "This has ended and does not come again: {what}.", what=what)
        if not entry.ends_when:
            return line
        return f"{line} {say(language, 'You said: {words}.', words=quotation(language, entry.ends_when))}"


__all__ = ["Endings", "goes_on", "named_end", "refuse_to_end"]
