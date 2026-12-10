"""All-day events cover [start date, end date) in your zone: yesterday's never shows under Today."""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from heinzel import Event
from heinzel.modules.org._agenda import CalendarWeek, read_week
from tests.unit.modules.org_agenda_test import FakeBindings, FakeCalendar

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")
TOKYO = ZoneInfo("Asia/Tokyo")
LOS_ANGELES = ZoneInfo("America/Los_Angeles")
# Thu 10 Dec 2026, 07:05 in Berlin.
NOW = datetime(2026, 12, 10, 7, 5, tzinfo=BERLIN)


def all_day(title: str, first: date, days: int = 1, zone: ZoneInfo | type[UTC] = UTC, uid: str = "") -> Event:
    """An all-day entry as a calendar sends it: midnight of its dates in the calendar's zone, the end exclusive."""
    return Event(
        id=f"{title}-{first.isoformat()}",
        title=title,
        start=datetime.combine(first, time(), tzinfo=zone),
        end=datetime.combine(first + timedelta(days=days), time(), tzinfo=zone),
        all_day=True,
        ical_uid=uid or None,
    )


def today(week: CalendarWeek, now: datetime = NOW) -> list[str]:
    """What the Today list shows: events overlapping today's local midnights, as every surface compares them."""
    since = datetime.combine(now.date(), time(), tzinfo=now.tzinfo)
    until = datetime.combine(now.date() + timedelta(days=1), time(), tzinfo=now.tzinfo)
    return sorted(e.title for e in week.events if e.start < until and e.end > since)


def days_of(event: Event) -> tuple[date, date]:
    return event.start.date(), event.end.date()


WEDNESDAY, THURSDAY = date(2026, 12, 9), date(2026, 12, 10)


def test_a_single_day_all_day_event_from_yesterday_is_not_today():
    week = read_week(FakeCalendar(all_day("Office", WEDNESDAY)), FakeBindings(), NOW, 0)
    assert today(week) == []
    assert [days_of(e) for e in week.events] == [(WEDNESDAY, THURSDAY)]
    assert week.events[0].start.tzinfo is NOW.tzinfo


def test_a_multi_day_all_day_event_covers_every_day_up_to_its_exclusive_end():
    sprint = all_day("Sprint", date(2026, 12, 7), days=5)  # Mon 7 to Fri 11 Dec, ends Sat 12 Dec 00:00
    week = read_week(FakeCalendar(sprint), FakeBindings(), NOW, 0)
    assert today(week) == ["Sprint"]
    assert today(week, datetime(2026, 12, 11, 23, 59, tzinfo=BERLIN)) == ["Sprint"]
    assert today(week, datetime(2026, 12, 12, 0, 1, tzinfo=BERLIN)) == []


def test_a_recurring_daily_all_day_event_shows_once_today():
    occurrences = [
        all_day(title, day, uid=f"{title}-series")
        for title in ("Home", "Office")
        for day in (date(2026, 12, 8), WEDNESDAY, THURSDAY)
    ]
    week = read_week(FakeCalendar(*occurrences), FakeBindings(), NOW, 0)
    assert today(week) == ["Home", "Office"]
    assert len(week.events) == len(occurrences)


@pytest.mark.parametrize("calendar_zone", [UTC, TOKYO, LOS_ANGELES, BERLIN], ids=["utc", "east", "west", "own"])
@pytest.mark.parametrize("user_zone", [BERLIN, TOKYO, LOS_ANGELES], ids=["berlin", "tokyo", "los-angeles"])
def test_a_calendar_east_or_west_of_you_keeps_the_events_own_dates(calendar_zone, user_zone):
    now = datetime.combine(THURSDAY, time(7, 5), tzinfo=user_zone)
    events = [all_day("Yesterday", WEDNESDAY, zone=calendar_zone), all_day("Today", THURSDAY, zone=calendar_zone)]
    week = read_week(FakeCalendar(*events), FakeBindings(), now, 0)
    assert today(week, now) == ["Today"]
    assert sorted(days_of(e) for e in week.events) == [(WEDNESDAY, THURSDAY), (THURSDAY, date(2026, 12, 11))]


def test_an_all_day_event_that_ends_exactly_today_is_not_today_but_one_that_starts_today_is():
    ended = all_day("Ended", date(2026, 12, 8), days=2, zone=BERLIN)  # Tue and Wed, ends Thu 00:00
    starts = all_day("Starts", THURSDAY, zone=BERLIN)
    week = read_week(FakeCalendar(ended, starts), FakeBindings(), NOW, 0)
    assert today(week) == ["Starts"]


def test_a_local_midnight_sent_as_a_utc_instant_keeps_its_local_date():
    # Wed 9 Dec in Berlin, sent as 8 Dec 23:00Z to 9 Dec 23:00Z.
    sent = Event(
        id="home",
        title="Home",
        start=datetime(2026, 12, 8, 23, tzinfo=UTC),
        end=datetime(2026, 12, 9, 23, tzinfo=UTC),
        all_day=True,
    )
    week = read_week(FakeCalendar(sent), FakeBindings(), NOW, 0)
    assert [days_of(e) for e in week.events] == [(WEDNESDAY, THURSDAY)]
    assert today(week) == []


def test_week_boundaries_follow_the_all_day_dates_not_their_instants():
    # Sun 6 Dec in UTC ends Mon 7 Dec 01:00 in Berlin: it belongs to last week, not this one.
    sunday = all_day("Sunday", date(2026, 12, 6))
    sunday_next = all_day("Next Sunday", date(2026, 12, 13), zone=TOKYO)
    week = read_week(FakeCalendar(sunday, sunday_next), FakeBindings(), NOW, 0)
    assert [e.title for e in week.events] == ["Next Sunday"]
    assert days_of(week.events[0]) == (date(2026, 12, 13), date(2026, 12, 14))


def test_timed_events_are_left_as_they_are():
    meeting = Event(
        id="m", title="Standup", start=datetime(2026, 12, 10, 9, tzinfo=UTC), end=datetime(2026, 12, 10, 10, tzinfo=UTC)
    )
    week = read_week(FakeCalendar(meeting), FakeBindings(), NOW, 0)
    assert week.events[0].start == meeting.start
    assert week.events[0].start.tzinfo is UTC
