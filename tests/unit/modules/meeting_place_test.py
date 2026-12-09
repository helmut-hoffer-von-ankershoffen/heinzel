"""The one line that says where a meeting is, as the Mac's notices, its menu bar and the web's Next show it."""

from datetime import UTC, datetime, timedelta

import pytest

from heinzel.services.core._attention import coming, plan
from heinzel.services.core._meeting_place import PLACE_LIMIT, meeting_place, near_places, place_line
from heinzel.spec._calendar import Event, WorkingLocation
from heinzel.spec._contacts import Participant

pytestmark = pytest.mark.unit

TWO_ROOMS = "Lisbon-5-5.10 Room-X (7) [ZOOM Room], Porto-2-2.04 Room-Y (9) [ZOOM Room]"
NOON = datetime(2026, 12, 9, 11, 0, tzinfo=UTC)


def meeting(location: str | None, video: str | None = None, *, start: int = 5) -> Event:
    return Event(
        id="m",
        title="Planning",
        start=NOON + timedelta(minutes=start),
        end=NOON + timedelta(minutes=start + 30),
        location=location,
        conference_url=video,
        attendees=[Participant(email="me@example.com"), Participant(email="other@example.com")],
        response="accepted",
    )


def working(label: str) -> Event:
    return Event(
        id="w",
        title=label,
        start=NOON - timedelta(hours=11),
        end=NOON + timedelta(hours=13),
        kind="working_location",
        working_location=WorkingLocation(type="office", label=label),
    )


def test_two_rooms_show_the_first_tidied_and_count_the_other() -> None:
    assert place_line(TWO_ROOMS) == "Lisbon-5-5.10 Room-X +1"


def test_two_rooms_prefer_the_one_in_the_days_working_location() -> None:
    assert place_line(TWO_ROOMS, near=["Porto office"]) == "Porto-2-2.04 Room-Y +1"


def test_a_room_code_matches_the_city_it_starts() -> None:
    rooms = "WAR-3 Room-Z (4) [ZOOM Room], BER-1 Room-Q (6) [ZOOM Room], LIS-2 Room-P (8) [ZOOM Room]"
    assert place_line(rooms, near=["Berlin"]) == "BER-1 Room-Q +2"


def test_the_working_location_wins_over_the_home_city() -> None:
    event = meeting(TWO_ROOMS)
    near = near_places([working("Porto office"), event], event.start, "Europe/Lisbon")
    assert near == ["Porto office", "Lisbon"]
    assert meeting_place(event, near) == "Porto-2-2.04 Room-Y +1"


def test_without_a_working_location_the_home_zones_city_places_the_room() -> None:
    event = meeting(TWO_ROOMS)
    assert meeting_place(event, near_places([event], event.start, "Europe/Porto")) == "Porto-2-2.04 Room-Y +1"


def test_a_single_room_loses_its_tag_and_capacity() -> None:
    assert place_line("Lisbon-5-5.10 Room-X (7) [ZOOM Room]") == "Lisbon-5-5.10 Room-X"


@pytest.mark.parametrize(
    ("video", "shown"),
    [
        ("https://example.zoom.us/j/123", "Zoom"),
        ("https://meet.google.com/abc-defg-hij", "Meet"),
        ("https://teams.microsoft.com/l/meetup-join/x", "Teams"),
        ("https://video.example.com/room", "Video call"),
    ],
)
def test_online_only_names_the_service(video: str, shown: str) -> None:
    assert place_line(None, video) == shown
    assert place_line("", video) == shown


def test_a_location_that_is_a_link_names_its_service() -> None:
    assert place_line("https://example.zoom.us/j/123", None) == "Zoom"


def test_a_room_wins_over_the_video_link() -> None:
    assert place_line("Room-X (7) [ZOOM Room]", "https://example.zoom.us/j/1") == "Room-X"


def test_a_plain_address_stays_whole() -> None:
    address = "Example Street 1, 12345 Sample Town, Country"
    assert place_line(address) == address


def test_no_location_and_no_link_is_none() -> None:
    assert place_line(None) is None
    assert place_line("   ") is None


def test_a_very_long_location_is_cut_with_an_ellipsis() -> None:
    line = place_line("Hall " + "very long name " * 20)
    assert line is not None
    assert len(line) == PLACE_LIMIT
    assert line.endswith("…")


def test_the_countdown_and_the_menu_bar_carry_the_same_line() -> None:
    event = meeting(TWO_ROOMS, "https://example.zoom.us/j/1")
    events = [working("Porto office"), event]
    item = plan(events, NOON, home="Europe/Lisbon")
    assert item is not None
    assert item.next is not None
    assert item.next.where == "Porto-2-2.04 Room-Y +1"
    assert item.next.place == TWO_ROOMS  # the full text, for the tooltip
    upcoming = coming(events, NOON, "Europe/Lisbon")
    assert upcoming is not None
    assert upcoming.where == item.next.where


def test_a_place_no_room_names_gives_way_to_the_next_one() -> None:
    assert place_line(TWO_ROOMS, near=["Remote office", "Porto"]) == "Porto-2-2.04 Room-Y +1"
    assert place_line(TWO_ROOMS, near=["Madrid", "Oslo"]) == "Lisbon-5-5.10 Room-X +1"
