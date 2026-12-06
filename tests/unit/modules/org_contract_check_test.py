"""`hz org calendar-contract`: what a connector fills of contract 2, and what it gets wrong."""

from datetime import UTC, datetime, timedelta

import pytest

from heinzel import CALENDAR_CONTRACT, Event
from heinzel.modules.org._contract_check import check_events, contract_status, render_contract

pytestmark = pytest.mark.unit

START = datetime(2026, 12, 7, 14, 0, tzinfo=UTC)


def event(id_: str = "a", **more: object) -> Event:
    return Event.model_validate({"id": id_, "title": id_, "start": START, "end": START + timedelta(hours=1)} | more)


FULL = event(
    "full",
    location="Main street 1",
    rooms=["Spree"],
    description="Notes.",
    organizer={"name": "Mira", "email": "mira@example.com"},
    attendees=[{"name": "Mira", "email": "mira@example.com", "response": "accepted"}],
    response="accepted",
    url="https://calendar.example.com/e",
    conference_url="https://meet.example.com/x",
)


def test_a_full_event_fills_every_field_and_has_no_problem() -> None:
    report = check_events([FULL])
    assert report.contract == CALENDAR_CONTRACT
    assert report.events == 1
    assert {name: count for name, count in report.filled.items() if count} == {
        "location": 1,
        "rooms": 1,
        "description": 1,
        "organizer": 1,
        "attendees": 1,
        "attendee answers": 1,
        "response": 1,
        "conference_url": 1,
        "url": 1,
    }
    assert report.problems == []
    assert contract_status(report) == 0


def test_a_minimal_event_fills_nothing_and_is_fine() -> None:
    report = check_events([event()])
    assert sum(report.filled.values()) == 0
    assert (report.problems, report.withheld, contract_status(report)) == ([], {}, 0)


def test_a_private_event_counts_what_it_withholds() -> None:
    private = event("p", private=True, description="secret", withheld=["attendees"])
    report = check_events([private, FULL])
    assert report.withheld == {"attendees": 1, "description": 1}
    assert report.filled["private"] == 1
    assert report.problems == []


def test_a_broken_event_list_is_reported_and_fails() -> None:
    html = event("html", description="<p>Hello</p>")
    room_guest = event("room", rooms=["Spree"], attendees=[{"name": "Spree"}])
    broken = event("broken").model_copy(
        update={"url": "http://x.example.com", "description": "y", "private": True, "response": "maybe"}
    )
    report = check_events([html, room_guest, broken])
    text = "\n".join(report.problems)
    for expected in ("HTML tags", "also an attendee", "not an https link", "private event has a description", "maybe"):
        assert expected in text
    assert contract_status(report) == 1


def test_the_report_renders_as_a_table() -> None:
    table = render_contract(check_events([FULL]).model_copy(update={"adapter": "diary"}))
    assert "diary" in str(table.title)
    assert table.row_count >= 10
