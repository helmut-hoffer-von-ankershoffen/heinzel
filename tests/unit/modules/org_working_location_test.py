"""Working locations and event colors: the contract fields, the edit capability and the edit operation."""

import json
from datetime import date
from pathlib import Path

import pytest

from heinzel import Config, Event, HeinzelError, Kernel, Module, ModuleRecord, Settings, WorkingLocation
from heinzel.kernel import CapabilityView, Origin
from heinzel.modules.org import calendar_working_location
from heinzel.modules.org._agenda import CalendarWeek, has_locations, location_editable
from heinzel.modules.org._meeting_beside import editable as beside

pytestmark = pytest.mark.unit

FIXTURE = Path(__file__).parents[2] / "fixtures" / "calendar" / "working-location-week.json"


class Plain:
    """A calendar connector that writes but doesn't declare the working-location edit."""

    def events(self, window: object) -> list[Event]:
        return []

    def free_busy(self, people: str, window: object) -> list[object]:
        return []

    def create_event(self, event: object) -> Event: ...

    def update_event(self, event: str, change: object) -> Event: ...

    def cancel_event(self, event: str, notify: bool) -> object: ...

    def respond(self, event: str, response: str) -> Event: ...


class Editing(Plain):
    """A calendar connector that declares it: it defines `set_working_location`."""

    def __init__(self) -> None:
        self.set: list[tuple[date, WorkingLocation]] = []

    def set_working_location(self, day: date, location: WorkingLocation) -> Event:
        self.set.append((day, location))
        return Event(
            id="wl",
            title=location.label or "Home",
            start=f"{day}T00:00:00+00:00",
            end=f"{day}T23:59:59+00:00",
            all_day=True,
            kind="working_location",
            working_location=location,
        )


class Declining(Editing):
    """Defines it but lists it in `unsupported` (ADR 0159)."""

    unsupported = ("set_working_location",)


def view(adapter: type, modes: set[str]) -> CapabilityView:
    module = Module("fixture", "fixture")
    module.provides("calendar", modes=modes, name="fixture", hosts=["fixture.invalid"])(adapter)
    record = ModuleRecord(
        qualname="fixture", module=module, origin=Origin(distribution="f", version="1", builtin=False)
    )
    kernel = Kernel(Settings(), [record], config=Config(files=(), data={"capabilities": {"calendar": "fixture"}}))
    return kernel.resolve(CapabilityView)


@pytest.mark.parametrize(
    ("adapter", "modes", "editable"),
    [
        (Editing, {"read", "write"}, True),
        (Plain, {"read", "write"}, False),
        (Declining, {"read", "write"}, False),
        (Editing, {"read"}, False),
    ],
)
def test_only_a_writing_connector_that_declares_the_edit_is_editable(adapter: type, modes: set[str], editable: bool):
    found = view(adapter, modes)
    assert location_editable(found, "fixture") is editable
    assert location_editable(found, "other") is False
    assert location_editable(found, None) is False


@pytest.mark.parametrize(
    ("answer", "editable"), [(None, True), (True, True), (False, False), (HeinzelError("Google is away"), True)]
)
def test_an_account_that_cannot_have_a_place_is_never_offered_one(answer: object, editable: bool) -> None:
    """A private Google account has none, and the person was offered to set one and then refused (bead ubtxg)."""

    class Asked(Editing):
        def has_working_locations(self) -> object:
            if isinstance(answer, HeinzelError):
                raise answer
            return answer

    calendar = Editing() if answer is None else Asked()
    week = CalendarWeek(
        since="2026-11-16T00:00:00Z",
        until="2026-11-23T00:00:00Z",
        adapter="fixture",
        has_working_locations=has_locations(calendar),
    )
    assert beside(week, view(type(calendar), {"read", "write"})).working_location_editable is editable


def test_the_week_says_not_editable_by_default() -> None:
    week = CalendarWeek(since="2026-11-16T00:00:00Z", until="2026-11-23T00:00:00Z")
    assert week.working_location_editable is False


@pytest.mark.parametrize(
    ("kind", "label", "expected"),
    [
        ("home", None, WorkingLocation(type="home")),
        ("home", "ignored", WorkingLocation(type="home")),
        ("office", "Berlin-Germany (Office)", WorkingLocation(type="office", label="Berlin-Germany (Office)")),
        ("office", None, WorkingLocation(type="office")),
        ("custom", " City\nlibrary ", WorkingLocation(type="custom", label="City library")),
    ],
)
def test_the_operation_hands_the_connector_one_location_for_the_day(kind, label, expected) -> None:
    calendar = Editing()
    found = calendar_working_location(calendar, date(2026, 11, 17), kind, label)  # type: ignore[arg-type]
    assert calendar.set == [(date(2026, 11, 17), expected)]
    assert found.kind == "working_location"
    assert found.working_location == expected


def test_a_custom_place_needs_a_name() -> None:
    calendar = Editing()
    with pytest.raises(HeinzelError, match="Name the place"):
        calendar_working_location(calendar, date(2026, 11, 17), "custom", "  ")  # type: ignore[arg-type]
    assert calendar.set == []


def test_the_shared_fixture_holds_every_location_type_and_both_color_cases() -> None:
    week = CalendarWeek.model_validate(json.loads(FIXTURE.read_text())["week"])
    places = {e.working_location.type for e in week.events if e.working_location is not None}
    assert places == {"home", "office", "custom"}
    assert {e.color for e in week.events if e.kind == "default"} == {"#33b679", "#7a1fa2", None}
    assert week.working_location_editable is True


def test_a_read_only_calendar_is_no_doctor_finding_for_the_edit(make_kernel) -> None:
    module = Module("fixture", "fixture")
    module.provides("calendar", modes={"read"}, name="fixture", hosts=["fixture.invalid"])(Plain)
    config = Config(files=(), data={"capabilities": {"calendar": "fixture"}})
    kernel = make_kernel(builtins=True, config=config, fixture=module)
    rows = [use for use in kernel.resolve(CapabilityView).matrix() if "calendar-working-location" in use.requester]
    assert all(use.optional or use.problem is None for use in rows)
