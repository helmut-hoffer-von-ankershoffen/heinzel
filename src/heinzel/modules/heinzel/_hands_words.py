"""How hz says what it did in its person's calendar, in the language of the chat (ADR 0248).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._asked_for",
    "heinzel.modules.heinzel._said_language",
]

import re
from datetime import timedelta
from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._asked_for import split, wished
from heinzel.modules.heinzel._calendar_hands import Done, Kept, flat, when_said, words_in
from heinzel.modules.heinzel._file_hands import FileDone
from heinzel.modules.heinzel._said_language import say as said
from heinzel.modules.heinzel._said_language import times

if TYPE_CHECKING:
    from datetime import date, datetime

_DAYS: Final = (
    ("monday", "montag"),
    ("tuesday", "dienstag"),
    ("wednesday", "mittwoch"),
    ("thursday", "donnerstag"),
    ("friday", "freitag"),
    ("saturday", "samstag", "sonnabend"),
    ("sunday", "sonntag"),
)
_SOON: Final = (("today", "heute"), ("tomorrow", "morgen"))
_NEAR: Final = 13
"""Days for which the name of a weekday still says which one is meant."""


_MONTHS: Final = (
    "jan(?:uary|uar|ner)?",
    "feb(?:ruary|ruar)?",
    "mar(?:ch|z)?",
    "apr(?:il)?",
    "may|mai",
    "jun[ei]?",
    "jul(?:y|i)?",
    "aug(?:ust)?",
    "sept?(?:ember)?",
    "o[ck]t(?:ober)?",
    "nov(?:ember)?",
    "de[cz](?:ember)?",
)
_MONTH: Final = "|".join(_MONTHS)
_NUMBER: Final = r"(?<![\d.:/-])(\d{1,2})"
_DATES: Final = re.compile(
    rf"(?P<iso>(?<!\d)(\d{{4}})-(\d\d)-(\d\d)(?!\d))"
    rf"|{_NUMBER}(?:[snrt][tdh]|\.)?\s*(?:of\s+)?\b({_MONTH})\b(?:\.?,?\s*(\d{{4}}))?"
    rf"|\b({_MONTH})\b\.?\s*(?:the\s+)?(\d{{1,2}})(?!\d|:)(?:[snrt][tdh])?\b(?:,?\s*(\d{{4}}))?"
    rf"|{_NUMBER}\.\s?(\d{{1,2}})\.((?:\s?\d{{4}}|\d\d)(?![\d:]))?"
    rf"|(?P<slash>(?<!\d)\d{{1,2}}/\d{{1,2}}(?:/\d{{2,4}})?(?!\d))"
)
"""A day with its month: 2027-01-08, 8 January 2027, January 8th, 8.1.2027. With slashes nobody knows which is which."""
_TIME: Final = re.compile(r"\d{1,2}:\d\d")
_ALONE: Final = re.compile(r"(?<!\d)\d{1,2}(?!\d)")


# “i[s]t”, “w[a]r”, “h[a]t” and “ha[b]e” are plain German words, written so for the spelling check.
_ONLY_ASKS: Final = re.compile(
    r"\W*(?:is|are|was|were|does|did|has|(?:do|am|have) (?:i|we)|when|what|where|who|why|how|which"
    r"|i[s]t|sind|w[a]r|waren|h[a]t|(?:ha[b]e?|bin) ich|wann|wo|wer|wie|warum|welche\w*)\b",
    re.IGNORECASE,
)
"""How a question begins, for one that is written without its question mark."""


def is_order(message: str) -> bool:
    """Whether every part of a message may be a wish: “Can you move it?” is, “Is it on Friday?” and a no are not."""
    return all(wished(each) and not _ONLY_ASKS.match(each) for each in split(message) if each.strip())


def _month(name: str) -> int:
    return next(at for at, each in enumerate(_MONTHS, start=1) if re.fullmatch(each, name))


def _dates_in(text: str) -> list[tuple[int, int, int]]:
    """Every day a text names with its month, as year, month and day; the year is 0 when it is not named."""
    found = list[tuple[int, int, int]]()
    for each in _DATES.finditer(text):
        _, y, m, d, d2, m2, y2, m3, d3, y3, d4, m4, y4, _ = each.groups()
        if y:
            found.append((int(y), int(m), int(d)))
        elif d2 or d3:
            found.append((int(y2 or y3 or 0), _month(m2 or m3), int(d2 or d3)))
        elif d4:
            found.append((int(y4 or 0) + (2000 if len(y4 or "") == 2 else 0), int(m4), int(d4)))  # noqa: PLR2004
        else:
            found.append((0, 0, 0))
    return found


def day_said(message: str, day: "date", today: "date", hour: int | None = None) -> bool:
    """Whether a message names `day`: with its month, by its weekday, as today or tomorrow, or by its number alone.

    A day named with its month is the only one that counts then. Without a year it is the next such day, and a number
    alone is the next day of that number; `hour` is the number that says the hour instead.
    """
    ahead, text = (day - today).days, flat(message)
    if ahead < 0:
        return False
    if dates := _dates_in(text):
        next_one = ahead < 365  # noqa: PLR2004 - the same day a year later is another one
        return any((m, d) == (day.month, day.day) and (y == day.year if y else next_one) for y, m, d in dates)
    words = words_in(message)
    if ahead < len(_SOON) and words & set(_SOON[ahead]):
        return True
    if ahead <= _NEAR and any(word.startswith(_DAYS[day.weekday()]) for word in words):
        return True
    numbers = [int(each) for each in _ALONE.findall(_TIME.sub(" ", text))]
    clocks = [int(each[:-3]) for each in _TIME.findall(text)]
    if hour in numbers and hour not in clocks:
        numbers.remove(hour)
    return day.day in numbers and all((today + timedelta(days=each)).day != day.day for each in range(ahead))


def _time(language: str, start: "datetime", end: "datetime", *, all_day: bool) -> str:
    return times(language, when_said(start, end, all_day=all_day))


def bare_line(entry: Kept) -> str:
    """The entry on a card: its title and its time."""
    return f"{entry.title}, {when_said(entry.start, entry.end, all_day=entry.all_day)}"


def line_of(done: Done, language: str = "", *, bare: bool = False) -> str:
    """What was done, as one line; `bare`: only which entry."""
    entry = done.after or done.before
    if entry is None:
        return ""
    if bare:
        return bare_line(entry)
    now = _time(language, entry.start, entry.end, all_day=entry.all_day)
    more = ""
    if done.did == "cancel":
        line = said(language, "Cancelled: “{title}”, {when}.", title=entry.title, when=now)
    elif done.did == "put":
        line = said(language, "In your calendar: “{title}”, {when}.", title=entry.title, when=now)
        more = said(language, "It repeats.") if done.whole_series else ""
    elif done.before is not None and (done.before.start, done.before.end) != (entry.start, entry.end):
        old = _time(language, done.before.start, done.before.end, all_day=done.before.all_day)
        line = said(language, "Moved: “{title}” is {when} now. Before: {old}.", title=entry.title, when=now, old=old)
    else:
        line = said(language, "Changed: “{title}”, {when}.", title=entry.title, when=now)
    if done.whole_series and done.did != "put":
        more = said(language, "Every one of the series.")
    return " ".join(filter(None, [line, more]))


def file_line(done: FileDone, language: str = "", *, link: bool = True) -> str:
    """What was done with a file, as one line; `link`: with its address, for the text of an answer."""
    now, before = done.after, done.before
    if done.did == "trash":
        return said(language, "In the trash: “{title}”.", title=now.title)
    escaped = "".join("\\" + each if each in "[]\\" else each for each in now.title)
    file = f"[{escaped}]({now.url})" if link else f"“{now.title}”"
    if done.did == "make":
        return said(language, "Made: {file}.", file=file)
    if before is not None and before.title != now.title:
        return said(language, "Renamed: “{old}” is {file} now.", old=before.title, file=file)
    if before is not None and before.folder != now.folder:
        return said(language, "Moved to another folder: {file}.", file=file)
    return said(language, "Changed: {file}.", file=file)


def beside_line(language: str, others: int, *, sure: bool) -> str:
    """What else is at the time of a new entry; empty when nothing is and everything was read."""
    if others:
        one = said(language, "One more entry is at that time.")
        return one if others == 1 else said(language, "{n} more entries are at that time.", n=str(others))
    return "" if sure else said(language, "Not every calendar could be read, so something else may be at that time.")


__all__ = ["bare_line", "beside_line", "day_said", "file_line", "is_order", "line_of", "said"]
