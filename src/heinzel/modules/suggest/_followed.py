"""What became of the suggestions you sent: a small list on this computer, read against the tracker that got them.

The list holds what was sent from here and how it stood at the last look. A look asks the tracker for what changed
since the one before (`Tracker.issues_updated`), and only about what that tracker got. The background job looks at an
open suggestion every time, at a closed one once a day for two weeks (it can be opened again, or get its release), and
then no more. Whoever asks for the list sees a fresh look at all of these; only the job writes one down, so it alone
tells you that something was closed, once.
An older hz did not write down which tracker got a suggestion. The one chosen now takes it up if it has an issue at the
very address that was written down: a key alone may be a stranger's. It is asked for it once a day for two weeks, since
one answer may lack an issue that is there, and in a question of its own: it goes far back, and may be refused.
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
from heinzel.modules.suggest._service import is_done, one_line, outcome_of, standing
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
SETTLED = timedelta(days=14)
"""So long after it was closed one is still looked at: it can be opened again, or get its release."""
DAILY = timedelta(days=1)
"""So often the background job looks at a closed one, and a tracker is asked for one of an older hz."""
OVERLAP = timedelta(hours=1)
"""A look begins this long before the one before: the tracker's clock may be behind this one."""
_log = logging.getLogger("heinzel.suggest")


class Kept(BaseModel):
    """One line of the list as it is written down."""

    tracker: str | None = Field(
        default=None,
        description="The connector it was sent to, by its adapter name; none if an older hz sent it, until a tracker "
        "is found that has an issue at its address.",
    )
    not_in: list[str] = Field(
        default_factory=list[str],
        description="The connectors that were asked for one without a `tracker` and had no issue at its address: the "
        "name once for each time, the last one last.",
    )
    project: str = Field(description="The project in the tracker it was sent to.")
    shown: Followed = Field(description="What people see of it.")
    looked_at: AwareDatetime | None = Field(
        default=None, description="The last look that was written down for it; the next one asks what changed since."
    )


class Book(BaseModel):
    """The file: what was sent, oldest first."""

    sent: list[Kept] = Field(default_factory=list[Kept])


class Look(BaseModel):
    """What a look found."""

    seen: list[tuple[Kept, Kept]] = Field(description="Each suggestion as it was written down, and as it is now.")
    problem: str | None = Field(default=None, description="Why some could not be asked about; they stay as they were.")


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

    def follow(self, tracker: str, project: str, issue: Issue, kind: Kind, now: datetime) -> bool:
        """Add the issue just filed; whether it could be written down. The issue is there either way."""
        shown = Followed(key=issue.key, title=issue.title, url=issue.url, kind=kind, sent_at=now, state=issue.state)
        try:
            with self._changed() as book:
                book.sent = [*book.sent, Kept(tracker=tracker, project=project, shown=shown)][-KEPT:]
        except (OSError, HeinzelError):
            log_event(_log, "suggest.follow.failed", level=logging.WARNING, exc_info=True)
            return False
        return True

    def settle(self, looked: Look, tell: Callable[[Followed], bool]) -> list[Followed]:
        """Write a look down and `tell` of each one that was closed since; those that were told.

        One that `tell` could not record stays as it was, with its last look: the next one asks for the same time
        again and tells of it.
        """
        fresh = _by_issue(looked)
        told: list[Followed] = []
        with self._changed() as book:
            for kept in book.sent:
                now = fresh.get(_issue(kept))
                if now is None:
                    continue
                if now.shown.closed_at is not None and kept.shown.closed_at is None:
                    if not tell(now.shown):
                        continue
                    told.append(now.shown)
                kept.shown, kept.looked_at = now.shown, now.looked_at
                kept.tracker, kept.not_in = now.tracker, now.not_in
        return told


def _issue(kept: Kept) -> tuple[str | None, str, str, datetime]:
    """Which line of the list it is: two of an older hz may have the same project and key."""
    return kept.tracker, kept.project, kept.shown.key, kept.shown.sent_at


def _by_issue(looked: Look) -> dict[tuple[str | None, str, str, datetime], Kept]:
    return {_issue(was): now for was, now in looked.seen}


def _next_look(kept: Kept, now: datetime) -> datetime | None:
    """When this one is looked at next; none if never again."""
    closed_at = kept.shown.closed_at
    if now - kept.shown.sent_at >= FOLLOWED or (closed_at is not None and now - closed_at >= SETTLED):
        return None
    always = closed_at is None and not kept.not_in
    return now if always or kept.looked_at is None else kept.looked_at + DAILY


def followed(book: Book, now: datetime) -> list[Kept]:
    """Every suggestion still looked after: the open ones, and the closed ones for a while."""
    return [kept for kept in book.sent if _next_look(kept, now) is not None]


def waiting(book: Book, now: datetime) -> list[Kept]:
    """The suggestions the background job looks at now: every open one, and a closed one once a day for a while."""
    return [kept for kept in book.sent if (due := _next_look(kept, now)) is not None and due <= now]


def opened(book: Book, now: datetime) -> list[Kept]:
    """What is looked at when a person opens the list: all that are followed, one of an older hz only when it is due."""
    due = waiting(book, now)
    return [kept for kept in followed(book, now) if kept.tracker is not None or kept in due]


