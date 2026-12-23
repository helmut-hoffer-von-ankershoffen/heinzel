"""A time a clock wrote that was ahead counts as never, whatever remembered it."""

from datetime import UTC, datetime, timedelta

import pytest

from heinzel.heads._desktop_ahead import LATER, AppAhead, _Result
from heinzel.services.core._desktop_update_failure import (
    desktop_update_failed,
    desktop_update_failure,
    desktop_update_started,
)
from heinzel.services.core._remembered import SLIP, remembered

pytestmark = pytest.mark.unit
NOW = datetime(2026, 12, 22, 17, tzinfo=UTC)
HOUR = timedelta(hours=1)


@pytest.mark.parametrize(
    ("at", "longest", "kept"),
    [
        (NOW - 400 * 24 * HOUR, timedelta(), True),
        (NOW, timedelta(), True),
        (NOW + SLIP, timedelta(), True),
        (NOW + SLIP + timedelta(seconds=1), timedelta(), False),
        (NOW + 6 * HOUR, 6 * HOUR, True),
        (NOW + 7 * HOUR, 6 * HOUR, False),
    ],
)
def test_a_time_further_ahead_than_it_can_be_is_never(at, longest, kept):
    assert remembered(at, NOW, longest) == (at if kept else None)
    seconds = remembered(at.timestamp(), NOW.timestamp(), longest)
    assert seconds == (at.timestamp() if kept else None)
    assert remembered(None, NOW) is None


def test_the_mac_apps_daily_try_does_not_wait_for_a_wrong_clock(tmp_path):
    ahead = (NOW + 400 * 24 * HOUR).timestamp()
    for _ in range(3):
        assert desktop_update_started(tmp_path, "9.9.9", ahead)
    desktop_update_failed(tmp_path, "9.9.9", "The app stayed open.", ahead, touched=True)
    failure = desktop_update_failure(tmp_path, "9.9.9")
    assert failure.holds(ahead + 1)
    assert not failure.holds(NOW.timestamp())


def test_the_apps_download_ahead_does_not_wait_for_a_wrong_clock(monkeypatch):
    monkeypatch.setattr("heinzel.heads._desktop_ahead._desktop_kept.ready", lambda *_args: False)
    ahead = AppAhead()
    ahead._result = _Result("9.9.9", "GitHub did not answer.", NOW + LATER)
    assert ahead.waits("9.9.9", NOW)
    ahead._result = _Result("9.9.9", "GitHub did not answer.", NOW + 400 * 24 * HOUR)
    assert not ahead.waits("9.9.9", NOW)
    assert ahead.holds("9.9.9", "native", NOW) == ("GitHub did not answer.", None)
    other = AppAhead()
    other._asked = NOW + 400 * 24 * HOUR
    assert other.holds("9.9.9", "native", NOW) is not None  # it starts its ten minutes now
    assert other.holds("9.9.9", "native", NOW + timedelta(minutes=11)) is None
