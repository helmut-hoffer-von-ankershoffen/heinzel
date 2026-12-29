"""What is coming up in all calendars: short enough for an agent to get all of it, and it says what is missing."""

from datetime import datetime, time, timedelta

import pytest

from heinzel import CalendarSource, Event, HeinzelError
from heinzel.modules.org._agenda import read_agenda, read_week
from heinzel.modules.org._coming import ROOM, read_calendars, read_coming, render_calendars, render_coming
from heinzel.services.session._chat_policy import RESULT_LIMIT
from tests.unit.modules.org_calendar_selection_test import (  # noqa: F401
    BERLIN,
    NOW,
    Bindings,
    MainCalendarOnly,
    TwoCalendars,
    choice,
    meeting,
)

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


class Asked(TwoCalendars):
    """A connector that hands over only what lies in the window it is asked for, as every real one does."""

    def __init__(self, *entries: Event) -> None:
        super().__init__()
        self.by_id = {"default": list(entries[::2]), "second": list(entries[1::2])}

    def events_for(self, calendar, window):
        return [each for each in self.by_id[calendar] if each.start < window.until and each.end > window.since]


EVENING = NOW.replace(hour=19, minute=45)
MIDNIGHT = datetime.combine(NOW.date(), time(), tzinfo=BERLIN)
DAY = timedelta(days=1)
FOUR = [meeting(f"Talk {hour}", hour, 0, 60) for hour in (9, 11, 14, 17)]


def test_in_the_evening_the_day_that_is_over_is_no_empty_day(choice):  # noqa: F811
    """A run at 19:45 with four appointments behind it said "No appointments today": it was read from now on."""
    choir = Event(id="choir", title="Choir", start=MIDNIGHT + DAY * 1.4, end=MIDNIGHT + DAY * 1.5)
    found = read_coming(Asked(*FOUR, choir), Bindings(), EVENING, 2, choice)
    assert [(each.title, each.state) for each in found.entries] == [
        *((each.title, "over") for each in FOUR),
        ("Choir", "coming"),
    ]
    assert found.today == "Nothing more today; 4 entries of today are over."
    assert [each.day for each in found.entries] == [*["Monday, 07 December"] * 4, "Tuesday, 08 December"]
    assert (found.since, found.until) == (MIDNIGHT, MIDNIGHT + 2 * DAY)
    assert found.covers == (
        "Monday, 07 December, 00:00 to Tuesday, 08 December, 24:00, in Default, Second. It is now Monday, 19:45. "
        "What is at any other time, or in another calendar, is not known."
    )
    shown = render_coming(found).plain
    assert "17:00 to 18:00, Talk 17, Default, over" not in shown
    assert "17:00 to 18:00, Talk 17, Second, over" in shown


def test_what_lasts_all_day_what_began_yesterday_and_what_is_on_now_belong_to_today(choice):  # noqa: F811
    noon = NOW.replace(hour=12, minute=0)
    entries = [
        Event(id="gone", title="Gone", start=MIDNIGHT - DAY, end=MIDNIGHT, all_day=True),
        Event(id="fair", title="Fair", start=MIDNIGHT, end=MIDNIGHT + DAY, all_day=True),
        Event(id="trip", title="Trip", start=noon - DAY, end=noon + DAY),
        Event(id="call", title="Call", start=EVENING - timedelta(minutes=15), end=EVENING + timedelta(minutes=15)),
        Event(id="tea", title="Tea", start=EVENING + timedelta(hours=1), end=EVENING + timedelta(hours=2)),
        FOUR[0],
    ]
    found = read_coming(Asked(*entries), Bindings(), EVENING, 2, choice)
    assert {each.title: each.state for each in found.entries} == {
        "Trip": "now",
        "Fair": "now",
        "Talk 9": "over",
        "Call": "now",
        "Tea": "coming",
    }
    assert found.today == "Today: 1 is over, 3 are on now, 1 is still to come."
    assert "Sunday" not in render_coming(found).plain  # the trip stands under today, where it is


@pytest.mark.parametrize(
    ("entries", "said"),
    [
        ([], "Nothing today."),
        (FOUR[:1], "Nothing more today; 1 entry of today is over."),
        ([meeting("Tea", 20, 0, 30)], "Today: 1 is still to come."),
        ([*FOUR, meeting("Tea", 20, 0, 30), meeting("Ada", 21, 0, 30)], "Today: 4 are over, 2 are still to come."),
    ],
)
def test_how_today_stands_is_said_in_words(choice, entries, said):  # noqa: F811
    assert read_coming(Asked(*entries), Bindings(), EVENING, 2, choice).today == said


def test_what_is_over_gives_way_to_what_is_coming(choice):  # noqa: F811
    """Anybody can send invitations: a flood of them this morning must not push out this evening."""
    flood = [
        Event(
            id=f"f{at}",
            title="Talk " * 30,
            start=MIDNIGHT + DAY * at / 400,
            end=MIDNIGHT + DAY * at / 399,
            location="x" * 150,
        )
        for at in range(1, 301)
    ]
    tea = meeting("Tea with Ada", 21, 0, 30).model_copy(update={"response": "pending"})
    found = read_coming(Asked(*flood, tea), Bindings(), EVENING, 2, choice)
    assert "Tea with Ada" in [each.title for each in found.entries]
    assert (found.left_out, found.over_left_out > 100) == (0, True)
    assert found.today == "Today: 300 are over, 1 is still to come."
    assert len(found.model_dump_json()) < ROOM + 2000 < RESULT_LIMIT
    assert f"And {found.over_left_out} more that are over." in render_coming(found).plain


def test_a_calendar_that_was_not_read_is_not_covered(choice):  # noqa: F811
    found = read_coming(Broken(), Bindings(), NOW, 2, choice)
    assert "24:00, in Default. It is" in found.covers
    assert found.today == "Today: 1 is still to come. But not every calendar could be read."
    calendar = Broken()
    calendar.sources = calendar.sources[1:]
    nothing = read_coming(calendar, Bindings(), NOW, 2, choice)
    assert (nothing.covers, nothing.today) == ("No calendar was read.", "")
    assert nothing.problem == "None of your calendars could be read."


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


def test_a_connector_that_lists_no_calendars_is_read_and_has_no_problem(choice):  # noqa: F811
    found = read_calendars(MainCalendarOnly(), Bindings(), choice)
    assert (found.provider, found.read, found.problem) == ("google", [], None)
    assert found.sources_note == "Only your main calendar is read so far. An update may bring the others."
    assert render_calendars(found).plain == found.sources_note


def test_tomorrow_is_always_read_and_the_answer_says_which_days_it_covers(choice):  # noqa: F811
    """An agent that asked for one day wrote that tomorrow's entries were in no calendar."""
    calendar, tomorrow = TwoCalendars(), NOW + timedelta(days=1)
    calendar.by_id["second"] = [Event(id="t", title="Dentist", start=tomorrow, end=tomorrow + timedelta(hours=1))]
    found = read_coming(calendar, Bindings(), NOW, 1, choice)
    assert [each.title for each in found.entries] == ["Dentist"]
    assert found.covers.startswith(f"{NOW:%A, %d %B}, 00:00 to {tomorrow:%A, %d %B}, 24:00, in ")
