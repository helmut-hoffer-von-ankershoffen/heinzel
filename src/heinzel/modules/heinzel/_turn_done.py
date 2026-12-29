"""What a step of a turn was done to: the file, the note, the Heinzel written to, the command (ADR 0236).

The record of a turn says which tools it used. An answer that is stopped has no words of its own, so without the names
neither its person nor the next answer knows which of five files are there, and it makes them again. A name is taken
from what hz itself answered, or for a message and a command from what the Heinzel called it; never from other text.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_unread",
]

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Final, cast

from pydantic import JsonValue

from heinzel import SessionEvent, clean_text
from heinzel.modules.heinzel._job_unread import unmarked

MOST_NAMED: Final = 5
"""So many are named; the others are counted."""
_LONGEST: Final = 120
_ADDRESS: Final = re.compile(r":/(?=/)|www\.", re.IGNORECASE)
_INSIDE: Final = re.compile(r"(?<=\w)\\_(?=\w)")
"""A line within a word, which Markdown leaves alone."""
_ANSWERS: Final = {
    "file_make": "is in",
    "picture_change": "is in",
    "bundle_write": "is in",
    "note_write": "note",
    "note_delete": "note",
}
"""Where the answer of a tool has the name; of a note the id: the record stays as it is when the note is deleted."""
UNNAMED: Final = frozenset({"note:write", "note:delete"})
"""Tools whose record has an id, which says nothing to a person."""
_NAMED: Final = frozenset(name.replace("_", ":", 1) for name in (*_ANSWERS, "message_send", "run"))


def subject_of(tool: str, arguments: Mapping[str, JsonValue], answer: str, known: Sequence[str] = ()) -> str:
    """The name of what a call has just made, changed, written to or run, on one line; empty if it did nothing.

    `known`: what hz itself found: whom a message went to, or the files that are different since a `run`.
    """
    tool = tool.replace(":", "_")
    if tool == "message_send":
        return _line(known)
    if tool == "run":
        commands = arguments.get("commands")
        those = commands if isinstance(commands, list) else []
        run = _line(each.get("name") for each in those if isinstance(each, dict))
        return _line([f"{run} (files: {in_words(known)})"]) if run and known else run
    if tool not in _ANSWERS or not answer.startswith("{"):
        return ""
    try:
        said = cast("dict[str, JsonValue]", json.loads(answer))
    except ValueError:
        return ""
    if tool.startswith("note_") and "hz_says" not in said:  # it only heard of one that is there
        return ""
    return _line([said.get(_ANSWERS[tool])])


def _line(names: Iterable[JsonValue]) -> str:
    said = ", ".join(" ".join(clean_text(each).split()) for each in names if isinstance(each, str) and each.strip())
    return said if len(said) <= _LONGEST else said[: _LONGEST - 1].rstrip() + "…"


def names_of(events: Iterable[SessionEvent], turn: str) -> dict[str, list[str]]:
    """What the turn's finished steps were done to, by the tool's activity name; each once, in order."""
    found = dict[str, list[str]]()
    for event in events:
        tool, about = event.data.get("tool"), event.data.get("about")
        if event.kind != "interactive.tool" or event.turn != turn or event.data.get("status") != "completed":
            continue
        if isinstance(tool, str) and tool in _NAMED and isinstance(about, str) and about:
            here = found.setdefault(tool, [])
            if about not in here:
                here.append(about)
    return found


def quoted(name: str) -> str:
    """A name inside hz's own words, which the page reads as Markdown: it draws no link and no bold in it.

    An address becomes a link there even with a backslash in it, so it gets a space; nothing is taken out, for what is
    left could make a new one.
    """
    apart = _ADDRESS.sub(lambda found: f"{found[0][:-1]} {found[0][-1]}", name).replace("@", " @")
    return f"“{_INSIDE.sub('_', unmarked(apart))}”"


def in_words(names: Sequence[str]) -> str:
    """Five of them, and how many more there are."""
    more = len(names) - MOST_NAMED
    return ", ".join(names[:MOST_NAMED]) + (f" and {more} more" if more > 0 else "")


__all__ = ["MOST_NAMED", "UNNAMED", "in_words", "names_of", "quoted", "subject_of"]
