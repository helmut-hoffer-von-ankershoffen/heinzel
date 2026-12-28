"""When each MCP server was used last and what went wrong last, for the person's list of places (ADR 0216).

One small private file, without what was asked or answered. A use is noted once a minute at most.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import json
import re
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, cast

from heinzel import HeinzelError
from heinzel.services.core._private_control import private_read, private_write

MINUTE = 60.0
_PLAIN = (
    (re.compile(r"needs your sign-in|sign-in there has ended|no longer takes the sign-in"), "It needs your sign-in."),
    (re.compile(r"answers only the apps"), "It answers only the apps its maker knows."),
    (re.compile(r"doesn't let your account"), "It doesn't let your account do that."),
    (re.compile(r"could not be reached"), "hz could not reach it."),
    (re.compile(r"did not answer|gave no answer|was lost"), "It did not answer in time."),
    (re.compile(r"could not be started|did not start"), "Its program did not start."),
    (re.compile(r"stopped"), "Its program ended by itself."),
    (re.compile(r"refused|answered"), "It refused what was asked."),
)


def plain(problem: str) -> str:
    """What went wrong, for the person: never the server's own words, nor its name, which stands beside it."""
    return next((words for pattern, words in _PLAIN if pattern.search(problem)), "Something went wrong there.")


@dataclass(frozen=True, slots=True)
class Note:
    """What is known of one server; the times are ISO texts."""

    used: str = ""
    fault: str = ""
    at: str = ""


class Diary:
    """The notes in `path`; None keeps them in memory only."""

    def __init__(self, path: Path | None, now: Callable[[], float] = time.time) -> None:
        """Keep the notes in `path`."""
        self._path = path
        self.now = now
        self._lock = threading.Lock()
        self._notes: dict[str, Note] = {}
        self._written: dict[str, float] = {}

    def of(self, place: str) -> Note:
        """The note of one place."""
        return self._read().get(place, Note())

    def used(self, place: str) -> None:
        """It answered now, so what went wrong before is over."""
        now = self.now()
        with self._lock:
            if now - self._written.get(place, 0.0) < MINUTE:
                return
            self._written[place] = now
            self._change(place, lambda _: Note(used=_iso(now)))

    def fine(self, place: str) -> None:
        """It said what it offers, so what went wrong before is over."""
        with self._lock:
            if self._read().get(place, Note()).fault:
                self._change(place, lambda note: Note(used=note.used))

    def failed(self, place: str, problem: str) -> None:
        """Something went wrong there now."""
        with self._lock:
            self._written.pop(place, None)  # the next answer is noted at once
            self._change(place, lambda note: replace(note, fault=plain(problem), at=_iso(self.now())))

    def forget(self, place: str) -> None:
        """The place is gone."""
        with self._lock:
            self._written.pop(place, None)
            self._change(place, lambda _: None)

    def _read(self) -> dict[str, Note]:
        if self._path is None:
            return dict(self._notes)
        try:
            said = cast("dict[str, dict[str, Any]]", json.loads(private_read(self._path)))
            return {place: Note(**note) for place, note in said.items()}
        except (HeinzelError, OSError, ValueError, TypeError, AttributeError):
            return {}

    def _change(self, place: str, change: Callable[[Note], Note | None]) -> None:
        notes = self._read()
        changed = change(notes.pop(place, Note()))
        if changed is not None:
            notes[place] = changed
        self._notes = notes
        if self._path is not None:
            with contextlib.suppress(HeinzelError, OSError):  # the server works also where hz can't note it
                private_write(self._path, json.dumps({name: asdict(note) for name, note in notes.items()}))


def _iso(at: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at))


__all__ = ["Diary", "Note", "plain"]
