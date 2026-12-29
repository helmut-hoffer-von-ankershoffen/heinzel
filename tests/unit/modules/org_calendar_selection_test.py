"""One calendar selection for every surface: all calendars by default, the ones switched off kept on the server."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from heinzel import CalendarSource, Event, FreeBusy, HeinzelError, Window
from heinzel.kernel import Requirement
from heinzel.modules.org import _agenda
from heinzel.modules.org import _attention_service as service
from heinzel.modules.org._agenda import READERS, read_agenda, read_week
from heinzel.modules.org._attention_service import read_events
from heinzel.modules.org._selection import CalendarChoice
from heinzel.testing import scaled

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


class ManyCalendars(TwoCalendars):
    """A connector whose calendars each hold one meeting; it knows how many are read at the same time."""

    def __init__(self, count: int, together: int) -> None:
        super().__init__()
        self.sources = [CalendarSource(id=str(n), title=f"Calendar {n}", primary=n == 0) for n in range(count)]
        self.by_id = {str(n): [meeting(f"Meeting {n}", 15 + n // 4, n % 4 * 10, 5)] for n in range(count)}
        self.together = threading.Barrier(together)
        self.lock = threading.Lock()
        self.read: list[tuple[str, str | None]] = []
        self.reading = self.most = 0
        self.lasts = 0.0
        self.broken: set[str] = set()

    def events_for(self, calendar: str, window: Window) -> list[Event]:
        with self.lock:
            self.read.append((calendar, CALLER.get()))
            self.reading += 1
            self.most = max(self.most, self.reading)
        try:
            time.sleep(self.lasts)
            self.together.wait(scaled(10))  # raises unless as many reads run at the same time
            if calendar in self.broken:
                msg = f"no answer from {calendar}"
                raise HeinzelError(msg)
            return self.by_id[calendar]
        finally:
            with self.lock:
                self.reading -= 1


CALLER: ContextVar[str | None] = ContextVar("test_caller", default=None)


def test_the_calendars_of_one_answer_are_read_side_by_side_each_once():
    calendar = ManyCalendars(2 * READERS, together=READERS)
    token = CALLER.set("web")
    try:
        week = read_week(calendar, Bindings(), NOW, 0)
    finally:
        CALLER.reset(token)
    assert week.warnings == []
    assert [event.title for event in week.events] == [f"Meeting {n}" for n in range(2 * READERS)]
    assert sorted(calendar.read) == [(str(n), "web") for n in range(2 * READERS)]
    assert calendar.most == READERS


def test_rounds_side_by_side_share_one_limit_of_reads():
    """The meetings answer runs three rounds at once: twelve reads together would start twelve tools."""
    calendar = ManyCalendars(READERS, together=1)
    calendar.lasts = 0.05  # long enough for every round to begin while the first reads run
    with ThreadPoolExecutor(max_workers=3) as rounds:
        weeks = [rounds.submit(read_week, calendar, Bindings(), NOW, 0) for _ in range(3)]
    assert [week.result().warnings for week in weeks] == [[], [], []]
    assert len(calendar.read) == 3 * READERS
    assert calendar.most == READERS


def test_hanging_calendars_never_stop_the_others(monkeypatch):
    monkeypatch.setattr(_agenda, "READ_WAIT", 0.05)
    go_on = threading.Event()
    hanging = ManyCalendars(READERS, together=READERS + 1)  # the test is the last party: all hold their turn by then

    def hang(calendar: str, window: Window) -> list[Event]:
        hanging.together.wait(scaled(10))
        go_on.wait(scaled(30))
        return []

    monkeypatch.setattr(hanging, "events_for", hang)
    with ThreadPoolExecutor(max_workers=2) as rounds:
        stuck = rounds.submit(read_week, hanging, Bindings(), NOW, 0)
        try:
            hanging.together.wait(scaled(10))
            week = rounds.submit(read_week, ManyCalendars(1, together=1), Bindings(), NOW, 0).result(scaled(10))
            assert [event.title for event in week.events] == ["Meeting 0"]
            assert not stuck.done()
        finally:
            go_on.set()
        assert stuck.result(scaled(10)).warnings == []
    assert _agenda._READING._value == READERS  # every turn is given back, and only those taken


def test_reads_that_read_another_calendar_finish(monkeypatch):
    monkeypatch.setattr(_agenda, "READ_WAIT", 0.05)
    outer = ManyCalendars(READERS, together=READERS)

    def nested(calendar: str, window: Window) -> list[Event]:
        outer.together.wait(scaled(10))  # all turns are taken before any of them asks for a second one
        assert len(read_week(ManyCalendars(1, together=1), Bindings(), NOW, 0).events) == 1
        return outer.by_id[calendar]

    monkeypatch.setattr(outer, "events_for", nested)
    week = read_week(outer, Bindings(), NOW, 0)
    assert week.warnings == []
    assert len(week.events) == READERS


def test_failed_calendars_are_named_in_the_order_of_the_list():
    calendar = ManyCalendars(READERS, together=READERS)
    calendar.broken = {"0", "2"}
    week = read_week(calendar, Bindings(), NOW, 0)
    assert week.warnings == ["Calendar 0: no answer from 0", "Calendar 2: no answer from 2"]
    assert [event.title for event in week.events] == ["Meeting 1", "Meeting 3"]


def test_one_calendar_is_read_in_the_callers_own_thread(monkeypatch):
    monkeypatch.setattr(_agenda, "ThreadPoolExecutor", lambda **_kwargs: pytest.fail("a pool for one read"))
    assert len(read_week(ManyCalendars(1, together=1), Bindings(), NOW, 0).events) == 1
