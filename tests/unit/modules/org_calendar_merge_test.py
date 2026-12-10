"""Each entry once across calendars: every surface reads through one merge point (`_calendar_merge`)."""

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from heinzel import CalendarSource, Event, FreeBusy, Window
from heinzel.kernel import Requirement
from heinzel.modules.org._agenda import CalendarSelection, read_agenda, read_selected, read_week
from heinzel.modules.org._calendar_merge import copy_key, merge_copies

pytestmark = pytest.mark.unit

FIXTURE = Path(__file__).parents[2] / "fixtures" / "calendar" / "copies-across-calendars.json"
DATA = json.loads(FIXTURE.read_text())
ZONE = ZoneInfo(DATA["timezone"])
NOW = datetime.fromisoformat(DATA["now"]).astimezone(ZONE)


class ThreeCalendars:
    """The fixture's calendars as a connector reads them, one `events_for` per calendar."""

    def __init__(self, data: dict[str, Any] = DATA) -> None:
        self.sources = [CalendarSource.model_validate(source) for source in data["calendars"]]
        self.by_id = {key: [Event.model_validate(e) for e in found] for key, found in data["events"].items()}

    def events(self, window: Window) -> list[Event]:
        return self.by_id[self.sources[0].id]

    def free_busy(self, people: str, window: Window) -> list[FreeBusy]:
        return []

    def calendars(self) -> list[CalendarSource]:
        return self.sources

    def events_for(self, calendar: str, window: Window) -> list[Event]:
        return self.by_id[calendar]


class Bindings:
    def serves(self, requirement: Requirement) -> tuple[str | None, str | None]:
        return "google", None

    def bound(self, capability: str) -> str | None:
        return "google"

    def command(self, capability: str) -> str:
        return "hz system config set capabilities.calendar google"

    def fix(self, capability: str) -> str:
        return self.command(capability)


def test_the_week_shows_each_entry_once_with_the_copy_from_the_own_calendar() -> None:
    week = read_week(ThreeCalendars(), Bindings(), NOW, 0)
    shown = [{"id": e.id, "calendar_id": e.calendar_id, "kind": e.kind} for e in week.events]
    assert shown == DATA["expected"]


def test_the_kept_copy_takes_what_it_lacks_from_the_others() -> None:
    week = read_week(ThreeCalendars(), Bindings(), NOW, 0)
    planning = next(e for e in week.events if e.id == "planning")
    assert planning.response == "accepted"  # the own copy wins
    assert planning.conference_url == "https://meet.example.com/abc-defg-hij"  # the team copy fills the rest
    assert planning.location == "Room Example"


def test_a_recurring_occurrence_from_two_calendars_is_one_and_other_days_stay() -> None:
    week = read_week(ThreeCalendars(), Bindings(), NOW, 0)
    daily = [e for e in week.events if e.title == "Daily sync"]
    assert [e.start.date().isoformat() for e in daily] == ["2026-12-09", "2026-12-10"]


def test_two_entries_that_only_share_a_title_and_a_time_stay_two() -> None:
    week = read_week(ThreeCalendars(), Bindings(), NOW, 0)
    assert sorted(e.id for e in week.events if e.title == "Focus block") == ["focus-own", "focus-team"]


def test_both_working_location_segments_are_the_users_and_a_colleagues_is_left_out() -> None:
    week = read_week(ThreeCalendars(), Bindings(), NOW, 0)
    places = [(e.id, e.start.hour) for e in week.events if e.kind == "working_location"]
    assert places == [("wl-home", 0), ("wl-office", 13)]


def test_a_colleagues_working_location_stays_out_when_the_own_calendar_is_switched_off() -> None:
    selection = CalendarSelection(adapter="google", excluded=["own@example.com"])
    window = Window(since=NOW, until=NOW + timedelta(days=2))
    events, _, _ = read_selected(ThreeCalendars(), window, "google", selection)
    assert all(e.kind != "working_location" for e in events)


def test_next_and_the_countdown_see_one_meeting_not_a_working_location() -> None:
    agenda = read_agenda(ThreeCalendars(), Bindings(), NOW)
    assert agenda.current is None
    assert agenda.next is not None
    assert agenda.next.id == "planning"
    window = Window(since=NOW, until=NOW + timedelta(days=2))
    events, _, _ = read_selected(ThreeCalendars(), window, "google", CalendarSelection())
    assert len([e for e in events if e.id == "planning"]) == 1


def test_the_identity_is_never_passed_on() -> None:
    event = Event.model_validate(DATA["events"]["own@example.com"][3])
    assert event.ical_uid == "daily@example.com"
    assert "ical_uid" not in event.model_dump()
    assert "original_start" not in event.model_dump(mode="json")


@pytest.mark.parametrize("uid", ["", "a" * 1025, "line\nbreak", 7])
def test_a_uid_that_is_not_one_line_counts_as_none(uid: object) -> None:
    start = NOW
    event = Event.model_validate({"id": "x", "title": "x", "start": start, "end": start, "ical_uid": uid})
    assert event.ical_uid is None
    assert copy_key(event)[0] == "id"


def test_a_private_copy_keeps_the_merged_entry_private() -> None:
    start = NOW
    base = {"id": "x", "ical_uid": "x@example.com", "title": "x", "start": start, "end": start + timedelta(hours=1)}
    own = Event.model_validate(base | {"response": "accepted"})
    shared = Event.model_validate(base | {"private": True})
    other = Event.model_validate(base | {"description": "notes"})
    [(source, merged)] = merge_copies([("b", False, other), ("a", True, own), ("c", False, shared)])
    assert source == "a"
    assert merged.private is True
    assert merged.description is None
    assert merged.ical_uid == "x@example.com"


def test_a_single_calendar_read_keeps_its_working_locations() -> None:
    start = NOW
    place = Event.model_validate({"id": "w", "title": "Home", "start": start, "end": start, "kind": "working_location"})
    assert merge_copies([(None, True, place), (None, True, place)]) == [(None, place)]
