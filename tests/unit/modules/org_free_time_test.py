"""When a person is free: from every calendar they show, in their hours, with the way to a place (ADR 0248)."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from heinzel import Event, HeinzelError
from heinzel.modules.org._free_time import FreeAsk, free_stretches, read_free
from heinzel.modules.org._models import OrgSettings
from tests.unit.modules.org_calendar_selection_test import Bindings, TwoCalendars, choice  # noqa: F401 - the fixture

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")
MONDAY = date(2027, 1, 4)
NOW = datetime(2027, 1, 2, 12, tzinfo=BERLIN)


def at(day: date, clock: str) -> datetime:
    hour, minute = map(int, clock.split(":"))
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=BERLIN)


def entry(day: date, start: str, end: str, **more: object) -> Event:
    return Event(id=f"{day}-{start}", title="Something", start=at(day, start), end=at(day, end), **more)


def ask(**more: object) -> FreeAsk:
    return FreeAsk.model_validate({"minutes": 60, "since": MONDAY, "until": MONDAY, **more})


def stretches(events: list[Event], now: datetime = NOW, travel: int = 30, **more: object) -> list[tuple[str, str]]:
    found = free_stretches(events, ask(**more), now, (9, 18), travel)
    return [(f"{start:%a %H:%M}", f"{end:%H:%M}") for start, end in found]


def test_a_day_is_what_is_left_of_the_working_hours():
    busy = [entry(MONDAY, "10:00", "11:00"), entry(MONDAY, "10:30", "12:00"), entry(MONDAY, "15:00", "15:30")]
    assert stretches(busy) == [("Mon 09:00", "10:00"), ("Mon 12:00", "15:00"), ("Mon 15:30", "18:00")]
    assert stretches(busy, minutes=150) == [("Mon 12:00", "15:00"), ("Mon 15:30", "18:00")]


def test_the_way_to_a_place_is_not_free_and_a_call_has_none():
    away = entry(MONDAY, "12:00", "13:00", location="Practice, Birch Street 4")
    call = entry(MONDAY, "16:00", "16:30", location="https://meet.example.com/abc", conference_url="https://m.example")
    assert stretches([away, call]) == [("Mon 09:00", "11:30"), ("Mon 13:30", "16:00"), ("Mon 16:30", "18:00")]
    assert stretches([call], away=True) == [("Mon 09:00", "15:30"), ("Mon 17:00", "18:00")]


@pytest.mark.parametrize(
    "more",
    [
        {"free": True},
        {"response": "declined"},
        {"status": "cancelled"},
        {"kind": "working_location"},
        {"kind": "birthday"},
    ],
)
def test_what_takes_no_time_blocks_none(more):
    assert stretches([entry(MONDAY, "09:00", "18:00", **more)]) == [("Mon 09:00", "18:00")]


def test_a_whole_day_away_is_a_whole_day_and_a_pending_invitation_counts():
    tuesday = MONDAY + timedelta(days=1)
    off = Event(id="off", title="Holiday", start=at(MONDAY, "00:00"), end=at(tuesday, "00:00"), all_day=True)
    pending = entry(tuesday, "09:00", "17:30", response="pending")
    assert stretches([off, pending], until=tuesday) == []


def test_a_whole_day_is_a_day_of_the_person_whatever_zone_its_dates_came_in():
    """A calendar gives a day without times as midnights of UTC, which in New York begin on the evening before."""
    here, day = ZoneInfo("America/New_York"), timedelta(days=1)
    midnight = datetime(2027, 1, 5, tzinfo=UTC)
    off = Event(id="off", title="Holiday", start=midnight, end=midnight + day, all_day=True)
    found = stretches([off], NOW.astimezone(here), until=MONDAY + day, between="18:00-22:00")
    assert found == [("Mon 18:00", "22:00")]


def test_the_past_and_the_weekend_are_not_offered_and_a_time_starts_on_a_quarter():
    now = at(MONDAY, "14:07")
    assert stretches([], now) == [("Mon 14:15", "18:00")]
    friday, saturday = date(2027, 1, 8), date(2027, 1, 9)
    assert stretches([], since=friday, until=saturday) == [("Fri 09:00", "18:00")]
    assert stretches([], since=friday, until=saturday, weekends=True)[-1] == ("Sat 09:00", "18:00")
    assert stretches([], since=saturday, until=saturday) == [("Sat 09:00", "18:00")]  # they named that day


def test_hours_the_person_named_replace_their_working_hours():
    assert stretches([], between="18:00-21:30") == [("Mon 18:00", "21:30")]
    with pytest.raises(ValueError, match="between"):
        ask(between="21:00-18:00")


def test_the_day_summer_time_begins_is_an_hour_shorter():
    sunday = date(2027, 3, 28)
    found = free_stretches(
        [], ask(since=sunday, until=sunday, weekends=True, between="01:00-04:00", minutes=120), NOW, (9, 18), 0
    )
    assert [(start.isoformat(), end.isoformat()) for start, end in found] == [
        ("2027-03-28T01:00:00+01:00", "2027-03-28T04:00:00+02:00")
    ]
    assert (
        free_stretches(
            [], ask(since=sunday, until=sunday, weekends=True, between="01:00-04:00", minutes=150), NOW, (9, 18), 0
        )
        == []
    )


def test_an_entry_of_another_zone_blocks_the_same_moment():
    tokyo = Event(
        id="t",
        title="Call",
        start=datetime(2027, 1, 4, 18, tzinfo=ZoneInfo("Asia/Tokyo")),
        end=datetime(2027, 1, 4, 19, tzinfo=ZoneInfo("Asia/Tokyo")),
    )
    assert stretches([tokyo]) == [("Mon 09:00", "10:00"), ("Mon 11:00", "18:00")]


class Week(TwoCalendars):
    """Two calendars with one entry each on Monday."""

    def events_for(self, calendar: str, window: object) -> list[Event]:
        if calendar == "second" and self.broken:
            msg = "Google is away"
            raise HeinzelError(msg)
        clock = ("09:00", "12:00") if calendar == "default" else ("13:00", "18:00")
        return [entry(MONDAY, *clock)]

    broken = False


def test_it_reads_every_calendar_the_person_shows(choice):  # noqa: F811
    said = read_free(Week(), Bindings(), OrgSettings(timezone="Europe/Berlin"), choice, ask(), NOW)
    assert [f"{each.start:%H:%M}-{each.end:%H:%M}" for each in said.times] == ["12:00-13:00"]
    assert said.sure
    assert len(said.calendars) == 2
    assert said.problem is None


def test_a_calendar_that_could_not_be_read_makes_no_time_free(choice):  # noqa: F811
    week = Week()
    week.broken = True
    said = read_free(week, Bindings(), OrgSettings(timezone="Europe/Berlin"), choice, ask(), NOW)
    assert not said.sure
    assert said.times == []
    assert "Google is away" in (said.problem or "")
    assert [f"{each.start:%H:%M}" for each in said.unless_there] == ["12:00"]


def test_no_time_is_said_as_such_with_what_was_looked_at(choice):  # noqa: F811
    said = read_free(Week(), Bindings(), OrgSettings(timezone="Europe/Berlin"), choice, ask(minutes=240), NOW)
    assert said.times == []
    assert said.sure
    assert "No 240 minutes" in said.says
    assert said.travel_minutes == 30


def test_more_than_two_months_are_refused():
    with pytest.raises(ValueError, match="62 days"):
        ask(until=MONDAY + timedelta(days=80))
