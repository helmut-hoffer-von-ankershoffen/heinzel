"""A 00:00 to 00:00 entry is all-day in its own zone, wherever it is read (Event's own validator)."""

from datetime import UTC, date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from heinzel.services.core._attention import coming, running
from heinzel.services.core._meeting_events import is_meeting
from heinzel.spec._calendar import Event, own_dates

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")
WINTER = timezone(timedelta(hours=1))  # how a Berlin calendar stamps a December time
SUMMER = timezone(timedelta(hours=2))


def entry(start: datetime, end: datetime, *, zone: str | None = None, title: str = "Entry") -> Event:
    return Event(id=title, title=title, start=start, end=end, timezone=zone)


def test_a_berlin_day_off_is_all_day_on_its_date_and_never_a_meeting() -> None:
    off = entry(datetime(2026, 12, 9, tzinfo=WINTER), datetime(2026, 12, 10, tzinfo=WINTER), zone="Europe/Berlin")
    assert off.all_day
    assert (off.start.date(), off.end.date()) == (date(2026, 12, 9), date(2026, 12, 10))
    assert not is_meeting(off)
    assert running([off], datetime(2026, 12, 9, 8, 56, tzinfo=BERLIN)) is None


def test_a_two_day_entry_covers_both_dates() -> None:
    away = entry(datetime(2026, 12, 9, tzinfo=BERLIN), datetime(2026, 12, 11, tzinfo=BERLIN))
    assert away.all_day
    assert own_dates(away.start, away.end) == (date(2026, 12, 9), date(2026, 12, 11))


@pytest.mark.parametrize(
    ("start", "end", "zone"),
    [
        (datetime(2026, 3, 29, tzinfo=BERLIN), datetime(2026, 3, 30, tzinfo=BERLIN), None),
        (datetime(2026, 3, 29, tzinfo=WINTER), datetime(2026, 3, 30, tzinfo=SUMMER), None),
        (datetime(2026, 3, 29, tzinfo=WINTER), datetime(2026, 3, 30, tzinfo=SUMMER), "Europe/Berlin"),
        (datetime(2026, 10, 25, tzinfo=SUMMER), datetime(2026, 10, 26, tzinfo=WINTER), None),
    ],
    ids=["zone-23h", "offsets-23h", "named-23h", "offsets-25h"],
)
def test_a_daylight_saving_day_is_still_one_whole_day(start: datetime, end: datetime, zone: str | None) -> None:
    day = entry(start, end, zone=zone)
    assert day.all_day
    assert day.start.date() == start.date()
    assert day.end.date() == end.date()


def test_a_new_york_day_off_seen_from_berlin_is_all_day_on_its_new_york_date() -> None:
    # 00:00 to 00:00 in New York, stamped by a Berlin calendar as 06:00 to 06:00.
    off = entry(
        datetime(2026, 12, 9, 6, tzinfo=WINTER),
        datetime(2026, 12, 10, 6, tzinfo=WINTER),
        zone="America/New_York",
        title="Colleague - Time Off",
    )
    assert off.all_day
    assert (off.start.date(), off.end.date()) == (date(2026, 12, 9), date(2026, 12, 10))
    assert off.start.hour == 0, "listed under its date, never as 06:00 hours"
    assert not is_meeting(off)
    now = datetime(2026, 12, 9, 8, 56, tzinfo=BERLIN)
    assert running([off], now) is None
    assert coming([off], now) is None


def test_a_shift_from_nine_to_nine_is_neither_all_day_nor_a_meeting() -> None:
    shift = entry(
        datetime(2026, 12, 9, 9, tzinfo=BERLIN), datetime(2026, 12, 10, 9, tzinfo=BERLIN), zone="Europe/Berlin"
    )
    assert not shift.all_day, "midnight in UTC+9 is not its own zone"
    assert not is_meeting(shift), "a block of a day or more"


def test_without_a_zone_the_stamp_decides_which_is_the_owners_for_his_calendar() -> None:
    mine = entry(datetime(2026, 12, 9, tzinfo=WINTER), datetime(2026, 12, 10, tzinfo=WINTER))
    assert mine.timezone is None
    assert mine.all_day
    elsewhere = entry(datetime(2026, 12, 9, 6, tzinfo=WINTER), datetime(2026, 12, 10, 6, tzinfo=WINTER))
    assert not elsewhere.all_day, "06:00 to 06:00 in its stamp, with no zone to say otherwise"


def test_a_twenty_three_hour_block_is_not_all_day() -> None:
    block = entry(datetime(2026, 12, 9, tzinfo=BERLIN), datetime(2026, 12, 9, 23, tzinfo=BERLIN))
    assert not block.all_day
    assert is_meeting(block), "shorter than a day: an ordinary entry"


def test_a_normal_meeting_is_untouched() -> None:
    meeting = entry(
        datetime(2026, 12, 9, 9, tzinfo=BERLIN), datetime(2026, 12, 9, 10, tzinfo=BERLIN), zone="Europe/Berlin"
    )
    assert not meeting.all_day
    assert meeting.start == datetime(2026, 12, 9, 9, tzinfo=BERLIN)
    assert is_meeting(meeting)


def test_an_unknown_zone_counts_as_none() -> None:
    assert (
        entry(datetime(2026, 12, 9, 9, tzinfo=UTC), datetime(2026, 12, 9, 10, tzinfo=UTC), zone="Mars/Olympus").timezone
        is None
    )
