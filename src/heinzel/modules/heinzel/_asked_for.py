"""Whether the person's own message names the time of a change (ADR 0198).

Once words from outside are in a chat, a change of the Heinzel waits on a card, for hz can't tell whose wish it is. A
clock time that stands in the message the person has just written is theirs, so that change counts at once. Words never
do: "never forward my mail" holds all the words of its opposite. Neither does how often a job runs, nor on which days.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from typing import Final

from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen

_CLOCK: Final = re.compile(r"(?<![\d.:,])(\d{1,2})[:.](\d{2})(?![\d.:,]*\d)\s*(am|pm)?\b", re.IGNORECASE)
"""“06:30”, “6.30 pm”; no date, no version and no sum of three parts."""
_HOUR: Final = re.compile(r"(?<![\d.:,])(\d{1,2})\s*(am|pm|uhr|o.?clock)\b", re.IGNORECASE)
_BARE: Final = re.compile(
    r"\b(?:at|it|um|auf)\s+(\d{1,2})(?=\s*(?:$|[!?;,]|\.(?!\d)|(?:please|bitte|and|und|instead|now|again)\b))",
    re.IGNORECASE,
)
"""“make it 9”, “at 9, please”; not “at 9 people” or “5 lines”."""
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


def _named(message: str) -> set[str]:
    """Every clock time that stands in the message."""
    return set().union(
        *(_at(*found) for found in _CLOCK.findall(message)),
        *(_at(hour, "00", half) for hour, half in _HOUR.findall(message)),
        *(_at(hour, "00", "") for hour in _BARE.findall(message)),
    )


def _times(message: str, old: JobWhen, new: JobWhen) -> bool:
    if old.days != new.days or new.every_minutes is not None or not new.times:
        return False
    named = _named(message)
    added, gone = set(new.times) - set(old.times), set(old.times) - set(new.times)
    # A time that goes is named as well, or a named one takes its place.
    return added <= named and (gone <= named or len(gone) <= len(added)) and bool(added or gone)


def asks_for(message: str, old: HeinzelJob, new: HeinzelJob) -> bool:
    """Whether only clock times differ between two states of a job, and the message names each of them."""
    return old.model_copy(update={"when": new.when}) == new and _times(message, old.when, new.when)
