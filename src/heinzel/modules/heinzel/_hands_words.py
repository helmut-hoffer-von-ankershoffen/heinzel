"""How hz says what it did in its person's calendar, in the language of the chat (ADR 0248).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._said_language"]

from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._calendar_hands import Done, Kept, when_said, words_in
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


def day_said(message: str, day: "date", today: "date") -> bool:
    """Whether a message names `day` by its weekday, or as today or tomorrow; only whole names count."""
    ahead, words = (day - today).days, words_in(message)
    if 0 <= ahead < len(_SOON) and words & set(_SOON[ahead]):
        return True
    return 0 <= ahead <= _NEAR and any(word.startswith(_DAYS[day.weekday()]) for word in words)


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


__all__ = ["bare_line", "beside_line", "day_said", "file_line", "line_of", "said"]
