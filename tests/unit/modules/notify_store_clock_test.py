"""A clock that was wrong for a moment must not silence meeting reminders until the wrong time is reached."""

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from heinzel import Notice, NoticeKind
from heinzel.modules.system.notify._store import Store

pytestmark = pytest.mark.unit

REAL = datetime(2026, 12, 22, 9, 56, tzinfo=UTC)


def _remind(store: Store, now: datetime, name: str) -> int:
    """One reminder at `now` that expires in 4 minutes; how many notices it added."""
    before = len(store.read())
    expires = now + timedelta(minutes=4)

    def add(notices: list[Notice]) -> None:
        notices.append(
            Notice(
                id=name,
                key=name,
                kind=NoticeKind.HEINZEL,
                title=name,
                body="",
                route="/",
                command="hz",
                at=now,
                due=now,
                popup=True,
                expires=expires,
            )
        )

    store.change_once(now, name, add, expires=expires)
    return len(store.read()) - before


def test_a_reminder_seen_with_a_clock_a_day_ahead_does_not_silence_the_real_ones(tmp_path: Path):
    store = Store(tmp_path)
    assert _remind(store, REAL, "before") == 1
    assert _remind(store, REAL + timedelta(days=1), "wrong clock") == 1
    for hours in (2, 5, 24):  # the clock is right again
        assert _remind(store, REAL + timedelta(hours=hours), f"real {hours}") == 1, hours


def test_the_mark_goes_back_to_now_and_is_logged(tmp_path: Path, caplog: pytest.LogCaptureFixture):
    store = Store(tmp_path)
    _remind(store, REAL + timedelta(days=1), "wrong clock")
    with caplog.at_level(logging.WARNING):
        _remind(store, REAL, "right again")
    assert any(r.getMessage() == "notify.store.clock_back" for r in caplog.records)


def test_a_few_minutes_of_difference_between_processes_is_not_a_wrong_clock(tmp_path: Path):
    store = Store(tmp_path)
    _remind(store, REAL + timedelta(minutes=2), "one")
    # A notice that already ran out by the mark is still refused: the mark was not moved back for two minutes.
    assert _remind(store, REAL - timedelta(minutes=3), "late") == 0
