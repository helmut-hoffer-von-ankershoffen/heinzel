"""Calendar contract 2 is additions only: old connectors and old hz both keep working (ADR 0028)."""

from typing import Literal

import pytest
from pydantic import BaseModel, Field, ValidationError

import heinzel
from heinzel import CALENDAR_CONTRACT, CalendarWeb, Event, HttpsUrl, Invitee, Participant, WorkingLocation, is_https_url

pytestmark = pytest.mark.unit

START, END = "2026-12-07T14:00:00+00:00", "2026-12-07T15:00:00+00:00"
V1 = {
    "id": "e1",
    "title": "Planning",
    "start": START,
    "end": END,
    "attendees": [{"name": "Mira", "email": "mira@example.com"}],
    "organizer": {"name": "Mira", "email": "mira@example.com"},
    "location": "Room 1",
    "response": "accepted",
    "url": "https://calendar.example.com/e1",
    "conference_url": "https://meet.example.com/x",
}
V2 = V1 | {
    "attendees": [{"name": "Mira", "email": "mira@example.com", "response": "declined", "optional": True}],
    "rooms": ["Spree"],
    "description": "Bring the numbers.",
    "private": False,
    "withheld": ["attendees"],
}


class Version1Event(BaseModel):
    """A frozen copy of `Event` as hz 0.9.72 had it: what an old hz does with a version 2 connector's payload."""

    id: str
    title: str
    start: str
    end: str
    all_day: bool = False
    organizer: Participant | None = None
    attendees: list[Participant] = Field(default_factory=list[Participant])
    status: str = "confirmed"
    conference_id: str | None = None
    conference_url: str | None = None
    url: str | None = None
    location: str | None = None
    response: Literal["accepted", "declined", "tentative", "pending"] | None = None
    organized_by_user: bool = False


def test_the_contract_is_version_two() -> None:
    assert CALENDAR_CONTRACT == 2
    assert heinzel.CALENDAR_CONTRACT == 2


def test_a_version_one_payload_validates_and_round_trips() -> None:
    event = Event.model_validate(V1)
    assert (event.rooms, event.description, event.private, event.withheld) == ([], None, False, [])
    assert event.attendees == [Invitee(name="Mira", email="mira@example.com")]
    assert event.attendees[0].response is None
    assert Event.model_validate(event.model_dump()) == event
    assert Event.model_validate_json(event.model_dump_json()) == event


def test_a_plain_participant_is_a_guest_with_no_known_answer() -> None:
    event = Event.model_validate(V1 | {"attendees": [Participant(name="Mira", email="m@example.com")]})
    assert event.attendees == [Invitee(name="Mira", email="m@example.com", response=None, optional=False)]


def test_a_version_two_payload_validates() -> None:
    event = Event.model_validate(V2)
    assert event.attendees[0].response == "declined"
    assert event.attendees[0].optional is True
    assert (event.rooms, event.description, event.withheld) == (["Spree"], "Bring the numbers.", ["attendees"])
    assert Event.model_validate(event.model_dump()) == event


def test_an_old_hz_accepts_a_version_two_connector() -> None:
    assert Version1Event.model_validate(V2).title == "Planning"  # unknown keys are ignored, none is forbidden


def test_a_private_event_drops_its_notes_and_says_so() -> None:
    event = Event.model_validate(V2 | {"private": True})
    assert event.description is None
    assert event.withheld == ["attendees", "description"]
    assert Event.model_validate(event.model_dump()).withheld == ["attendees", "description"]  # once, not twice
    long = Event.model_validate(V2 | {"private": True, "description": "x" * 5000})
    assert long.description is None


def test_notes_are_bounded_and_only_https_links_stay() -> None:
    assert Event.model_validate(V2 | {"description": "x" * 2000}).description == "x" * 2000
    with pytest.raises(ValidationError):
        Event.model_validate(V2 | {"description": "x" * 2001})
    with pytest.raises(ValidationError):
        Event.model_validate(V2 | {"rooms": [f"room {n}" for n in range(9)]})
    event = Event.model_validate(
        V2 | {"url": "http://calendar.example.com/e1", "conference_url": "javascript:alert(1)"}
    )
    assert (event.url, event.conference_url) == (None, None)
    event = Event.model_validate(V2 | {"url": "https://user:pw@calendar.example.com/e1"})
    assert event.url is None


