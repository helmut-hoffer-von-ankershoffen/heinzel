"""The situation table of the meeting display: which acts are offered, in which order, and which one is filled.

`ROWS` is the table of the design (owner, 2026-12-22), one line per situation and kind of meeting; everything that
draws the row (the Mac pop-up, the menu bar, the web cards, the iPhone) draws exactly this.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from heinzel.services.core._attention import Given, Object, State, anchor_of, for_apps, plan, stage
from heinzel.services.core._attention_alerts import alerts
from heinzel.services.core._meeting_place import is_somewhere
from heinzel.spec._calendar import Event
from heinzel.spec._contacts import Participant

pytestmark = pytest.mark.unit

START = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)
ME = Participant(email="me@example.com")
OTHER = Participant(email="other@example.com", name="Ada Example")
LINK = "https://meet.example.com/x"
ROOM = "Room Linde (7) [Video Room]"
STREET = "1 Example Street, Exampleton"
TITLES = {"now": "Roadmap sync", "next": "Supplier review", "block": "Write the report"}
FIXTURE = Path(__file__).parents[3] / "apple/tests/fixtures/attention-situations.json"


def at(minutes: float) -> datetime:
    return START + timedelta(minutes=minutes)


def meeting(name: str, start: float, end: float, answer: str | None = "accepted", **fields: object) -> Event:
    """A meeting someone else organises; `answer` None makes it a block of one's own without guests."""
    base = Event(
        id=name,
        title=TITLES.get(name, name),
        start=at(start),
        end=at(end),
        organizer=OTHER if answer else ME,
        organized_by_user=answer is None,
        attendees=[ME, OTHER] if answer else [],
        response=answer,  # type: ignore[arg-type]
    )
    return base.model_copy(update=fields)


def shown(item: Object | None) -> tuple[list[str], list[str]]:
    """The row in words, `*` on the filled button and `-` on a quiet note; then what is behind More."""
    assert item is not None

    def word(choice) -> str:
        return ("*" if choice.primary else "") + ("" if choice.enabled else "-") + choice.word

    return (
        [word(choice) for choice in item.choices if not choice.more],
        [word(choice) for choice in item.choices if choice.more],
    )


NOW = meeting("now", -60, 0)
LINKED: dict[str, Any] = {"conference_url": LINK}
ROOMED: dict[str, Any] = {"location": ROOM}
BOTH: dict[str, Any] = {**LINKED, **ROOMED}
FREE_MORE = ["decline", "mute", "hide"]
IN_MORE = ["late", "break_late", "ended", "decline", "mute", "hide"]
BREAK_MORE = ["late", "ended", "decline", "mute", "hide"]
UNANSWERED = ["*accept", "maybe", "decline_invitation"]

