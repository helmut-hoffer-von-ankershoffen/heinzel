"""What became of the suggestions you sent: a small list on this computer, read against your tracker.

The list holds what was sent from here and how it stood at the last look. A look asks the tracker for what changed
since the one before (`Tracker.issues_updated`); an issue counts as done once it has a `closed_at`. Whoever asks for
the list sees a fresh look; only the background job writes one down, so it alone tells you that something is done, once.
"""

__lazy_modules__ = ["heinzel.modules.suggest._service"]

import fcntl
import logging
import os
import secrets
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from pydantic import AwareDatetime, Field

from heinzel import HeinzelError, Issue, NoticeKind, Notifications, Tracker, Window
from heinzel.modules.suggest._models import Followed, Kind, SuggestionList
from heinzel.modules.suggest._service import one_line
from heinzel.services.core._durable_state import load, lock_exclusive
from heinzel.services.core._logging import log_event
from heinzel.spec._model import BaseModel

WHAT = "The list of your suggestions"
ROUTE = "/?panel=suggestions"
COMMAND = "hz suggest list"
KEPT = 200
"""So many suggestions stay in the list, the newest."""
FOLLOWED = timedelta(days=365)
"""So long an open suggestion is looked after."""
SETTLED = timedelta(days=60)
"""So long after it was done one is still looked at: it can be opened again, or get its release."""
OVERLAP = timedelta(hours=1)
"""A look begins this long before the one before: the tracker's clock may be behind this one."""
_log = logging.getLogger("heinzel.suggest")


class Kept(BaseModel):
    """One line of the list as it is written down."""

    project: str = Field(description="The project in the tracker it was sent to.")
    shown: Followed = Field(description="What people see of it.")


class Book(BaseModel):
    """The file: what was sent, oldest first, and when the background job last looked."""

    looked_at: AwareDatetime | None = None
    sent: list[Kept] = Field(default_factory=list[Kept])


class Suggestions:
    """The list in the owner's state directory, changed under a lock and replaced whole."""

    def __init__(self, state_dir: Path) -> None:
        """Keep it below `state_dir`."""
        self.path = state_dir / "suggestions" / "sent.json"

    def read(self) -> Book:
        """The list as it was last written down.

        Raises:
            StateUnreadableError: If the file is there but can't be read.
        """
        return load(self.path, WHAT, Book.model_validate_json, Book)

    @contextmanager
    def _changed(self) -> Generator[Book]:
        """Hold the list to change it; it is written down when the block ends.

        Yields:
            The list.
        """
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(self.path.with_suffix(".lock"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(descriptor, "a") as handle:
            lock_exclusive(handle, WHAT)
            try:
                book = self.read()
                yield book
                self._write(book)
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def _write(self, book: Book) -> None:
        temporary = self.path.with_name(f".{self.path.name}-{secrets.token_hex(4)}.tmp")
        try:
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                file.write(book.model_dump_json(indent=2))
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)

    def follow(self, project: str, issue: Issue, kind: Kind, now: datetime) -> bool:
        """Add the issue just filed; whether it could be written down. The issue is there either way."""
        shown = Followed(key=issue.key, title=issue.title, url=issue.url, kind=kind, sent_at=now, state=issue.state)
        try:
            with self._changed() as book:
                book.sent = [*book.sent, Kept(project=project, shown=shown)][-KEPT:]
        except (OSError, HeinzelError):
            log_event(_log, "suggest.follow.failed", level=logging.WARNING, exc_info=True)
            return False
        return True

    def settle(self, looked: Sequence[Kept], now: datetime, tell: Callable[[Followed], bool]) -> list[Followed]:
        """Write a look down and `tell` of each one that is done since; those that were told.

        One that `tell` could not record stays as it was, so the next look tells of it.
        """
        fresh = {(kept.project, kept.shown.key): kept.shown for kept in looked}
        told: list[Followed] = []
        with self._changed() as book:
            for kept in book.sent:
                shown = fresh.get((kept.project, kept.shown.key))
                if shown is None or shown == kept.shown:
                    continue
                if shown.done_at is not None and kept.shown.done_at is None:
                    if not tell(shown):
                        continue
                    told.append(shown)
                kept.shown = shown
            book.looked_at = now
        return told


def waiting(book: Book, now: datetime) -> list[Kept]:
    """The suggestions still looked after: open ones, and done ones for a while."""
    return [
        kept
        for kept in book.sent
        if now - kept.shown.sent_at < FOLLOWED and (kept.shown.done_at is None or now - kept.shown.done_at < SETTLED)
    ]


def look(tracker: Tracker, book: Book, now: datetime) -> list[Kept]:
    """The list as the tracker has it now.

    Raises:
        HeinzelError: If the tracker can't be asked.
    """
    found: dict[tuple[str, str], Issue] = {}
    watched = waiting(book, now)
    for project in dict.fromkeys(kept.project for kept in watched):
        oldest = min(kept.shown.sent_at for kept in watched if kept.project == project)
        since = min(max(oldest, book.looked_at or oldest), now) - OVERLAP
        for issue in tracker.issues_updated(project, Window(since=since, until=now + OVERLAP)):
            found[project, issue.key] = issue
    return [_now(kept, found.get((kept.project, kept.shown.key))) for kept in book.sent]


def _now(kept: Kept, issue: Issue | None) -> Kept:
    if issue is None:
        return kept
    shown = kept.shown.model_copy(
        update={
            "title": issue.title,
            "url": issue.url,
            "state": issue.state,
            "done_at": issue.closed_at,
            "released_in": issue.released_in,
        }
    )
    return kept.model_copy(update={"shown": shown})


def listed(book: Book, looked: Sequence[Kept] | None, problem: str | None) -> SuggestionList:
    """The list for people, newest first."""
    kept = book.sent if looked is None else looked
    return SuggestionList(suggestions=[each.shown for each in reversed(kept)], problem=problem)


def done_key(shown: Followed) -> str:
    """What makes the notice that `shown` is done the same one; closed again after a reopening it is another."""
    return f"suggest:done:{shown.key}:{shown.done_at.isoformat() if shown.done_at else ''}"


def tell_done(notifications: Notifications, shown: Followed) -> bool:
    """Tell the person that a suggestion is done; whether that is settled (also when they want no such notices)."""
    where = f"It comes with {one_line(shown.released_in)}." if shown.released_in else "Open it to see what was done."
    recorded = notifications.emit_once(
        NoticeKind.PLUGIN,
        f"Done: {one_line(shown.title)}",
        f"You suggested this. {where}",
        route=ROUTE,
        command=COMMAND,
        key=done_key(shown),
    )
    return recorded or notifications.switched_off(NoticeKind.PLUGIN)


__all__ = ["Book", "Kept", "Suggestions", "done_key", "listed", "look", "tell_done", "waiting"]
