"""How hz says what it did in its person's calendar, in the language of the chat (ADR 0248).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._said_language"]

from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._calendar_hands import Done, Kept, when_said
from heinzel.modules.heinzel._file_hands import FileDone
from heinzel.modules.heinzel._said_language import times

if TYPE_CHECKING:
    from datetime import datetime

_GERMAN: Final = {
    "In your calendar: “{title}”, {when}.": "In deinem Kalender: „{title}“, {when}.",
    "Moved: “{title}” is {when} now. Before: {old}.": "Verschoben: „{title}“ ist jetzt {when}. Vorher: {old}.",
    "Changed: “{title}”, {when}.": "Geändert: „{title}“, {when}.",
    "Cancelled: “{title}”, {when}.": "Abgesagt: „{title}“, {when}.",
    "Suggested in your calendar: “{title}”, {when}.": "Vorschlag in deinem Kalender: „{title}“, {when}.",
    "Made: [{title}]({url}).": "Angelegt: [{title}]({url}).",
    "Changed: [{title}]({url}).": "Geändert: [{title}]({url}).",
    "Renamed: “{old}” is [{title}]({url}) now.": "Umbenannt: „{old}“ heißt jetzt [{title}]({url}).",
    "Moved to another folder: [{title}]({url}).": "In einen anderen Ordner verschoben: [{title}]({url}).",
    "In the trash: “{title}”.": "Im Papierkorb: „{title}“.",
    "Taken back: {line}": "Zurückgenommen: {line}",
    "Its guests get a mail about that, so press Undo below that answer: {line}": (
        "Die Gäste bekommen eine Mail darüber, also drücke Rückgängig unter dieser Antwort: {line}"
    ),
    "It repeats.": "Der Termin wiederholt sich.",
    "Every one of the series.": "Das gilt für die ganze Serie.",
    "One more entry is at that time.": "Zur selben Zeit steht noch ein Termin.",
    "{n} more entries are at that time.": "Zur selben Zeit stehen noch {n} Termine.",
    "Not every calendar could be read, so something else may be at that time.": (
        "Nicht jeder Kalender ließ sich lesen, also kann zur selben Zeit noch etwas stehen."
    ),
}


def said(language: str, line: str, /, **parts: str) -> str:
    """Hz's `line` with its `parts`."""
    return (_GERMAN[line] if language == "German" else line).format(**parts)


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


def file_line(done: FileDone, language: str = "") -> str:
    """What was done with a file, as one line with its link."""
    now, before = done.after, done.before
    title, url = "".join("\\" + each if each in "[]\\" else each for each in now.title), now.url
    if done.did == "make":
        return said(language, "Made: [{title}]({url}).", title=title, url=url)
    if done.did == "trash":
        return said(language, "In the trash: “{title}”.", title=now.title)
    if before is not None and before.title != now.title:
        return said(language, "Renamed: “{old}” is [{title}]({url}) now.", old=before.title, title=title, url=url)
    if before is not None and before.folder != now.folder:
        return said(language, "Moved to another folder: [{title}]({url}).", title=title, url=url)
    return said(language, "Changed: [{title}]({url}).", title=title, url=url)


def beside_line(language: str, others: int, *, sure: bool) -> str:
    """What else is at the time of a new entry; empty when nothing is and everything was read."""
    if others:
        one = said(language, "One more entry is at that time.")
        return one if others == 1 else said(language, "{n} more entries are at that time.", n=str(others))
    return "" if sure else said(language, "Not every calendar could be read, so something else may be at that time.")


__all__ = ["bare_line", "beside_line", "file_line", "line_of", "said"]
