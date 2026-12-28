"""The calendar reads behind `GET /api/org/meetings`, kept so the menu bar answers at once (stale-while-revalidate).

One answer needs three calendar reads (the agenda, the week, the countdown's events around now) and the speaker of the
Heinzel that keeps the calendar; each read is one network call per selected calendar and account. In series they took
12.5 s on a loaded Mac mini, and the menu bar stayed on Loading. Here they run side by side, over one read of each
calendar that the three share (`_calendar_round`), and their result is kept: a fresh one is served as it is; a stale one
is served at once while one background read replaces it; only a missing one, one older than `STALE_LIMIT` or one for
another calendar selection is read while the caller waits.

Only calendar reads are kept. What the person did to the countdown (muted, extended, ended) lives in its own state
file and is planned again from the kept events on every request, so an act shows on the next answer.
"""

import contextlib
import contextvars
import threading
import time
from collections.abc import Callable, Hashable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass

from heinzel import HeinzelError, asked_afresh
from heinzel.modules.org._agenda import Agenda, CalendarWeek
from heinzel.services.core._attention import CalendarEvents, Speaker

FRESH = 30.0
"""Seconds a read is served without a new one: the menu bar asks about this often."""
STALE_LIMIT = 15 * 60.0
"""Seconds after which a kept read is too old to show even for a moment: the caller waits for a new one."""


@dataclass(frozen=True)
class Reads:
    """What one round of calendar reads found; `events` is None while the countdown is off or its read failed."""

    agenda: Agenda
    week: CalendarWeek | None
    events: CalendarEvents | None
    speaker: Speaker | None


@dataclass(frozen=True)
class Loaders:
    """The reads of one round; the cache runs them side by side."""

    agenda: Callable[[], Agenda]
    week: Callable[[], CalendarWeek | None]
    events: Callable[[], CalendarEvents] | None
    speaker: Callable[[], Speaker | None]


def read_all(loaders: Loaders) -> Reads:
    """Run the reads of one round at the same time: the slowest decides how long it takes, not their sum."""
    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="hz-meetings-read") as pool:
        # Each read runs in a copy of the caller's context, as it would have run in the caller's thread.
        agenda = pool.submit(contextvars.copy_context().run, loaders.agenda)
        week = pool.submit(contextvars.copy_context().run, loaders.week)
        events = None if loaders.events is None else pool.submit(contextvars.copy_context().run, loaders.events)
        speaker = pool.submit(contextvars.copy_context().run, loaders.speaker)
        found: CalendarEvents | None = None
        if events is not None:
            try:
                found = events.result()
            except HeinzelError:
                found = None
        return Reads(agenda=agenda.result(), week=week.result(), events=found, speaker=speaker.result())


@dataclass(frozen=True)
class _Kept:
    key: Hashable
    reads: Reads
    at: float
    wall: float


class MeetingsCache:
    """The last calendar reads of the meetings answer, per process, refreshed in the background when stale."""

    def __init__(self) -> None:
        """Start empty."""
        self.clock: Callable[[], float] = time.monotonic
        """Monotonic seconds; tests replace it."""
        self.wall: Callable[[], float] = time.time
        """Wall-clock seconds, which also pass while the computer sleeps; tests replace it."""
        self._lock = threading.Lock()
        self._kept: _Kept | None = None
        self._refreshing: threading.Thread | None = None
        self._afresh: dict[Hashable, Future[Reads]] = {}

    def reads(self, key: Hashable, loaders: Loaders) -> Reads:
        """The reads for `key`: kept ones at once while young enough, else read now.

        A kept read older than `FRESH` starts one background read that replaces it; the caller still gets the kept one.
        Somebody who asked afresh waits for a new one; many at once share it, so they can't flood a calendar.
        """
        if asked_afresh():
            return self._read_afresh(key, loaders)
        with self._lock:
            kept = self._kept
            if kept is not None and kept.key == key:
                # The monotonic clock stands still in a sleep: whoever comes back must not see yesterday's calendar.
                age = max(self.clock() - kept.at, abs(self.wall() - kept.wall))
                if age < FRESH:
                    return kept.reads
                if age < STALE_LIMIT:
                    self._revalidate(key, loaders)
                    return kept.reads
        return self._read(key, loaders)

    def forget(self) -> None:
        """Drop the kept reads: what they said was just changed from here."""
        with self._lock:
            self._kept = None

    def refreshing(self) -> threading.Thread | None:
        """The background read running now, if any; tests join it."""
        return self._refreshing

    def _read_afresh(self, key: Hashable, loaders: Loaders) -> Reads:
        """One read at a time: whoever comes while it runs takes what it finds, or its failure."""
        with self._lock:
            running = self._afresh.get(key)
            mine = self._afresh[key] = Future() if running is None else running
        if running is not None:
            return running.result()
        try:
            mine.set_result(self._read(key, loaders))
        except Exception as error:  # noqa: BLE001 - raised below, and for everybody who waits
            mine.set_exception(error)
        finally:
            mine.cancel()  # does nothing to a read that ended; a thread that is stopped lets the others go
            with self._lock:
                del self._afresh[key]
        return mine.result()

    def _revalidate(self, key: Hashable, loaders: Loaders) -> None:
        """Start one background read unless one runs already. Called with the lock held."""
        if self._refreshing is not None and self._refreshing.is_alive():
            return
        thread = threading.Thread(
            target=contextvars.copy_context().run,
            args=(self._background, key, loaders),
            name="hz-meetings-refresh",
            daemon=True,
        )
        self._refreshing = thread
        thread.start()

    def _background(self, key: Hashable, loaders: Loaders) -> None:
        # A failed refresh keeps the last answer; the next stale request tries again.
        with contextlib.suppress(Exception):
            self._read(key, loaders)

    def _read(self, key: Hashable, loaders: Loaders) -> Reads:
        started, wall = self.clock(), self.wall()
        reads = read_all(loaders)
        with self._lock:
            # A newer read (started later) that finished first wins; this one is still the caller's answer.
            if self._kept is None or self._kept.key != key or self._kept.at <= started:
                self._kept = _Kept(key=key, reads=reads, at=started, wall=wall)
        return reads
