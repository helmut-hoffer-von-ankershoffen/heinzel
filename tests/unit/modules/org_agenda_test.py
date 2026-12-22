"""`hz org agenda`: the meeting now and the next one from a fake calendar, and how it degrades without one."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from heinzel import (
    CalendarSource,
    Event,
    FreeBusy,
    HeinzelError,
    LiveTime,
    LiveUntil,
    NotSupportedError,
    OpenUrl,
    RunCommand,
    Window,
)
from heinzel.kernel import Requirement
from heinzel.modules.org import _agenda as agenda_module
from heinzel.modules.org._agenda import Agenda, local_now, read_agenda, status_item
from heinzel.modules.org._render import render_agenda

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")
NOW = datetime(2026, 10, 26, 10, 15, tzinfo=BERLIN)


def event(title: str, start: str, minutes: int = 30, **fields: object) -> Event:
    begins = datetime.fromisoformat(start).replace(tzinfo=BERLIN)
    return Event.model_validate(
        {"id": title, "title": title, "start": begins, "end": begins + timedelta(minutes=minutes), **fields}
    )


class FakeCalendar:
    """A calendar for tests: returns fixed events, or raises."""

    def __init__(self, *events: Event, error: Exception | None = None) -> None:
        self.found = list(events)
        self.error = error
        self.windows: list[Window] = []

    def events(self, window: Window) -> list[Event]:
        self.windows.append(window)
        if self.error is not None:
            raise self.error
        return self.found

    def free_busy(self, people: str, window: Window) -> list[FreeBusy]:
        return []


class FakeBindings:
    """Bindings for tests: a calendar adapter is bound, or not."""

    def __init__(
        self,
        adapter: str | None = "google",
        problem: str | None = None,
        bound: str | None = None,
        *,
        write: bool = False,
    ) -> None:
        self.adapter = adapter
        self.problem = problem
        self.bound_to = bound if bound is not None else adapter
        self.write = write
        self.asked: list[str] = []

    def bound(self, capability: str) -> str | None:
        assert capability == "calendar"
        return self.bound_to

    def fix(self, capability: str) -> str:
        return f"Bind an installed adapter (google): {self.command(capability)}"

    def serves(self, requirement: Requirement) -> tuple[str | None, str | None]:
        self.asked.append(str(requirement))
        if str(requirement) == "calendar:write":
            # Like the kernel: a bound adapter lacking a mode is returned with the reason.
            if self.adapter is None or self.problem is not None:
                return self.adapter, self.problem
            return self.adapter, None if self.write else f"{self.adapter} serves only read, not write"
        assert str(requirement) == "calendar:read"
        return self.adapter, self.problem

    def command(self, capability: str) -> str:
        return f"hz system config set capabilities.{capability} google"


def text(agenda: Agenda) -> str:
    rendered = render_agenda(agenda)
    renderables = getattr(rendered, "renderables", [rendered])
    return "\n".join(str(part) for part in renderables)


def test_no_calendar_bound_says_so_with_the_command_and_reads_nothing():
    calendar = FakeCalendar()
    agenda = read_agenda(calendar, FakeBindings(None, "no adapter bound"), NOW)
    assert agenda.calendar is None
    assert agenda.current is None
    assert agenda.next is None
    assert agenda.problem == "No calendar connected (calendar:read: no adapter bound)."
    assert agenda.fix == "hz system config set capabilities.calendar google"
    assert calendar.windows == []
    assert text(agenda).endswith("Run `hz system config set capabilities.calendar google`.")


def test_a_broken_binding_says_so_without_a_connect_command():
    calendar = FakeCalendar()
    bindings = FakeBindings(None, "no installed module provides calendar as 'gogle'", bound="gogle")
    agenda = read_agenda(calendar, bindings, NOW)
    assert agenda.calendar == "gogle"
    assert agenda.fix is None
    assert agenda.problem == (
        "Your calendar binding 'gogle' can't be used: no installed module provides calendar as 'gogle'. "
        "Bind an installed adapter (google): hz system config set capabilities.calendar google"
    )
    assert calendar.windows == []


def test_writable_is_true_when_the_bound_adapter_declares_write():
    agenda = read_agenda(FakeCalendar(), FakeBindings(write=True), NOW)
    assert agenda.writable is True


def test_writable_is_false_for_a_read_only_adapter():
    bindings = FakeBindings()
    agenda = read_agenda(FakeCalendar(), bindings, NOW)
    assert agenda.writable is False
    assert "calendar:write" in bindings.asked


def test_writable_is_unknown_without_a_usable_calendar():
    assert read_agenda(FakeCalendar(), FakeBindings(None, "no adapter bound"), NOW).writable is None
    broken = FakeBindings(None, "no installed module provides calendar as 'gogle'", bound="gogle")
    assert read_agenda(FakeCalendar(), broken, NOW).writable is None
    assert Agenda.model_validate({"now": NOW}).writable is None


def test_writable_is_kept_when_reading_fails():
    calendar = FakeCalendar(error=HeinzelError("sign in again"))
    assert read_agenda(calendar, FakeBindings(write=True), NOW).writable is True


def test_the_meeting_in_progress_is_current_and_the_one_started_last_wins():
    standup = event("Standup", "2026-10-26T10:00", 30, conference_url="https://meet.example.com/abc")
    workshop = event("Workshop", "2026-10-26T09:00", 120)
    review = event("Review", "2026-10-26T11:00")
    agenda = read_agenda(FakeCalendar(workshop, standup, review), FakeBindings(), NOW)
    assert agenda.calendar == "google"
    assert agenda.problem is None
    assert agenda.current == standup
    assert agenda.next == review
    assert text(agenda) == "Now:  Standup, until 10:30 (https://meet.example.com/abc)\nNext: Review, at 11:00"


def test_with_nothing_in_progress_only_the_next_one_is_set():
    tomorrow = event("Planning", "2026-10-27T09:00")
    later = event("Retro", "2026-10-27T15:00")
    ended = event("Breakfast", "2026-10-26T09:45")  # ends at 10:15, exactly now: over
    calendar = FakeCalendar(later, ended, tomorrow)
    agenda = read_agenda(calendar, FakeBindings(), NOW)
    assert agenda.current is None
    assert agenda.next == tomorrow
    assert calendar.windows == [Window(since=NOW, until=datetime(2026, 10, 28, tzinfo=BERLIN))]
    assert text(agenda) == "Now:  free\nNext: Planning, at Tue 09:00"


def test_all_day_and_cancelled_events_are_skipped():
    holiday = event("Holiday", "2026-10-26T00:00", 24 * 60, all_day=True)
    cancelled_now = event("Cancelled sync", "2026-10-26T10:00", status="cancelled")
    cancelled_next = event("Cancelled 1:1", "2026-10-26T10:30", status="cancelled")
    agenda = read_agenda(FakeCalendar(holiday, cancelled_now, cancelled_next), FakeBindings(), NOW)
    assert agenda.current is None
    assert agenda.next is None
    assert text(agenda) == "Now:  free\nNext: nothing until the end of tomorrow"


def test_an_adapter_error_degrades_to_its_message():
    expired = HeinzelError("Your Google sign-in expired; run `gws auth login`.")
    agenda = read_agenda(FakeCalendar(error=expired), FakeBindings(), NOW)
    assert agenda.calendar == "google"
    assert agenda.problem == "Your Google sign-in expired; run `gws auth login`."
    assert agenda.fix is None
    assert text(agenda) == "Your Google sign-in expired; run `gws auth login`."


def test_an_adapter_crash_degrades_without_its_message():
    agenda = read_agenda(FakeCalendar(error=RuntimeError("token=secret")), FakeBindings(), NOW)
    assert agenda.problem == "Reading your google calendar failed: RuntimeError"


def test_now_is_in_your_time_zone_or_this_machines_by_name(monkeypatch):
    assert local_now("Asia/Tokyo").tzinfo == ZoneInfo("Asia/Tokyo")
    monkeypatch.setattr(agenda_module, "local_timezone", lambda: "America/New_York")
    assert local_now(None).tzinfo == ZoneInfo("America/New_York")
    monkeypatch.setattr(agenda_module, "local_timezone", lambda: None)
    assert local_now(None).utcoffset() is not None


def test_the_status_item_joins_the_meeting_now():

    now = event("Acme standup " + "x" * 80, "2026-10-26T10:00", conference_url="https://meet.acme.example/j/1")
    item = status_item(Agenda(now=NOW, current=now, calendar="google"))
    assert item is not None
    assert (item.tone, item.icon, item.live) == ("ok", "video", LiveTime(at=now.end))
    assert item.text.endswith("… until")
    assert len(item.text) <= 80
    assert item.effect == OpenUrl(url="https://meet.acme.example/j/1")


def test_the_status_item_drops_a_join_link_that_isnt_https():

    now = event("Standup", "2026-10-26T10:00", conference_url="http://meet.acme.example/j/1")
    item = status_item(Agenda(now=NOW, current=now, calendar="google"))
    assert item is not None
    assert (item.effect, item.detail) == (None, [])


def test_the_status_item_counts_down_to_the_next_meeting_or_says_why_there_is_none():

    upcoming = event("Review", "2026-10-26T11:00")
    item = status_item(Agenda(now=NOW, next=upcoming, calendar="google"))
    assert item is not None
    assert (item.text, item.live) == ("Next: Review", LiveUntil(at=upcoming.start))
    missing = status_item(Agenda(now=NOW, problem="No calendar connected.", fix="hz setup google"))
    assert missing is not None
    assert (missing.text, missing.effect) == ("No calendar", RunCommand(command="hz setup google"))
    odd = status_item(Agenda(now=NOW, calendar="google", problem="expired", fix="open the settings; then retry"))
    assert odd is not None
    assert (odd.text, odd.effect) == ("Calendar unavailable", None)
    assert status_item(Agenda(now=NOW, calendar="google")) is None


def test_week_includes_all_day_and_overlap_but_excludes_cancelled_and_outside():
    from heinzel.modules.org._agenda import read_week

    holiday = event("Holiday", "2026-10-26T00:00", 1440, all_day=True)
    overlap = event("Overnight", "2026-10-25T23:00", 120)
    cancelled = event("Cancelled", "2026-10-27T10:00", status="cancelled")
    outside = event("Outside", "2026-11-02T00:00")
    calendar = FakeCalendar(outside, cancelled, holiday, overlap)
    result = read_week(calendar, FakeBindings(), NOW, 0)
    assert [item.id for item in result.events] == [overlap.id, holiday.id]
    assert result.since == datetime(2026, 10, 26, tzinfo=BERLIN)
    assert result.until == datetime(2026, 11, 2, tzinfo=BERLIN)
    assert calendar.windows == [Window(since=result.since, until=result.until)]


def test_week_uses_local_midnights_across_daylight_saving_and_reports_errors():
    from heinzel.modules.org._agenda import read_week

    result = read_week(FakeCalendar(), FakeBindings(), NOW, -1)
    assert result.since.utcoffset() == timedelta(hours=2)
    assert result.until.utcoffset() == timedelta(hours=1)
    assert result.timezone == "Europe/Berlin"
    assert read_week(FakeCalendar(), FakeBindings(None, "missing"), NOW, 0).problem == "No calendar connected."
    assert read_week(FakeCalendar(error=RuntimeError("secret")), FakeBindings(), NOW, 0).problem == (
        "Reading your calendar failed: RuntimeError"
    )


def test_week_does_not_hide_calendar_discovery_or_read_failures():
    from heinzel.modules.org._agenda import read_week

    class Broken(FakeCalendar):
        def calendars(self):
            msg = "Calendar list unavailable"
            raise HeinzelError(msg)

    broken = Broken(event("Legacy", "2026-10-26T10:00"))
    assert read_week(broken, FakeBindings(), NOW, 0).problem == "Calendar list unavailable"
    assert broken.windows == []

    class Partial(FakeCalendar):
        def calendars(self):
            return [CalendarSource(id="one", title="One")]

        def events_for(self, calendar, window):
            capability = "calendar"
            raise NotSupportedError(capability, "events_for")

    partial = Partial(event("Legacy", "2026-10-26T10:00"))
    result = read_week(partial, FakeBindings(), NOW, 0)
    assert result.problem is None
    assert "can't events for" in result.warnings[0]
    assert result.calendars[0].id == "one"
    assert partial.windows == []


def test_agenda_selects_the_correct_occurrence_during_the_repeated_dst_hour():
    from datetime import UTC

    first = datetime(2026, 10, 25, 2, 10, tzinfo=BERLIN, fold=0)
    second = datetime(2026, 10, 25, 2, 10, tzinfo=BERLIN, fold=1)
    now = datetime(2026, 10, 25, 2, 20, tzinfo=BERLIN, fold=0)
    earlier = Event(id="1", title="First", start=first, end=first.astimezone(UTC) + timedelta(minutes=30))
    later = Event(id="2", title="Second", start=second, end=second.astimezone(UTC) + timedelta(minutes=30))
    result = read_agenda(FakeCalendar(earlier, later), FakeBindings(), now)
    assert result.current == earlier
    assert result.next == later


def answered(title: str, start: str, answer: str | None, minutes: int = 30) -> Event:
    mine = {"organized_by_user": True} if answer is None else {"organizer": {"name": "Ada", "email": "ada@example.com"}}
    return event(title, start, minutes, response=answer, **mine)


def test_next_is_the_settled_one_and_what_is_open_before_it_is_named_as_such() -> None:
    found = [
        answered("Refused", "2026-10-26T10:20", "declined"),
        answered("Asked", "2026-10-26T10:30", "pending"),
        answered("Perhaps", "2026-10-26T10:40", "tentative"),
        answered("Agreed", "2026-10-26T11:00", "accepted"),
        answered("Asked later", "2026-10-26T15:00", "pending"),
    ]
    agenda = read_agenda(FakeCalendar(*found), FakeBindings(), NOW)
    assert agenda.next is not None
    assert agenda.asked is not None
    assert (agenda.next.title, agenda.asked.title, agenda.unanswered) == ("Agreed", "Asked", 2)
    shown = status_item(agenda)
    assert shown is not None
    assert shown.text == "Not answered: Asked"
    without = read_agenda(FakeCalendar(*found[2:]), FakeBindings(), NOW)
    assert without.asked is not None
    assert without.asked.title == "Perhaps"
    maybe = status_item(without)
    assert maybe is not None
    assert maybe.text == "Maybe: Perhaps"
    settled = read_agenda(FakeCalendar(*found[3:]), FakeBindings(), NOW)
    assert settled.asked is None, "one after the next settled meeting waits"
    assert settled.unanswered == 1


def test_you_are_never_in_a_meeting_you_did_not_answer() -> None:
    running = [answered("Asked", "2026-10-26T10:00", "pending"), answered("Perhaps", "2026-10-26T10:00", "tentative")]
    agenda = read_agenda(FakeCalendar(*running), FakeBindings(), NOW)
    assert agenda.current is not None
    assert agenda.current.title == "Perhaps"
    both = read_agenda(
        FakeCalendar(*running, answered("Agreed", "2026-10-26T09:45", "accepted", 60)), FakeBindings(), NOW
    )
    assert both.current is not None
    assert both.current.title == "Agreed", "the accepted one, though the other began later"
