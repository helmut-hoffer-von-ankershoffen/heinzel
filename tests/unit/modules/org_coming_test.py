"""What is coming up in all calendars: short enough for an agent to get all of it, and it says what is missing."""

from datetime import timedelta

import pytest

from heinzel import CalendarSource, Event, HeinzelError
from heinzel.modules.org._agenda import read_agenda, read_week
from heinzel.modules.org._coming import ROOM, read_calendars, read_coming, render_calendars, render_coming
from heinzel.services.session._chat_policy import RESULT_LIMIT
from tests.unit.modules.org_calendar_selection_test import NOW, Bindings, TwoCalendars, choice, meeting  # noqa: F401

pytestmark = pytest.mark.unit


class Broken(TwoCalendars):
    """The second calendar can't be read, and the first has one meeting."""

    def __init__(self) -> None:
        super().__init__()
        self.by_id["default"] = [meeting("Own", 15, 0, 20)]

    def events_for(self, calendar, window):
        if calendar == "second":
            msg = "The sign-in ended"
            raise HeinzelError(msg)
        return super().events_for(calendar, window)


def test_every_calendar_that_is_on_is_read(choice):  # noqa: F811
    calendar = TwoCalendars()
    calendar.sources.append(CalendarSource(id="off", title="Off"))
    calendar.by_id["off"] = [meeting("Not mine", 16, 0, 20)]
    choice.choose("google", ["off"])
    found = read_coming(calendar, Bindings(), NOW, 2, choice)
    assert [(each.title, each.calendar) for each in found.entries] == [
        ("Test Meeting 1", "Second"),
        ("Test Meeting 2", "Second"),
    ]
    assert (found.calendars, found.switched_off, found.problem, found.warnings) == (["Default", "Second"], 1, None, [])
    assert "14:30 to 14:50, Test Meeting 2, Second" in render_coming(found).plain


def test_a_calendar_that_can_not_be_read_is_named(choice):  # noqa: F811
    found = read_coming(Broken(), Bindings(), NOW, 2, choice)
    assert ([each.title for each in found.entries], found.warnings) == (["Own"], ["Second: The sign-in ended"])
    assert found.problem is None
    assert render_coming(found).plain.startswith("Second: The sign-in ended")
    assert read_agenda(Broken(), Bindings(), NOW, choice).warnings == ["Second: The sign-in ended"]


def test_an_agent_gets_today_on_a_sunday_too_and_hears_how_much_is_left_out(choice):  # noqa: F811
    """The week begins on Monday, and an agent is handed only its first 20,000 characters."""
    calendar, sunday = TwoCalendars(), NOW + timedelta(days=6)
    week = [NOW - timedelta(hours=5) + timedelta(minutes=30 * at) for at in range(300)]
    calendar.by_id["second"] = [
        Event(id=f"e{at}", title=f"Talk {at}", start=start, end=start + timedelta(minutes=20), description="Why. " * 80)
        for at, start in enumerate(week)
    ]
    calendar.by_id["second"].append(
        Event(id="last", title="Tea with Ada", start=sunday, end=sunday + timedelta(hours=1))
    )
    assert "Tea with Ada" not in read_week(calendar, Bindings(), sunday, 0).model_dump_json()[:RESULT_LIMIT]
    found = read_coming(calendar, Bindings(), sunday, 2, choice)
    assert "Tea with Ada" in [each.title for each in found.entries]
    many = read_coming(calendar, Bindings(), NOW, 14, choice)
    assert len(many.model_dump_json()) < ROOM + 2000 < RESULT_LIMIT
    assert many.left_out > 0
    assert f"And {many.left_out} more." in render_coming(many).plain


def test_no_calendar_is_a_sentence(choice):  # noqa: F811
    class Unbound(Bindings):
        def serves(self, _requirement):
            return None, "nothing is installed"

    found = read_coming(TwoCalendars(), Unbound(), NOW, 2, choice)
    assert (found.entries, found.problem.startswith("No calendar can be read.")) == ([], True)
    assert read_coming(TwoCalendars(), Bindings(), NOW + timedelta(days=30), 1, choice).entries == []


def test_a_flood_of_invitations_does_not_push_out_what_is_agreed(choice):  # noqa: F811
    """Anybody can send invitations; what the person has not answered gives way first."""
    calendar, start = TwoCalendars(), NOW + timedelta(minutes=1)
    calendar.by_id["second"] = [
        Event(
            id=f"l{at}",
            title="x" * 160,
            location="y" * 160,
            description="z" * 200,
            response="pending",
            start=start,
            end=start + timedelta(hours=1),
        )
        for at in range(40)
    ]
    later = start + timedelta(hours=3)
    calendar.by_id["default"] = [Event(id="own", title="Clinic", start=later, end=later + timedelta(hours=1))]
    found = read_coming(calendar, Bindings(), NOW, 2, choice)
    assert found.left_out > 0
    assert found.entries[-1].title == "Clinic"
    assert found.left_out + len(found.entries) == 41


def test_the_calendars_that_are_read_are_known_by_name(choice):  # noqa: F811
    choice.choose("google", ["second"])
    found = read_calendars(TwoCalendars(), Bindings(), choice)
    assert (found.provider, found.read, found.switched_off, found.problem) == ("google", ["Default"], ["Second"], None)
    assert render_calendars(found).plain == "  Default\nSwitched off:\n  Second"

    class Away(TwoCalendars):
        def calendars(self):
            msg = "The sign-in ended"
            raise HeinzelError(msg)

    away = read_calendars(Away(), Bindings(), choice)
    assert (away.provider, away.read, away.problem) == ("google", [], "The sign-in ended")


def test_tomorrow_is_always_read_and_the_answer_says_which_days_it_covers(choice):  # noqa: F811
    """An agent that asked for one day wrote that tomorrow's entries were in no calendar."""
    calendar, tomorrow = TwoCalendars(), NOW + timedelta(days=1)
    calendar.by_id["second"] = [Event(id="t", title="Dentist", start=tomorrow, end=tomorrow + timedelta(hours=1))]
    found = read_coming(calendar, Bindings(), NOW, 1, choice)
    assert [each.title for each in found.entries] == ["Dentist"]
    assert found.covers == f"{NOW:%A, %d %B} to {tomorrow:%A, %d %B}"
