"""The calendar reads of `GET /api/org/meetings` are kept and refreshed in the background (stale-while-revalidate)."""

import threading
from datetime import UTC, datetime

import pytest

from heinzel import HeinzelError
from heinzel.modules.org._agenda import Agenda
from heinzel.modules.org._meetings_cache import FRESH, STALE_LIMIT, Loaders, MeetingsCache, read_all
from heinzel.services.core._attention import CalendarEvents
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.at = 1000.0

    def __call__(self) -> float:
        return self.at


def cached(clock: Clock) -> MeetingsCache:
    cache = MeetingsCache()
    cache.clock = clock
    return cache


def loaders(label: str, gate: threading.Event | None = None, calls: list[str] | None = None) -> Loaders:
    def agenda() -> Agenda:
        if calls is not None:
            calls.append(label)
        if gate is not None:
            assert gate.wait(scaled(5))
        return Agenda(now=NOW, calendar=label)

    return Loaders(agenda=agenda, week=lambda: None, events=None, speaker=lambda: None)


def test_the_reads_of_one_round_run_at_the_same_time() -> None:
    together = threading.Barrier(4, timeout=scaled(5))  # breaks, and the round fails, unless all four wait at once

    def meet[T](value: T) -> T:
        together.wait()
        return value

    reads = read_all(
        Loaders(
            agenda=lambda: meet(Agenda(now=NOW)),
            week=lambda: meet(None),
            events=lambda: meet(CalendarEvents(provider="diary")),
            speaker=lambda: meet(None),
        )
    )
    assert reads.events == CalendarEvents(provider="diary")


def test_a_failed_countdown_read_leaves_no_events_and_the_rest_stands() -> None:
    def broken() -> CalendarEvents:
        msg = "calendar refused"
        raise HeinzelError(msg)

    reads = read_all(Loaders(agenda=lambda: Agenda(now=NOW), week=lambda: None, events=broken, speaker=lambda: None))
    assert reads.events is None
    assert reads.agenda.now == NOW


def test_a_fresh_read_is_served_without_reading_again() -> None:
    clock, calls = Clock(), []
    cache = cached(clock)
    assert cache.reads("k", loaders("first", calls=calls)).agenda.calendar == "first"
    clock.at += FRESH - 1
    assert cache.reads("k", loaders("second", calls=calls)).agenda.calendar == "first"
    assert calls == ["first"]
    assert cache.refreshing() is None


def test_a_stale_read_is_served_at_once_while_one_background_read_replaces_it() -> None:
    clock, calls, gate = Clock(), [], threading.Event()
    cache = cached(clock)
    cache.reads("k", loaders("first"))
    clock.at += FRESH + 1

    # The new read blocks until the gate opens: the answers before that can only come from what was kept.
    assert cache.reads("k", loaders("second", gate, calls)).agenda.calendar == "first"
    assert cache.reads("k", loaders("third", gate, calls)).agenda.calendar == "first"
    gate.set()
    refresh = cache.refreshing()
    assert refresh is not None
    refresh.join(scaled(5))

    assert calls == ["second"]  # one background read, however many asked meanwhile
    assert cache.reads("k", loaders("fourth", calls=calls)).agenda.calendar == "second"
    assert calls == ["second"]


def test_a_failed_background_read_keeps_the_last_answer() -> None:
    clock = Clock()
    cache = cached(clock)
    cache.reads("k", loaders("first"))
    clock.at += FRESH + 1

    def broken() -> Agenda:
        msg = "network down"
        raise RuntimeError(msg)

    assert (
        cache.reads("k", Loaders(agenda=broken, week=lambda: None, events=None, speaker=lambda: None)).agenda.calendar
        == "first"
    )
    refresh = cache.refreshing()
    assert refresh is not None
    refresh.join(scaled(5))
    assert cache.reads("k", loaders("second")).agenda.calendar == "first"


@pytest.mark.parametrize(("later", "key"), [(STALE_LIMIT + 1, "k"), (0, "other selection")])
def test_a_too_old_read_or_another_selection_is_read_while_the_caller_waits(later: float, key: str) -> None:
    clock, calls = Clock(), []
    cache = cached(clock)
    cache.reads("k", loaders("first", calls=calls))
    clock.at += later
    assert cache.reads(key, loaders("second", calls=calls)).agenda.calendar == "second"
    assert calls == ["first", "second"]
    assert cache.refreshing() is None


def test_after_a_sleep_the_calendar_from_before_it_is_not_served() -> None:
    clock, wall = Clock(), Clock()
    cache = cached(clock)
    cache.wall = wall
    assert cache.reads("k", loaders("evening")).agenda.calendar == "evening"
    clock.at += 5
    wall.at += 9 * 3600.0  # the monotonic clock stands still while the computer sleeps
    assert cache.reads("k", loaders("morning")).agenda.calendar == "morning"
