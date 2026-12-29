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
from heinzel.kernel import clean_text, redact_emails
from heinzel.services.core._private_control import private_read, private_write

MINUTE = 60.0
_CLAUDE = re.compile(
    r"Claude could not reach|Claude did not (?:answer|run it)|Claude could not finish it|Claude Code is not installed"
    r"|Sign in to Claude|Update Claude Code|Your organization does not allow"
)
"""What hz says itself about the person's Claude account; it stands as it is."""
_LOCKED = re.compile(
    r"full disk access|authorization denied"
    r"|^(?=.*operation not permitted)(?=.*(?:\b(?:Library|Documents|Desktop|Downloads)/|\.(?:db|sqlite\w*)\b))",
    re.IGNORECASE | re.MULTILINE,
)
"""macOS keeps a program from a file; "Operation not permitted" alone is also said of a port or another program."""
_MESSAGES = re.compile(r"chat\.db|Library/Messages|imessage", re.IGNORECASE)
NO_MESSAGES = "macOS doesn't let it read your messages. Allow Heinzelmännchen Full Disk Access."
NO_FILES = "macOS doesn't let it read what it needs. Allow Heinzelmännchen Full Disk Access."
"""The faults a press on the row can lead out of."""
_LAST_LINE = 160
_PLAIN = (
    (re.compile(r"needs a new sign-in in Claude"), "It needs a new sign-in in Claude."),
    (re.compile(r"needs your sign-in|sign-in there has ended|no longer takes the sign-in"), "It needs your sign-in."),
    (re.compile(r"answers only the apps"), "It answers only the apps its maker knows."),
    (re.compile(r"doesn't let your account"), "It doesn't let your account do that."),
    (re.compile(r"could not be reached"), "hz could not reach it."),
    (re.compile(r"did not answer|gave no answer|was lost"), "It did not answer in time."),
    (re.compile(r"could not be started|did not start"), "Its program did not start."),
    (re.compile(r"stopped|is not running"), "Its program ended by itself."),
    (re.compile(r"refused|answered"), "It refused what was asked."),
)


def _ended(said: str) -> str:
    """Why a program ended, by the last lines it wrote; empty if it wrote none."""
    if _LOCKED.search(said):
        return NO_MESSAGES if _MESSAGES.search(said) else NO_FILES
    lines = [" ".join(redact_emails(clean_text(line)).split()) for line in said.splitlines()]
    last = next((line for line in reversed(lines) if line), "")
    cut = last if len(last) <= _LAST_LINE else f"{last[: _LAST_LINE - 1].rstrip()}…"
    return f"Its program ended by itself. It said: {cut}" if cut else ""


def plain(problem: str, said: str = "") -> str:
    """What went wrong, for the person: hz's words, without the name of the server, which stands beside it.

    `said`, the last a program wrote before it ended, is told only where it did end.
    """
    if (own := _CLAUDE.search(problem)) is not None:
        return f"{problem[own.start() :].rstrip('.')}."
    if re.search(r"stopped|did not start|is not running", problem) and (ended := _ended(said)):
        return ended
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

    def failed(self, place: str, problem: str, said: str = "") -> None:
        """Something went wrong there now; `said` is the last its program wrote."""
        with self._lock:
            self._written.pop(place, None)  # the next answer is noted at once
            self._change(place, lambda note: replace(note, fault=plain(problem, said), at=_iso(self.now())))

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


__all__ = ["NO_FILES", "NO_MESSAGES", "Diary", "Note", "plain"]
