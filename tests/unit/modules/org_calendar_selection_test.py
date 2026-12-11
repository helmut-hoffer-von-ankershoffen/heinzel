"""One calendar selection for every surface: all calendars by default, the ones switched off kept on the server."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from heinzel import CalendarSource, Event, FreeBusy, HeinzelError, Window
from heinzel.kernel import Requirement
from heinzel.modules.org import _attention_service as service
from heinzel.modules.org._agenda import read_agenda, read_week
from heinzel.modules.org._attention_service import read_events
from heinzel.modules.org._selection import CalendarChoice

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")
NOW = datetime(2026, 12, 7, 14, 5, tzinfo=BERLIN)


def meeting(title: str, hour: int, minute: int, minutes: int) -> Event:
    start = datetime(2026, 12, 7, hour, minute, tzinfo=BERLIN)
    return Event.model_validate(
        {"id": title, "title": title, "start": start, "end": start + timedelta(minutes=minutes)}
    )


class TwoCalendars:
    """A connector with a default calendar that is empty and a second one holding the meetings."""

    def __init__(self) -> None:
        self.sources = [
            CalendarSource(id="default", title="Default", primary=True),
            CalendarSource(id="second", title="Second"),
        ]
        self.by_id = {
            "default": [],
            "second": [meeting("Test Meeting 1", 14, 0, 20), meeting("Test Meeting 2", 14, 30, 20)],
        }

    def events(self, window: Window) -> list[Event]:
        return self.by_id["default"]  # what a plain read answers: the default calendar only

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


def make_choice(state_dir) -> CalendarChoice:
    return CalendarChoice(SimpleNamespace(settings=SimpleNamespace(state_dir=state_dir)))  # type: ignore[arg-type]


@pytest.fixture
def choice(tmp_path) -> CalendarChoice:
    return make_choice(tmp_path)


def test_every_calendar_is_read_by_default_so_the_footer_agrees_with_the_sidebar(choice):
    calendar = TwoCalendars()
    agenda = read_agenda(calendar, Bindings(), NOW, choice)
    assert agenda.current is not None
    assert agenda.current.title == "Test Meeting 1"
    assert agenda.next is not None
    assert agenda.next.title == "Test Meeting 2"
    week = read_week(calendar, Bindings(), NOW, 0, choice=choice)
    assert [e.title for e in week.events] == ["Test Meeting 1", "Test Meeting 2"]
    assert week.excluded == []


def test_without_a_selection_source_the_default_is_still_all_calendars():
    agenda = read_agenda(TwoCalendars(), Bindings(), NOW)
    assert agenda.current is not None
    assert agenda.current.title == "Test Meeting 1"


def test_a_calendar_switched_off_leaves_every_surface_and_a_later_one_is_included(choice):
    calendar = TwoCalendars()
    choice.choose("google", ["second"])
    agenda = read_agenda(calendar, Bindings(), NOW, choice)
    assert (agenda.current, agenda.next) == (None, None)
    assert read_week(calendar, Bindings(), NOW, 0, choice=choice).events == []
    calendar.sources.append(CalendarSource(id="third", title="Third"))
    calendar.by_id["third"] = [meeting("Added later", 14, 10, 30)]
    later = read_agenda(calendar, Bindings(), NOW, choice)
    assert later.next is not None
    assert later.next.title == "Added later"
    assert read_week(calendar, Bindings(), NOW, 0, choice=choice).excluded == ["second"]


def test_the_countdown_source_follows_the_selection(monkeypatch, choice):
    monkeypatch.setattr(service, "clock", lambda: NOW)
    calendar = TwoCalendars()
    assert [e.title for e in read_events(calendar, Bindings(), choice).events] == ["Test Meeting 1", "Test Meeting 2"]
    choice.choose("google", ["second"])
    assert read_events(calendar, Bindings(), choice).events == []


def test_the_choice_is_kept_per_adapter_and_survives_a_new_service(choice, tmp_path):
    choice.choose("google", ["second", "second"])
    choice.choose("other", ["x"])
    again = make_choice(tmp_path)
    assert again.excluded("google") == ["second"]
    assert again.excluded("other") == ["x"]
    assert again.excluded("unknown") == []
    again.choose("google", [])
    assert again.excluded("google") == []
    assert again.excluded("other") == ["x"]


def test_a_broken_or_invalid_choice_never_hides_calendars(choice, tmp_path):
    (tmp_path / "org").mkdir()
    (tmp_path / "org" / "calendar-selection.json").write_text("{not json", encoding="utf-8")
    assert choice.excluded("google") == []
    with pytest.raises(HeinzelError, match="invalid"):
        choice.choose("google", [""])
    with pytest.raises(HeinzelError, match="invalid"):
        choice.choose("google", [str(i) for i in range(101)])


def test_a_failing_selected_calendar_is_a_problem_not_a_free_calendar(choice):
    class Failing(TwoCalendars):
        def events_for(self, calendar: str, window: Window) -> list[Event]:
            msg = "token expired"
            raise HeinzelError(msg)

    agenda = read_agenda(Failing(), Bindings(), NOW, choice)
    assert agenda.problem is not None
    assert "token expired" in agenda.problem


class MainCalendarOnly:
    """A connector version without `calendars()`: a plain read answers its main calendar only."""

    def events(self, window: Window) -> list[Event]:
        return [meeting("Test Meeting 1", 14, 0, 20)]

    def free_busy(self, people: str, window: Window) -> list[FreeBusy]:
        return []


def test_a_connector_that_cannot_list_calendars_is_named_with_the_update_not_a_bare_unavailable(choice):
    # k5azd: the panel said only "Calendar choices unavailable." while just the main calendar was read.
    week = read_week(MainCalendarOnly(), Bindings(), NOW, 0, choice=choice)
    assert [e.title for e in week.events] == ["Test Meeting 1"]
    assert week.calendars is None
    assert week.sources_note is not None
    assert "google calendar connector" in week.sources_note
    assert "only its main calendar" in week.sources_note
    assert week.sources_note.endswith("hz system update")
    listed = read_week(TwoCalendars(), Bindings(), NOW, 0, choice=choice)
    assert listed.sources_note is None
