"""Whether the person's own message names the time of a change (ADR 0198).

Once words from outside are in a chat, a change of the Heinzel waits on a card, for hz can't tell whose wish it is. A
clock time that stands in the message the person has just written is theirs, so that change counts at once. Words never
do: "never forward my mail" holds all the words of its opposite. Neither does how often a job runs, nor on which days.
And no time does in a sentence that says no to something, for it may be the time they don't want, nor in a question that
asks for no change.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._one_day",
    "heinzel.modules.heinzel._task_times",
]

import re
from collections.abc import Iterable
from typing import Final

from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.heinzel._one_day import apart
from heinzel.modules.heinzel._task_times import timeless

_BEFORE: Final = r"\b(?:at|it|um|auf)\s+"
_AFTER: Final = (
    r"(?=\s*(?:$|[!;]|\.(?!\d)|(?:now|again|in the (?:morning|afternoon|evening))\b"
    r"|(?:,\s*)?(?:\||(?:please|bitte|and|und|instead|but|aber)\b)))"
)
"""What stands around a number that is a clock time by itself: “make it 9”, “at 9, please”; not “at 9 people”, “5
lines”, “at 6, now 8 people” or “what is on at 3?”."""
_CLOCK: Final = re.compile(r"(?<![\d.:,])(\d{1,2}):(\d{2})(?![\d.:,]*\d)\s*(am|pm)?\b", re.IGNORECASE)
_DOTTED: Final = re.compile(r"(?<![\d.:,])(\d{1,2})\.(\d{2})\s*(am|pm|uhr)\b", re.IGNORECASE)
_DOTTED_ALONE: Final = re.compile(rf"{_BEFORE}(\d{{1,2}})\.(\d{{2}})(){_AFTER}", re.IGNORECASE)
"""“06:30”, “6.30 pm”, “make it 6.30”; no date, no price, no version and no sum of three parts."""
_HOUR: Final = re.compile(r"(?<![\d.:,])(\d{1,2})\s*(am|pm|uhr|o.?clock)\b", re.IGNORECASE)
_BARE: Final = re.compile(rf"{_BEFORE}(\d{{1,2}}){_AFTER}", re.IGNORECASE)
_CLAUSES: Final = re.compile(r"[.!?;](?!\d)|\b(?:but|instead|sondern|aber)\b", re.IGNORECASE)
_NO: Final = re.compile(
    r"\b(?:not|never|cannot|stop\w*|don.?t|nicht|nie|niemals|kein\w*|leave it|as it is)\b|\wn\Wt\b", re.IGNORECASE
)
"""“never make it 9”, “it isn't at 9”, “leave it”; a plain “No, make it 9” is no such word."""
_TIME: Final = r"\d{1,2}(?:[:.]\d{2})?(?:\s*(?:am|pm|uhr|o.?clock)\b)?"
# “o[d]er” and “i[s]t” are plain German words, written so that the spelling check does not take them for English ones.
_LEFT_OUT: Final = re.compile(
    r"\b(?:instead of|rather than|(?:an)?statt|au(?:ß|ss)er|except|without|ohne|no|(?:any|every)\w*(?: time)? but)\s+"
    rf"(?:(?:at|for|um)\s+)?{_TIME}(?:\s*(?:and|or|und|o[d]er)\s+(?:(?:at|um)\s+)?{_TIME})*"
    rf"|\b(?:not|nicht)\s+(?:mehr\s+)?(?:(?:at|for|um)\s+)?{_TIME}"
    rf"(?:\s*(?:,|\b(?:and|or|nor|und|o[d]er|noch)\b)\s*(?:(?:at|um)\s+)?{_TIME})*(?=\s*(?:$|[.!?;]))"
    rf"|\b{_TIME}\s+(?:was|were|war|waren|(?:is|i[s]t)\s+(?:wrong|too|falsch|zu))\b",
    re.IGNORECASE,
)
"""“08:00 instead of 06:30”, “anything but 06:30”, “no 06:30 please”, “06:30 was wrong”: only that one time is out.
So it is with a “not at 7” at the end of a sentence; any other “not” is about all of it."""
_ASKS: Final = re.compile(
    r"\b(?:(?:can|could|would|will) you|(?:kannst|könntest|würdest) du|please|bitte|(?:what|how) about)\b"
    r"|^\W*(?:(?:and|then|ok|okay)\W+)*make it\b",
    re.IGNORECASE,
)
_WHAT: Final = re.compile(
    r"\b(?:what(?! about)|when|where|who|why|how(?! about)|which|was|wann|wo|wer|warum|wie|welche\w*)\b", re.IGNORECASE
)
"""“Can you make it 06:30?” asks for a change; “What is on at 3 pm?” and “Did you make it 06:30?” do not."""
_HOURS: Final = 12


