"""The meeting cards of `GET /api/org/meetings`: each shared fixture is the answer for its inputs (ADR 0028)."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from heinzel import Event, Invitee
from heinzel.modules.org._agenda import Agenda, CalendarWeek
from heinzel.modules.org._meetings import MeetingCards, guest_groups, read_meetings
from heinzel.services.core._attention import Object, State, plan
from heinzel.services.core._meeting_names import end_key

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).parents[2] / "fixtures" / "meetings"
NAMES = sorted(path.stem for path in FIXTURES.glob("*.json"))
NOW = datetime(2026, 12, 7, 14, 0, tzinfo=UTC)
OWNER = "me@example.com"


def run(name: str):
    case = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return read(case), case["expected"]


def read(case) -> MeetingCards:
    given = case["inputs"]
    attention = None if given["attention"] is None else Object.model_validate(given["attention"])
    return read_meetings(
        Agenda.model_validate(given["agenda"]),
        CalendarWeek.model_validate(given["week"]),
        attention,
        datetime.fromisoformat(given["now"]),
        given["owner_email"],
        known=[Event.model_validate(event) for event in given.get("known", [])],
    )


def test_the_fixtures_cover_every_case_of_the_design() -> None:
    assert NAMES == [
        "asked-before-next",
        "asked-same-title",
        "ended-extend",
        "ended-follow-up",
        "ended-old-read",
        "next",
        "nothing",
        "now-late-then-back-to-back",
        "now-on-time-then",
        "now-overlap",
        "old-connector",
        "private-event",
        "problem",
    ]


@pytest.mark.parametrize("name", NAMES)
def test_read_meetings_yields_exactly_the_fixture(name: str) -> None:
    cards, expected = run(name)
    assert cards.model_dump(mode="json") == expected


def test_the_fixtures_say_what_the_design_says() -> None:
    kinds = {name: run(name)[0] for name in NAMES}
    assert [kinds[n].first.kind for n in ("next", "now-on-time-then", "ended-extend")] == ["next", "now", "ended"]  # type: ignore[union-attr]
    late = kinds["now-late-then-back-to-back"]
    assert late.first.late  # type: ignore[union-attr]
    assert late.then.relation == "back_to_back"  # type: ignore[union-attr]
    assert "late" in late.first.can  # type: ignore[union-attr]
    assert kinds["now-overlap"].then.relation == "overlap"  # type: ignore[union-attr]
    assert not kinds["now-on-time-then"].first.late  # type: ignore[union-attr]
    follow = kinds["ended-follow-up"].first
    assert follow is not None
    assert (follow.kind, follow.can) == ("next", ["join", "onmyway", "late", "decline"]), "over: the next one counts"
    asked = kinds["asked-before-next"]
    assert asked.asked is not None
    assert (asked.asked.event.title, asked.first.event.title, asked.unanswered) == (  # type: ignore[union-attr]
        "Supplier review",
        "Quarterly planning",
        1,
    ), "named as not answered; the next one stays the settled one"
    assert [choice.act for choice in asked.asked.choices if not choice.more] == ["accept", "tentative", "decline"]
    assert kinds["nothing"].first is None
    assert kinds["problem"].problem
    assert kinds["problem"].fix
    assert kinds["old-connector"].first.guests.unknown == ["Mira Chen", "Tom Okafor"]  # type: ignore[union-attr]
    assert kinds["private-event"].first.event.withheld == ["description"]  # type: ignore[union-attr]
    assert kinds["private-event"].first.event.description is None  # type: ignore[union-attr]


def event(id_: str, start: datetime, end: datetime, **more: object) -> Event:
    other = [{"name": "Mira", "email": "mira@example.com", "response": "accepted"}]  # a block of one's own is no late
    return Event.model_validate(
        {"id": id_, "title": id_, "start": start, "end": end, "conference_url": "https://m.example.com/x"}
        | {"attendees": other}
        | more
    )


def cards_for(*events: Event, now: datetime, countdown: bool = True):
    meetings = list(events)
    running = [e for e in meetings if e.start <= now < e.end]
    coming = sorted((e for e in meetings if e.start > now), key=lambda e: e.start)
    current, following = running[-1] if running else None, coming[0] if coming else None
    agenda = Agenda(now=now, timezone="UTC", calendar="p", current=current, next=following)
    week = CalendarWeek(
        since=NOW - timedelta(days=1), until=NOW + timedelta(days=6), events=[e.model_dump() for e in meetings]
    )
    item = plan(meetings, now, provider="p") if countdown else None
    return read_meetings(agenda, week, item, now, OWNER)


@pytest.mark.parametrize(
    ("seconds", "late"),
    [(0, True), (59, True), (14 * 60 + 59, True), (15 * 60, False), (16 * 60, False)],
)
def test_late_means_started_under_fifteen_minutes_ago_and_join_still_offered(seconds: int, late: bool) -> None:
    started = NOW - timedelta(seconds=seconds)
    meeting = event("a", started, started + timedelta(hours=1))
    cards = cards_for(meeting, now=NOW)
    assert cards.first is not None
    assert cards.first.kind == "now"
    # The countdown stops offering join five minutes after the start: no longer "late", as the design says.
    assert cards.first.late == (late and "join" in cards.first.can)
    if seconds < 5 * 60:
        assert cards.first.late


@pytest.mark.parametrize(("gap", "relation"), [(-1, "overlap"), (0, "back_to_back"), (59, "back_to_back"), (60, None)])
def test_the_follow_up_is_back_to_back_within_a_minute_of_the_end(gap: int, relation: str | None) -> None:
    first = event("a", NOW - timedelta(minutes=30), NOW + timedelta(minutes=30))
    follow = event("b", first.end + timedelta(seconds=gap), first.end + timedelta(seconds=gap, minutes=30))
    assert cards_for(first, follow, now=NOW).then.relation == relation  # type: ignore[union-attr]


@pytest.mark.parametrize(("minutes", "shown"), [(9, True), (10, False), (11, False)])
def test_ended_shows_for_under_ten_minutes_while_the_countdown_offers_it(minutes: int, shown: bool) -> None:
    done = event("a", NOW - timedelta(hours=1, minutes=minutes), NOW - timedelta(minutes=minutes))
    cards = cards_for(done, now=NOW)
    assert (cards.first is not None and cards.first.kind == "ended") == shown


def test_without_the_countdown_nothing_is_late_and_nothing_is_offered() -> None:
    started = NOW - timedelta(minutes=3)
    cards = cards_for(event("a", started, started + timedelta(hours=1)), now=NOW, countdown=False)
    assert cards.first is not None
    assert (cards.first.late, cards.first.can, cards.countdown, cards.countdown_target) == (False, [], None, None)
    ended = cards_for(event("b", NOW - timedelta(hours=1), NOW - timedelta(minutes=2)), now=NOW, countdown=False)
    assert ended.first is None  # an ENDED card needs the countdown's offer


def test_then_is_the_next_one_before_the_end_of_tomorrow_only() -> None:
    first = event("a", NOW + timedelta(hours=1), NOW + timedelta(hours=2))
    far = event("c", NOW + timedelta(days=2, hours=1), NOW + timedelta(days=2, hours=2))
    assert cards_for(first, far, now=NOW).then is None
    near = event("b", NOW + timedelta(hours=3), NOW + timedelta(hours=4))
    assert cards_for(first, far, near, now=NOW).then.event.id == "b"  # type: ignore[union-attr]


def people(*rows: tuple[str, str, str | None]) -> list[dict[str, object]]:
    return [{"name": n, "email": e, "response": r} for n, e, r in rows]


def test_guests_by_answer_with_the_owner_first() -> None:
    meeting = event(
        "a",
        NOW,
        NOW + timedelta(hours=1),
        attendees=people(
            ("Mira", "mira@example.com", "accepted"),
            ("Me", OWNER.upper(), "accepted"),
            ("Lee", "lee@example.com", "tentative"),
            ("Sam", "sam@example.com", "pending"),
            ("Kim", "kim@example.com", "declined"),
            ("Mira again", "MIRA@example.com", None),
        ),
    )
    groups = guest_groups(meeting, OWNER)
    assert groups.model_dump() == {
        "accepted": ["You", "Mira"],
        "tentative": ["Lee"],
        "pending": ["Sam"],
        "declined": ["Kim"],
        "unknown": [],
        "you": 0,
    }


def test_guests_without_any_answer_are_listed_as_unknown() -> None:
    meeting = event(
        "a", NOW, NOW + timedelta(hours=1), attendees=people(("Mira", "mira@example.com", None), ("Tom", "", None))
    )
    groups = guest_groups(meeting, OWNER)
    assert (groups.unknown, groups.accepted, groups.you) == (["Mira", "Tom"], [], None)
    assert guest_groups(event("b", NOW, NOW + timedelta(hours=1)), OWNER).model_dump()["unknown"] == []


def test_the_owner_answer_comes_from_the_event_when_the_guest_entry_has_none() -> None:
    meeting = event(
        "a",
        NOW,
        NOW + timedelta(hours=1),
        response="tentative",
        attendees=people(("Me", OWNER, None), ("Mira", "mira@example.com", "accepted")),
    )
    groups = guest_groups(meeting, OWNER)
    assert (groups.tentative, groups.accepted, groups.you) == (["You"], ["Mira"], 0)


@pytest.mark.parametrize("kind", ["focus_time", "out_of_office", "working_location", "task", "birthday"])
def test_only_meetings_become_now_or_next_and_get_a_countdown_or_join(kind: str) -> None:
    other = event("x", NOW - timedelta(minutes=2), NOW + timedelta(hours=1), kind=kind)
    later = event("x2", NOW + timedelta(minutes=3), NOW + timedelta(hours=1), kind=kind)
    cards = cards_for(other, later, now=NOW)
    assert (cards.first, cards.then, cards.countdown) == (None, None, None)
    assert plan([other, later], NOW, provider="p") is None


@pytest.mark.parametrize("kind", ["default", "from_gmail"])
def test_default_and_mail_events_still_count_as_meetings(kind: str) -> None:
    cards = cards_for(event("a", NOW - timedelta(minutes=2), NOW + timedelta(hours=1), kind=kind), now=NOW)
    assert cards.first is not None
    assert cards.first.kind == "now"


def test_the_row_stands_on_the_card_it_is_about() -> None:
    running = event("a", NOW - timedelta(minutes=30), NOW + timedelta(minutes=5))
    follow = event("b", NOW + timedelta(minutes=10), NOW + timedelta(minutes=40))
    cards = cards_for(running, follow, now=NOW)
    assert cards.first is not None
    assert cards.then is not None
    assert [choice.act for choice in cards.first.choices] == ["ended", "extend"]
    assert [choice.act for choice in cards.then.choices] == ["join", "onmyway", "break", "late", "decline"]
    assert [choice.act for choice in cards.then.choices if choice.primary] == ["join"]


def test_on_the_way_no_card_says_late() -> None:
    begun = event("a", NOW - timedelta(minutes=3), NOW + timedelta(hours=1))
    first = plan([begun], NOW, provider="p")
    assert first is not None
    going = plan([begun], NOW, State(id=first.id, mode="going"), provider="p")
    agenda = Agenda(now=NOW, timezone="UTC", calendar="p", current=begun, next=None)
    cards = read_meetings(agenda, None, going, NOW, OWNER)
    assert cards.first is not None
    assert cards.countdown is not None
    assert (cards.first.late, cards.countdown.going) == (False, True)
    assert "arrived" in cards.first.can


def test_a_card_and_the_week_name_the_place_as_the_countdown_does() -> None:
    raw = "Room Linde (7) [Video Room]"
    cards = cards_for(event("a", NOW + timedelta(hours=1), NOW + timedelta(hours=2), location=raw), now=NOW)
    assert cards.first is not None
    assert (cards.first.where, cards.first.event.location) == ("Room Linde", raw)
    bare = cards_for(event("a", NOW + timedelta(hours=1), NOW + timedelta(hours=2)), now=NOW)
    assert bare.first is not None
    assert bare.first.where is None, "a link alone is no place"


@pytest.mark.parametrize("title", ["Quarterly planning \u00b7 as of 09:40", "Something else"])
def test_the_running_meeting_keeps_its_acts_whatever_the_countdown_calls_it(title: str) -> None:
    """Matched by its id: behind an old read's title stands when it was read."""
    case = json.loads((FIXTURES / "now-on-time-then.json").read_text(encoding="utf-8"))
    shown = [choice["act"] for choice in case["expected"]["first"]["choices"]]
    assert {"ended", "extend"} <= set(shown)
    case["inputs"]["attention"]["current"]["title"] = title
    assert [choice.act for choice in read(case).first.choices] == shown  # type: ignore[union-attr]