ROWS: dict[str, tuple[list[Event], float, str | None, str, list[str], list[str]]] = {
    # situation: events, minute, what the person did before, mode, first click, behind More
    "free-link": ([meeting("next", 0, 30, **LINKED)], -8, None, "free", ["*join", "onmyway", "late"], FREE_MORE),
    "free-room": ([meeting("next", 0, 30, **ROOMED)], -8, None, "free", ["-no_link", "*onmyway", "late"], FREE_MORE),
    "free-room-and-link": ([meeting("next", 0, 30, **BOTH)], -8, None, "free", ["join", "*onmyway", "late"], FREE_MORE),
    "free-nothing-known": ([meeting("next", 0, 30)], -8, None, "free", ["-no_link", "*onmyway", "late"], FREE_MORE),
    "in-meeting-next-after": (
        [NOW, meeting("next", 0, 30, **LINKED)],
        -4,
        None,
        "meet-follow",
        ["*join", "onmyway", "stay"],
        IN_MORE,
    ),
    "in-meeting-next-in-15-minutes": (
        [NOW, meeting("next", 15, 30, **BOTH)],
        -4,
        None,
        "meet-follow",
        ["join", "*onmyway", "break", "stay"],
        BREAK_MORE,
    ),
    "in-meeting-next-overlaps": (
        [meeting("now", -60, 20), meeting("next", 0, 30, **BOTH)],
        -4,
        None,
        "meet-follow",
        ["join", "*onmyway", "stay_here"],
        ["stay", *IN_MORE],
    ),
    "in-meeting-nothing-after": ([NOW], -4, None, "meet-none", ["*ended", "extend"], ["mute", "hide"]),
    "in-meeting-next-in-16-minutes": (
        [NOW, meeting("next", 16, 30, **LINKED)],
        -4,
        None,
        "meet-none",
        ["*ended", "extend"],
        ["mute", "hide"],
    ),
    "between-two-meetings": (
        [NOW, meeting("next", 14, 30, **LINKED)],
        1,
        None,
        "free",
        ["*join", "onmyway", "late"],
        FREE_MORE,
    ),
    "ended-early": (
        [NOW, meeting("next", 0, 30, **LINKED)],
        -4,
        "free",
        "free",
        ["*join", "onmyway", "late"],
        FREE_MORE,
    ),
    "next-has-started": ([meeting("next", 0, 30, **BOTH)], 3, None, "free", ["join", "*onmyway", "late"], FREE_MORE),
    "on-my-way-link": (
        [meeting("next", 0, 30, **LINKED)],
        -4,
        "going",
        "going",
        ["*join", "late", "arrived"],
        ["tell", "back", "hide"],
    ),
    "on-my-way-room": (
        [meeting("next", 0, 30, **BOTH)],
        -4,
        "going",
        "going",
        ["join", "late", "*arrived"],
        ["tell", "back", "hide"],
    ),
    "on-my-way-address": (
        [meeting("next", 0, 30, location=STREET)],
        -4,
        "going",
        "going",
        ["-no_link", "*directions", "late", "arrived"],
        ["tell", "back", "hide"],
    ),
    "maybe": (
        [meeting("next", 0, 30, "tentative", **LINKED)],
        -4,
        None,
        "free",
        ["*join", "onmyway", "accept", "decline_invitation"],
        ["late", "hide"],
    ),
    "unanswered": (
        [meeting("next", 0, 30, "pending", **LINKED)],
        -4,
        None,
        "free",
        UNANSWERED,
        ["accept_join", "accept_onmyway", "hide"],
    ),
    "unanswered-after-the-running-one": (
        [NOW, meeting("next", 0, 30, "pending", **LINKED)],
        -4,
        None,
        "meet-none",
        ["*ended", "extend"],
        ["mute", "hide"],
    ),
    "own-block": ([meeting("block", 0, 30, None)], -4, None, "free", ["-no_link", "*start"], ["hide"]),
    "own-block-link": ([meeting("block", 0, 30, None, **LINKED)], -4, None, "free", ["*join", "start"], ["hide"]),
    "own-block-address": (
        [meeting("block", 0, 30, None, location=STREET)],
        -4,
        None,
        "free",
        ["-no_link", "*onmyway"],
        ["hide"],
    ),
}


def situation(name: str) -> Object | None:
    events, minute, did, _, _, _ = ROWS[name]
    held = None
    if did is not None:
        first = plan(events, at(minute))
        assert first is not None
        held = State(id=first.id, mode=did)  # type: ignore[arg-type]
    return plan(events, at(minute), held)


@pytest.mark.parametrize("name", ROWS)
def test_each_situation_offers_its_row(name: str) -> None:
    item = situation(name)
    assert item is not None
    _, _, _, mode, row, more = ROWS[name]
    assert (item.mode, *shown(item)) == (mode, row, more)
    assert sum(choice.primary for choice in item.choices) == 1, "one filled button, the rest calm"
    assert not any(choice.primary and (choice.more or not choice.enabled) for choice in item.choices)


def test_the_apps_draw_the_situations_hz_serves() -> None:
    """The Swift probe draws these objects, as the routes serve them."""
    served = {name: for_apps(item).model_dump(mode="json") for name in ROWS if (item := situation(name)) is not None}
    assert json.loads(FIXTURE.read_text(encoding="utf-8")) == served


@pytest.mark.parametrize("organised", [True, False])
@pytest.mark.parametrize("place", [None, ROOM, STREET, LINK, "Room Linde"])
def test_join_and_on_my_way_never_go_missing(organised: bool, place: str | None) -> None:
    event = meeting("next", 0, 30, location=place, organized_by_user=organised, **LINKED)
    for events in ([event], [NOW, event]):
        item = plan(events, at(-4))
        assert item is not None
        assert {"join", "onmyway"} <= {choice.act for choice in item.choices if not choice.more}


@pytest.mark.parametrize("gap", [1, 5, 8, 15])
def test_in_a_gap_the_clock_runs_to_the_end_then_to_the_start_and_nobody_is_late(gap: int) -> None:
    events = [NOW, meeting("next", gap, gap + 30, **LINKED)]
    for second in range(-600, gap * 60, 30):
        now = START + timedelta(seconds=second)
        item = plan(events, now)
        assert item is not None, second
        assert (item.mode, item.target) == (
            ("meet-follow", int(START.timestamp())) if second < 0 else ("free", int(at(gap).timestamp()))
        ), second
        assert item.target >= now.timestamp(), "never overdue"
        assert stage(item, now) < 5
        early = [alert.body for alert in alerts(item) if alert.due < at(gap).timestamp()]
        assert not [body for body in early if "late" in body or "over time" in body]
    late = plan(events, at(gap + 2))
    assert late is not None
    assert (late.mode, stage(late, at(gap + 2))) == ("free", 5), "after its start, late as always"


