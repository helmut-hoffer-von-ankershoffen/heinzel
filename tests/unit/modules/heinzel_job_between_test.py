"""A job that comes every so many minutes between two times of the day (ADR 0194)."""

import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from heinzel.modules.heinzel._job_journal import digest_of
from heinzel.modules.heinzel._job_models import JobWhen
from heinzel.modules.heinzel._job_times import (
    by_day,
    changed,
    clock_times,
    crons,
    next_time,
    over_at,
    runs_a_week,
    times_between,
    when_in_words,
)

pytestmark = pytest.mark.unit

HOURLY = JobWhen(every_minutes=60)
TO_TEN = JobWhen(every_minutes=60, first="08:00", last="22:00")
BERLIN = ZoneInfo("Europe/Berlin")


@pytest.fixture(autouse=True)
def berlin(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize(
    ("when", "table", "words"),
    [
        (TO_TEN, {"08:00": "0 8,9,10,11,12,13,14,15,16,17,18,19,20,21,22 * * *"}, "every hour from 08:00 to 22:00"),
        (
            JobWhen(every_minutes=120, first="08:00", last="22:00", days=["mon", "fri"]),
            {"08:00": "0 8,10,12,14,16,18,20,22 * * MON,FRI"},
            "Mon, Fri, every 2 hours from 08:00 to 22:00",
        ),
        (
            JobWhen(every_minutes=15, first="09:00", last="10:30"),
            {"09:00": "0,15,30,45 9 * * *", "10:00": "0,15,30 10 * * *"},
            "every 15 minutes from 09:00 to 10:30",
        ),
        (
            JobWhen(every_minutes=45, first="09:00", last="11:20"),
            {"09:00": "0,45 9 * * *", "10:30": "30 10 * * *", "11:15": "15 11 * * *"},
            "every 45 minutes from 09:00 to 11:20",
        ),
        (
            JobWhen(every_minutes=120, first="22:00", last="06:00"),
            {"22:00": "0 0,2,4,6,22 * * *"},
            "every 2 hours from 22:00 to 06:00",
        ),
    ],
)
def test_the_service_gets_as_few_times_as_say_it(when, table, words):
    assert crons(when) == table
    assert when_in_words(when) == words


def test_both_times_of_the_day_count_and_the_night_is_left_out():
    evening = datetime(2026, 12, 25, 21, 30, tzinfo=BERLIN)
    assert next_time(TO_TEN, evening) == datetime(2026, 12, 25, 22, tzinfo=BERLIN)
    assert next_time(TO_TEN, evening.replace(hour=22, minute=0)) == datetime(2026, 12, 26, 8, tzinfo=BERLIN)
    assert len(times_between(TO_TEN, evening, datetime(2026, 12, 27, tzinfo=BERLIN))) == 1 + 15
    assert over_at(TO_TEN, evening.replace(hour=22)) == datetime(2026, 12, 26, 8, tzinfo=BERLIN)
    assert (runs_a_week(TO_TEN), runs_a_week(HOURLY), runs_a_week(JobWhen(times=["07:00"], days=["mon"]))) == (
        105,
        168,
        1,
    )


@pytest.mark.parametrize(
    "wrong",
    [
        {"every_minutes": 60, "first": "08:00"},
        {"every_minutes": 60, "last": "08:00"},
        {"first": "08:00", "last": "22:00"},
        {"times": ["08:00"], "first": "08:00", "last": "22:00"},
        {"every_minutes": 60, "first": "08:00", "last": "08:00"},
        {"every_minutes": 7, "first": "08:00", "last": "22:00"},
        {"every_minutes": 60, "times": ["09:00"], "first": "08:00", "last": "22:00"},
    ],
)
def test_two_times_of_the_day_go_with_an_interval_only(wrong):
    with pytest.raises(ValidationError):
        JobWhen.model_validate(wrong)


def test_every_interval_between_two_times_leaves_five_minutes_and_needs_few_jobs():
    for every in range(5, 1441, 5):
        when = JobWhen(every_minutes=every, first="08:02", last="08:01")  # nearly the whole day
        minutes = sorted(int(time[:2]) * 60 + int(time[3:]) for time in clock_times(when))
        apart = [after - one for one, after in zip(minutes, [*minutes[1:], minutes[0] + 1440], strict=True)]
        assert min(apart) >= 5
        assert len(crons(when)) <= 24


@pytest.mark.parametrize(
    ("before", "said", "now"),
    [
        (HOURLY, {"every_minutes": 120}, JobWhen(every_minutes=120)),
        (HOURLY, {"from": "08:00", "to": "22:00"}, TO_TEN),
        (TO_TEN, {"every_minutes": 120}, JobWhen(every_minutes=120, first="08:00", last="22:00")),
        (TO_TEN, {"to": "20:00"}, JobWhen(every_minutes=60, first="08:00", last="20:00")),
        (TO_TEN, {"from": "00:00", "to": "00:00"}, HOURLY),
        (TO_TEN, {"days": ["mon"]}, JobWhen(every_minutes=60, first="08:00", last="22:00", days=["mon"])),
        (TO_TEN, {"at": ["07:00"]}, JobWhen(times=["07:00"])),
        (JobWhen(times=["07:00"]), {"days": ["mon"]}, JobWhen(times=["07:00"], days=["mon"])),
        (JobWhen(times=["07:00"], days=["mon"]), {"at": ["06:30"]}, JobWhen(times=["06:30"], days=["mon"])),
        (JobWhen(times=["07:00"], days=["mon"]), {"days": []}, JobWhen(times=["07:00"])),
        (JobWhen(times=["07:00"], days=["mon"]), {"at": ["06:30"], "days": []}, JobWhen(times=["06:30"])),
        (JobWhen(times=["07:00"], days=["mon"]), {"every_minutes": 60}, HOURLY),
        (
            JobWhen(times=["08:00", "09:00", "10:00"], days=["mon"]),
            {"every_minutes": 120},
            JobWhen(every_minutes=120, first="08:00", last="10:00", days=["mon"]),
        ),
    ],
)
def test_a_change_names_only_what_is_different(before, said, now):
    assert changed(before, said) == now


def test_day_and_night_and_only_by_day_are_the_two_choices():
    assert by_day(HOURLY) == TO_TEN
    assert by_day(TO_TEN) == HOURLY
    assert [by_day(when) for when in (JobWhen(times=["07:00"]), JobWhen(every_minutes=1440), JobWhen())] == [None] * 3


def test_a_job_written_before_there_were_two_times_reads_the_same():
    old = {"times": [], "days": [], "every_minutes": 60}
    assert JobWhen.model_validate(old) == HOURLY
    assert digest_of(old) == digest_of(HOURLY)  # and is stored as it always was, for an hz that knows only this
    assert digest_of(old) != digest_of(TO_TEN)


def test_what_comes_after_midnight_belongs_to_the_evening_before():
    """“Fridays from 22 to 2” ends on Saturday; every day it is one table, as before."""
    when = JobWhen(every_minutes=60, first="22:00", last="02:00", days=["fri", "sun"])
    assert crons(when) == {"22:00": "0 22,23 * * FRI,SUN", "00:00": "0 0,1,2 * * MON,SAT"}
    assert runs_a_week(when) == 10
    monday = datetime(2027, 1, 4, 12, tzinfo=BERLIN)
    slots = [slot.astimezone(BERLIN) for slot in times_between(when, monday, monday.replace(day=11))]
    assert [f"{slot:%a %H}" for slot in slots] == [
        *("Fri 22", "Fri 23", "Sat 00", "Sat 01", "Sat 02"),
        *("Sun 22", "Sun 23", "Mon 00", "Mon 01", "Mon 02"),
    ]
    assert crons(when.model_copy(update={"days": []})) == {"22:00": "0 0,1,2,22,23 * * *"}