def _at(hour: str, minute: str, half: str) -> set[str]:
    """The times one mention may mean: “7” without a word for the half of the day is also the evening's."""
    at = int(hour)
    half = half.casefold()
    if half in {"am", "pm"}:
        meant = {at % _HOURS + (_HOURS if half == "pm" else 0)} if 1 <= at <= _HOURS else set[int]()
    else:
        meant = {at, at + _HOURS} if at < _HOURS else {at}
    return {f"{each:02d}:{minute}" for each in meant if each < 2 * _HOURS and int(minute) < 60}  # noqa: PLR2004


def _split(message: str) -> list[str]:
    """The message in pieces, each with the sign it ends with: a question mark says that it is no wish."""
    ends = [found.end() for found in _CLAUSES.finditer(message)]
    return [message[start:end] for start, end in zip([0, *ends], [*ends, len(message)], strict=True)]


def _wished(clause: str) -> bool:
    """Whether a time in this piece can be a wish: it says no to nothing, and as a question it asks for a change."""
    if clause.rstrip().endswith("?") and (_WHAT.search(clause) or not _ASKS.search(clause)):
        return False
    return not _NO.search(clause)


split, wished = _split, _wished
"""The same for the files beside this one: one rule for a wish."""


def wishes(message: str) -> list[str]:
    """The pieces of a message that can hold a wish: none that says no to something, and no plain question."""
    return [each for each in _split(message) if _wished(each)]


def _named(message: str) -> set[str]:
    """Every clock time that stands in the message, but for what it says no to: “not at 7 but at 8” names 8."""
    message = " | ".join(filter(_wished, _split(_LEFT_OUT.sub(" | ", message))))
    # Keep one capture per spelling so a repeated time does not accumulate a set of possible times per mention.
    mentions = {found.groups("") for form in (_CLOCK, _DOTTED, _DOTTED_ALONE) for found in form.finditer(message)}
    mentions.update((found[1], "00", found[2]) for found in _HOUR.finditer(message))
    mentions.update((found[1], "00", "") for found in _BARE.finditer(message))
    return {clock for mention in mentions for clock in _at(*mention)}


def _times(message: str, old: JobWhen, new: JobWhen) -> bool:
    if any(getattr(old, name, None) != getattr(new, name, None) for name in ("of_month", "not_after")):
        return False
    if apart(old) != apart(new) or old.days != new.days or new.every_minutes is not None or not new.times:
        return False
    named = _named(message)
    added, gone = set(new.times) - set(old.times), set(old.times) - set(new.times)
    # A time that goes is named as well, or a named one takes its place.
    return added <= named and (gone <= named or len(gone) <= len(added)) and bool(added or gone)


def asks_for(message: str, old: HeinzelJob, new: HeinzelJob) -> bool:
    """Whether only clock times differ between two states of a job, and the message names each of them."""
    moved = old.model_copy(update={"when": new.when})  # a task that named the old time names none after it
    return new in (moved, timeless(moved, old.when)) and _times(message, old.when, new.when)


def names_times(message: str, times: Iterable[str]) -> bool:
    """Whether each of these clock times stands in the message as a wish."""
    return set(times) <= _named(message)