def test_the_end_before_a_gap_says_when_the_next_one_starts() -> None:
    item = plan([NOW, meeting("next", 10, 40)], at(-4))
    assert item is not None
    assert [(alert.offset, alert.body) for alert in alerts(item)] == [
        (-5, "5 minutes left. Decide, and who does what. Supplier review is next."),
        (-2, "2 minutes. Wrap up, then Supplier review."),
        (-1, "One minute, then Supplier review."),
        (0, "Time is up. Supplier review in 10 minutes."),
    ]


@pytest.mark.parametrize("second_copy", [{}, {"organizer": ME}])
def test_declined_shows_nowhere_and_leaves_the_meeting_beside_it(second_copy: dict[str, Any]) -> None:
    declined = meeting("next", 0, 30, "declined", **second_copy)
    assert plan([declined], at(-4)) is None
    beside = plan([declined, meeting("other", 0, 30)], at(-4))
    assert beside is not None
    assert (beside.next and beside.next.title, beside.also) == ("other", None)


def test_unanswered_is_small_and_silent_until_five_minutes_after_the_start() -> None:
    events = [meeting("next", 0, 30, "pending")]
    for minute in (-10, -5, -1, 0, 4):
        item = plan(events, at(minute))
        assert item is not None
        assert (item.level, item.quiet, alerts(item), item.organizer) == ("silent", True, [], "Ada Example")
        assert item.done is None, "nobody missed what was never settled"
    assert plan(events, at(5)) is None
    assert plan(events, at(25)) is None, "nor does its end call: you may not be in it"


def test_maybe_steps_softly_once_at_the_start_and_is_never_missed() -> None:
    events = [meeting("next", 0, 30, "tentative")]
    item = plan(events, at(-10))
    assert item is not None
    assert (item.level, [(a.offset, a.sound, a.body) for a in alerts(item)]) == (
        "soft",
        [(0, "tap", "Supplier review starts now. You said maybe.")],
    )
    assert plan(events, at(5)) is None


def test_of_two_at_the_same_time_the_accepted_one_leads_and_the_other_is_one_line() -> None:
    events = [
        meeting("a-pending", 0, 30, "pending"),
        meeting("b-maybe", 0, 30, "tentative", **LINKED),
        meeting("c-accepted", 0, 30),
    ]
    for before in ([], [NOW]):
        item = plan([*before, *events], at(-4))
        assert item is not None
        assert item.next is not None
        assert item.also is not None
        assert (item.next.title, item.also.title, item.also.join) == ("c-accepted", "b-maybe", LINK)
        assert item.level == "full"


def test_an_unanswered_one_never_takes_the_place_of_a_meeting_that_counts() -> None:
    events = [meeting("asked", -3, 30, "pending"), meeting("next", 0, 30)]
    for minute in (-10, -4, -1, 1):
        item = plan(events, at(minute))
        assert item is not None
        assert item.next is not None
        assert item.next.title == "Supplier review", minute


def test_an_answer_given_here_counts_before_the_calendar_says_so() -> None:
    event = meeting("next", 0, 30, "pending")
    first = plan([event], at(-4), provider="example")
    assert first is not None
    about = anchor_of(event, "example")

    def answered(answer: Any, **sent: Any) -> Object | None:
        held = {about: Given(answer=answer, was="pending", **sent)}
        return plan([event], at(-4), provider="example", answers=held)

    accepted = answered("accepted")
    assert accepted is not None
    assert (accepted.id, accepted.level, accepted.answer) == (first.id, "full", "accepted")
    assert answered("declined") is None
    waiting = answered("declined", sending=True, before=Given(answer="accepted", was="pending"))
    assert waiting is not None
    assert waiting.answer == "accepted", "one on its way does not count yet; the one before it still does"


@pytest.mark.parametrize(
    ("fields", "somewhere"),
    [
        ({"rooms": ["Linde"]}, True),
        ({"location": "Room Linde"}, True),
        ({"location": STREET}, True),
        ({"location": "meet.example.com/x"}, False),
        ({"location": LINK}, False),
        ({"location": "https://zoom.us/j/1"}, False),
        ({}, False),
    ],
)
def test_a_room_or_an_address_is_somewhere_and_a_link_is_not(fields: dict[str, Any], somewhere: bool) -> None:
    assert is_somewhere(meeting("next", 0, 30, **fields)) is somewhere