def _asked_in(tracker: str, kept: Kept) -> bool:
    return kept.tracker == tracker or (kept.tracker is None and kept.not_in.count(tracker) < SETTLED // DAILY)


def _as_asked(tracker: str, kept: Kept) -> Kept:
    """One of an older hz is due at once in a `tracker` that was not the last one asked for it."""
    known = kept.tracker is not None or kept.not_in[-1:] == [tracker]
    return kept if known else kept.model_copy(update={"looked_at": None})


def sent_to(tracker: str, book: Book) -> Book:
    """The part of the list that `tracker` is asked about: never what another one got."""
    return Book(sent=[_as_asked(tracker, kept) for kept in book.sent if _asked_in(tracker, kept)])


def left_behind(tracker: str, book: Book, now: datetime) -> list[Kept]:
    """What would still be looked after if `tracker` had got it."""
    return [kept for kept in followed(book, now) if not _asked_in(tracker, kept)]


def next_look(book: Book, now: datetime) -> datetime | None:
    """When one is looked at next; none if only a new suggestion can change that."""
    return min((due for kept in book.sent if (due := _next_look(kept, now)) is not None), default=None)


def look(tracker: Tracker, name: str, watched: Sequence[Kept], now: datetime) -> Look:
    """These suggestions as the tracker `name` has them now; a question it refuses holds back no other one."""
    seen: list[tuple[Kept, Kept]] = []
    problems: list[tuple[bool, str]] = []
    questions = dict.fromkeys((kept.tracker is None, kept.project) for kept in watched)
    for older, project in questions:
        here = [kept for kept in watched if (kept.tracker is None, kept.project) == (older, project)]
        since = min(now, *(_changed_since(kept) for kept in here)) - OVERLAP
        try:
            issues = tracker.issues_updated(project, Window(since=since, until=now + OVERLAP))
        except HeinzelError as exc:
            problems.append((older, one_line(str(exc))))
            continue
        found = {each.key: each for each in issues}
        seen += [(kept, _now(kept, name, found.get(kept.shown.key), now)) for kept in here]
    # What an older hz sent may never have been in this tracker: no fault of its own, unless it answers nothing at all.
    said = [why for older, why in problems if not older] or [why for _, why in problems if not seen]
    return Look(seen=seen, problem=next(iter(said), None))


def _changed_since(kept: Kept) -> datetime:
    """From when on it is asked about; for one without a tracker the whole time since it was sent."""
    return kept.looked_at if kept.looked_at is not None and kept.tracker is not None else kept.shown.sent_at


def _now(kept: Kept, tracker: str, issue: Issue | None, now: datetime) -> Kept:
    if kept.tracker is None and (issue is None or not issue.url or issue.url != kept.shown.url):
        return kept.model_copy(update={"not_in": [*kept.not_in, tracker], "looked_at": now})
    if issue is None:
        return kept.model_copy(update={"looked_at": now})
    shown = kept.shown.model_copy(
        update={
            "title": issue.title,
            "url": issue.url,
            "state": issue.state,
            "closed_at": issue.closed_at,
            "done": is_done(issue),
            "released_in": issue.released_in,
            "outcome": outcome_of(issue),
        }
    )
    return kept.model_copy(update={"shown": shown, "looked_at": now, "tracker": tracker, "not_in": []})


def listed(book: Book, problem: str | None = None) -> SuggestionList:
    """The list for people as it was last written down, newest first."""
    return SuggestionList(suggestions=[kept.shown for kept in reversed(book.sent)], problem=problem)


def listed_now(book: Book, tracker: str, looked: Look, now: datetime, problem: str | None = None) -> SuggestionList:
    """The list with what a look at `tracker` just found; one it was not asked about, or does not have, says so."""
    fresh = _by_issue(looked)
    kept = Book(sent=[fresh.get(_issue(each), each) for each in book.sent])
    for each in followed(kept, now):
        if each.tracker != tracker:
            why = "older" if each.tracker is None else "moved"
            each.shown = each.shown.model_copy(update={"unfollowed": why})
    return listed(kept, problem)


def closed_key(shown: Followed) -> str:
    """What makes the notice that `shown` was closed the same one; closed again after a reopening it is another."""
    return f"suggest:closed:{shown.key}:{shown.closed_at.isoformat() if shown.closed_at else ''}"


def tell_closed(notifications: Notifications, shown: Followed) -> bool:
    """Tell the person that a suggestion is done, or closed under another word of the tracker's, such as "Not planned".

    Returns:
        Whether that is settled, also when they want no such notices.
    """
    stands = "Done" if shown.done else standing(shown)
    said = [shown.outcome] if shown.outcome else []
    if shown.done and shown.released_in:
        said.append(f"It comes with {one_line(shown.released_in)}.")
    elif not said:
        said.append("Open it to see what was done." if shown.done else "Open it to see why.")
    recorded = notifications.emit_once(
        NoticeKind.PLUGIN,
        f"{stands}: {one_line(shown.title)}",
        " ".join(["You suggested this.", *said]),
        route=ROUTE,
        command=COMMAND,
        key=closed_key(shown),
    )
    return recorded or notifications.switched_off(NoticeKind.PLUGIN)


__all__ = [
    "Book",
    "Kept",
    "Look",
    "Suggestions",
    "closed_key",
    "followed",
    "left_behind",
    "listed",
    "listed_now",
    "look",
    "next_look",
    "opened",
    "sent_to",
    "tell_closed",
    "waiting",
]