def test_the_calendar_web_address_is_a_label_a_week_and_days() -> None:
    web = CalendarWeb.model_validate(
        {
            "label": "Google Calendar",
            "week": "https://c.example.com/w",
            "days": {"2026-12-07": "https://c.example.com/d"},
        }
    )
    assert [str(day) for day in web.days] == ["2026-12-07"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({"type": "home"}, WorkingLocation(type="home")),
        ({"type": "home", "label": "My flat"}, WorkingLocation(type="home", label=None)),
        (
            {"type": "office", "label": "Berlin-Germany (Office)"},
            WorkingLocation(type="office", label="Berlin-Germany (Office)"),
        ),
        ({"type": "office"}, WorkingLocation(type="office", label=None)),
        ({"type": "custom", "label": " Cafe\n\tcorner "}, WorkingLocation(type="custom", label="Cafe corner")),
    ],
)
def test_a_working_location_is_home_office_or_a_named_place(raw: dict[str, str], expected: WorkingLocation) -> None:
    event = Event.model_validate(V1 | {"kind": "working_location", "working_location": raw})
    assert event.working_location == expected
    assert Event.model_validate_json(event.model_dump_json()) == event


@pytest.mark.parametrize("raw", [{"type": "custom"}, {"type": "custom", "label": "   "}, {"type": "garden"}])
def test_a_custom_place_needs_a_name_and_the_type_is_closed(raw: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        WorkingLocation.model_validate(raw)


def test_a_long_label_is_cut_to_one_short_line() -> None:
    assert WorkingLocation(type="custom", label="x" * 500).label == "x" * 100


@pytest.mark.parametrize(
    ("color", "expected"),
    [
        ("#33B679", "#33b679"),
        ("#abc", "#aabbcc"),
        (" #039be5 ", "#039be5"),
        ("red", None),
        ("#12345g", None),
        (7, None),
    ],
)
def test_a_color_is_lower_case_hex_or_none(color: object, expected: str | None) -> None:
    assert Event.model_validate(V1 | {"color": color, "color_label": "Sage"}).color == expected


def test_an_older_payload_has_no_location_and_no_color() -> None:
    event = Event.model_validate(V2)
    assert (event.working_location, event.color, event.color_label) == (None, None, None)
    assert "working_location" not in Version1Event.model_fields


@pytest.mark.parametrize(
    ("link", "ok"),
    [
        ("https://meet.example.com/abc", True),
        ("https://meet.example.com:8443/x", True),
        ("http://meet.example.com/abc", False),
        ("https://user:pw@meet.example.com/", False),
        ("https://meet.example.com:99999/", False),
        ("https:///nohost", False),
        ("https://meet.example.com/a b", False),
    ],
)
def test_the_public_https_check_and_type_agree_with_the_event(link: str, ok: bool) -> None:
    class Card(BaseModel):
        link: HttpsUrl

    assert is_https_url(link) is ok
    assert (Event.model_validate(V1 | {"url": link}).url == link) is ok
    if ok:
        assert Card(link=link).link == link
    else:
        with pytest.raises(ValidationError):
            Card(link=link)


def test_the_contract_names_are_public() -> None:
    for name in ("EventKind", "Withheld", "MAX_ROOMS", "MAX_NOTES", "MAX_PLACE", "WorkingLocation", "HttpsUrl"):
        assert name in heinzel.__all__
    assert (heinzel.MAX_ROOMS, heinzel.MAX_NOTES) == (8, 2000)


def test_any_sequence_of_participants_becomes_guests() -> None:
    event = Event.model_validate(V1 | {"attendees": (Participant(name="Tom"), Invitee(name="Mira", optional=True))})
    assert event.attendees == [Invitee(name="Tom"), Invitee(name="Mira", optional=True)]
