"""The times of a cron line as the times of a job, and what is said when both differ (ADR 0250)."""

from datetime import UTC, datetime, timedelta

import pytest

from heinzel.modules.heinzel import _takeover_times
from heinzel.modules.heinzel._job_models import JobWhen
from heinzel.modules.heinzel._takeover_times import times_of

pytestmark = pytest.mark.unit

NOW = datetime(2026, 11, 4, 12, 3, tzinfo=UTC)
WEEK = ["mon", "tue", "wed", "thu", "fri"]


@pytest.mark.parametrize(
    ("cron", "when"),
    [
        ("0 9 * * *", JobWhen(times=["09:00"])),
        ("30 7 * * 1-5", JobWhen(times=["07:30"], days=WEEK)),
        ("0 9 * * 0-6", JobWhen(times=["09:00"])),
        ("0 9 * * 7", JobWhen(times=["09:00"], days=["sun"])),
        ("0 8,20 * * *", JobWhen(times=["08:00", "20:00"])),
        ("0 * * * *", JobWhen(every_minutes=60)),
        ("*/15 * * * *", JobWhen(every_minutes=15)),
        ("*/30 9-17 * * 1-5", JobWhen(every_minutes=30, first="09:00", last="17:30", days=WEEK)),
        ("17 6,9,14 * * *", JobWhen(times=["06:17", "09:17", "14:17"])),
    ],
)
def test_the_same_times(cron, when):
    times = times_of(cron, None, NOW)
    assert (times.when, times.same, times.why) == (when, True, "")


@pytest.mark.parametrize(
    ("cron", "says"),
    [
        ("0 9 1 * *", "days of the month"),
        ("0 9 * 6 *", "days of the month"),
        ("nonsense", "can't read its times"),
        ("61 9 * * *", "can't read its times"),
        ("0 9 * * * *", "can't read its times"),
        ("1,2,3,50 * * * *", "can't have exactly these times"),
    ],
)
def test_what_no_job_can_have(cron, says):
    times = times_of(cron, None, NOW)
    assert (times.when, times.same) == (None, False)
    assert says in times.why


def test_more_often_than_a_heinzel_runs_becomes_every_five_minutes_and_is_said():
    times = times_of("*/2 * * * *", None, NOW)
    assert (times.when, times.same) == (JobWhen(every_minutes=5), False)
    assert "every 5 minutes at most" in times.why


def test_times_that_differ_are_not_counted_for_four_weeks(monkeypatch):
    asked = []
    next_run = _takeover_times.next_run
    monkeypatch.setattr(_takeover_times, "next_run", lambda cron, at: asked.append(at) or next_run(cron, at))
    assert not times_of("* * * * *", None, NOW).same
    assert len(asked) < 5


def test_times_that_differ_only_later_are_not_the_same():
    assert not _takeover_times._same("0 9 * * *", JobWhen(times=["09:00"], days=WEEK), NOW)
    assert not _takeover_times._same("0 9 * * 1-5", JobWhen(times=["09:00"]), NOW)


def test_one_moment_and_no_times():
    soon = times_of("", NOW + timedelta(days=2), NOW)
    assert soon.same
    assert len(soon.when.but) == 1
    assert times_of("", NOW - timedelta(days=2), NOW).when is None
    assert times_of("", None, NOW).when == JobWhen()
