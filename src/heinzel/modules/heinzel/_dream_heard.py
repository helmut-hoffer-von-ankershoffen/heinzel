"""What a Heinzel has learned, for its next answers and its jobs: without it a night would change nothing (ADR 0223).

Its page also holds what others write there, and one read mail marks the whole page for good. So a turn hears a lesson
without a look at that mark when a night wrote it, letter for letter: hz's own record of the night says so, and a night
takes nothing from private data or from strangers. Every other line is heard while the page has no mark.

It goes along with every message, so it is short: the newest lessons, as many as have room.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._dream_check",
    "heinzel.modules.heinzel._note_profile",
    "heinzel.modules.heinzel._session_crud",
]

import contextlib
import hashlib
import json
import sqlite3
from typing import TYPE_CHECKING, Final

from pydantic import JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._dream_check import bare, is_over
from heinzel.modules.heinzel._note_profile import LEARNED, section_of
from heinzel.modules.heinzel._session_crud import SessionCrud

if TYPE_CHECKING:
    from collections.abc import Iterable

    from heinzel import SessionEvent
    from heinzel.modules.heinzel._note_book import NoteBook

MOST_BYTES: Final = 1_200
"""The most the lessons take in one question."""
LESSONS: Final = "lessons"
"""Where the record of a night names the lines it wrote below “What I learned”, each by its hash."""
_HOW: Final = (
    "What you learned from your person, the newest first. Work by it in this answer too. What they say now, and what "
    "you are there for, counts more."
)


def key_of_line(line: str) -> str:
    """What the record of a night keeps of a line: enough to know it again, and none of its words."""
    return hashlib.sha256(line.strip().encode()).hexdigest()[:32]


def written_by_nights(events: "Iterable[SessionEvent]") -> frozenset[str]:
    """The lines that nights wrote below “What I learned”."""
    found = set[str]()
    for event in events:
        if event.kind == "dream.ended" and isinstance(its := event.data.get(LESSONS), list):
            found |= {str(each) for each in its}
    return frozenset(found)


def learned(book: "NoteBook", session: str) -> dict[str, JsonValue] | None:
    """The line with its lessons; None without any. A page that can't be read never stops an answer."""
    with contextlib.suppress(HeinzelError, OSError, sqlite3.Error):
        with book.looking() as look:
            page = look.page_of(session)
        if page is None:
            return None
        lines = [line for line in section_of(book.opened(page).text, LEARNED).splitlines() if line.strip()]
        if page.mark and lines:
            by_nights = written_by_nights(book.kernel.resolve(SessionCrud).repository.control_read(session).events)
            lines = [line for line in lines if key_of_line(line) in by_nights]
        said: dict[str, JsonValue] = {"role": "learned", "how": _HOW}
        kept = list[JsonValue]()
        for line in reversed(lines):
            if is_over(line):
                continue
            if len(json.dumps({**said, "lessons": [*kept, bare(line)]}, ensure_ascii=False).encode()) > MOST_BYTES:
                break
            kept.append(bare(line))
        return {**said, "lessons": kept} if kept else None
    return None


__all__ = ["LESSONS", "MOST_BYTES", "key_of_line", "learned", "written_by_nights"]