def test_of_two_meetings_with_one_title_only_the_counted_one_can_be_ended() -> None:
    case = json.loads((FIXTURES / "now-on-time-then.json").read_text(encoding="utf-8"))
    running = case["inputs"]["agenda"]["current"]
    double = {**running, "id": "its-double"}
    case["inputs"]["agenda"]["current"] = double
    assert read(case).first.event.id == running["id"]  # type: ignore[union-attr]  # the counted one is shown, with its acts
    week = case["inputs"]["week"]["events"]
    case["inputs"]["week"]["events"] = [event for event in week if event["id"] != running["id"]]
    assert not {"ended", "extend"} & {choice.act for choice in read(case).first.choices}  # type: ignore[union-attr]


def test_an_invitation_with_the_title_and_time_of_an_accepted_meeting_has_none_of_its_acts() -> None:
    """Sent anew: Decline on the one not answered would have declined the accepted one."""
    cards, _ = run("asked-same-title")
    assert cards.first is not None
    assert cards.asked is not None
    assert (cards.first.event.title, cards.first.event.start) == (cards.asked.event.title, cards.asked.event.start)
    assert "decline" in cards.first.can
    assert (cards.asked.can, cards.asked.choices) == ([], [])


def test_of_two_accepted_meetings_at_one_time_the_card_shows_the_counted_one() -> None:
    """With the same title and time, too: else the card names one and its acts would be about the other."""
    guests = [Invitee(name="Mira", email="mira@example.com", response="accepted")] * 3
    begun, end = NOW - timedelta(minutes=30), NOW + timedelta(minutes=5)
    small, big = event("z", begun, end), event("a", begun, end, attendees=guests)
    for pair in ([small, big], [big, small]):
        item = plan(pair, NOW, provider="p")
        cards = cards_for(*pair, now=NOW)
        assert cards.first is not None
        assert item is not None
        assert item.id == end_key(cards.first.event, "p")
        assert [choice.act for choice in cards.first.choices] == ["ended", "extend"]
        over = end + timedelta(minutes=3)
        gone = read_meetings(
            Agenda(now=over, timezone="UTC", calendar="p", current=None, next=None), None, item, over, known=pair
        )
        assert gone.first is not None  # and just after both ended, with its acts
        assert (gone.first.kind, gone.first.event.id) == ("ended", cards.first.event.id)
    later = [e.model_copy(update={"start": end, "end": end + timedelta(minutes=30)}) for e in (small, big)]
    for pair in (later, later[::-1]):
        cards = cards_for(*pair, now=NOW)
        assert cards.first is not None
        assert "decline" in cards.first.can


def test_an_ended_meeting_set_aside_is_not_shown_from_the_countdowns_own_events() -> None:
    case = json.loads((FIXTURES / "ended-old-read.json").read_text(encoding="utf-8"))
    given = case["inputs"]
    cards = read_meetings(
        Agenda.model_validate(given["agenda"]),
        CalendarWeek.model_validate(given["week"]),
        Object.model_validate(given["attention"]),
        datetime.fromisoformat(given["now"]),
        aside=frozenset({given["known"][0]["id"]}),
        known=[Event.model_validate(event) for event in given["known"]],
    )
    assert cards.first is None or cards.first.kind != "ended"
