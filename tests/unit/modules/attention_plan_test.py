"""The countdown planner against the prototype's steps, its shared fixture and its selection rules."""

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from heinzel.modules.org._calendar_merge import merge_copies
from heinzel.services.core._attention import (
    HATS,
    Done,
    Object,
    Running,
    Speaker,
    State,
    asked,
    coming,
    plan,
    running,
    speaker_of,
    stage,
)
from heinzel.services.core._attention_alerts import alerts
from heinzel.services.core._meeting_events import is_meeting
from heinzel.spec._calendar import Event, EventKind
from heinzel.spec._contacts import Participant
from heinzel.spec._org import CalendarSpeaker

pytestmark = pytest.mark.unit

ELEVEN = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)  # 11:00 in Europe/Berlin
FIXTURE = Path(__file__).parents[3] / "apple/tests/fixtures/attention-state.json"
STEPS = (-10, -5, -2, -1, 0, 1, 2, 5)
STAGES = (0, 1, 2, 3, 4, 5, 5, 5)
MINA = Speaker(name="Mina", hat="#0f766e", session="hz-01ARZ3NDEKTSV4RRFFQ69G5FAV")


def at(minutes: int) -> datetime:
    return ELEVEN + timedelta(minutes=minutes)


def event(name: str, start: int, end: int, *, title: str = "", others: bool = True) -> Event:
    people = [Participant(email="me@example.com"), Participant(email="other@example.com")] if others else []
    return Event(
        id=name,
        title=title or name,
        start=at(start),
        end=at(end),
        attendees=people,
        response="accepted" if others else None,
    )


def current() -> Event:
    return event("current", -60, 0, title="Roadmap sync")


def following(start: int = 0, end: int = 30, *, others: bool = True) -> Event:
    base = event("next", start, end, title="Supplier review", others=others)
    return base.model_copy(update={"location": "Room Linde", "conference_url": "https://meet.example.com/x"})


FREE_EARLY = ["onmyway", "late", "decline", "mute", "skip"]
FREE_JOIN = ["join", *FREE_EARLY]
NONE = ["ended", "extend", "mute", "skip"]
FOLLOW = ["join", "onmyway", "late", "extend", "ended", "decline", "gonext", "mute", "skip"]
GOING = ["join", "late", "arrived", "tell", "back", "mute", "skip"]
TABLE: dict[str, tuple[list[Event], str, list[list[str]]]] = {
    "free": ([following()], "free", [FREE_JOIN] * 7 + [[]]),
    "none": ([current()], "meet-none", [NONE] * 8),
    "follow": ([current(), following()], "meet-follow", [FOLLOW] * 8),
}


@pytest.mark.parametrize("situation", TABLE)
@pytest.mark.parametrize("index", range(len(STEPS)))
def test_prototype_step(situation: str, index: int) -> None:
    events, mode, can = TABLE[situation]
    now = at(STEPS[index])
    item = plan(events, now)
    assert item is not None
    assert (item.mode, item.target, stage(item, now), item.can) == (
        mode,
        int(ELEVEN.timestamp()),
        STAGES[index],
        can[index],
    )
    assert (item.done is not None) == (situation == "free" and STEPS[index] == 5)


def test_fixture_is_what_the_planner_serves_and_round_trips() -> None:
    body = json.loads(FIXTURE.read_text(encoding="utf-8"))
    item = plan([current(), following()], at(-10), provider="example", speaker=MINA)
    assert item is not None
    assert body == {"v": 1, "object": item.model_dump(mode="json")}
    assert Object.model_validate(body["object"]) == item


@pytest.mark.parametrize(
    "fields",
    [{"all_day": True}, {"response": "declined"}, {"status": "cancelled"}],
)
def test_ignored_events_give_nothing(fields: dict[str, object]) -> None:
    ignored = following().model_copy(update=fields)
    assert plan([ignored], at(-5)) is None


def test_nothing_outside_the_window() -> None:
    assert plan([following()], at(-11)) is None
    assert plan([current()], at(15)) is None
    with pytest.raises(ValueError, match="timezone"):
        plan([], datetime(2026, 12, 7, 10, 0))  # noqa: DTZ001 - the refused input


def unlinked(**fields: object) -> Event:
    return following(**fields).model_copy(update={"conference_url": None})  # type: ignore[arg-type]


def test_a_block_without_other_people_is_never_ended_late_or_missed() -> None:
    block = [unlinked(end=120, others=False)]
    for minute in (-10, -5, -1, 0):
        item = plan(block, at(minute))
        assert item is not None
        assert (item.mode, item.can, item.done) == ("free", ["onmyway", "mute", "skip"], None)
        assert item.quiet, "nobody waits: no ringing"
    assert [plan(block, at(minute)) for minute in (1, 2, 5, 6, 16)] == [None] * 5, "nobody waits: nothing is late"
    ending = plan(block, at(115))
    assert ending is not None
    assert (ending.mode, ending.can, ending.quiet) == ("meet-none", ["ended", "extend", "mute", "skip"], False)
    after = plan([current(), unlinked(others=False)], at(-2))
    assert after is not None
    assert (after.mode, after.can) == ("meet-follow", ["onmyway", "extend", "ended", "mute", "skip"]), "nobody to tell"
    assert not after.quiet, "the running meeting's end still counts aloud"
    going = plan([current(), unlinked(others=False)], at(-2), State(id=after.id, mode="free"))
    assert going is not None
    assert (going.mode, going.quiet, going.can) == ("free", True, ["onmyway", "mute", "skip"])
    ended = [State(id=after.id, mode="free")]
    assert plan([current(), unlinked(others=False)], at(1), ended) is None, "ended before a block: never late for it"


def test_state_applies_to_its_own_object_only() -> None:
    events = [current(), following()]
    first = plan(events, at(-5))
    assert first is not None
    gone = plan(events, at(-4), State(id=first.id, rev=1, mode="going", muted=True, skip=True))
    assert gone is not None
    assert (gone.id, gone.rev, gone.mode, gone.current, gone.muted, gone.skip) == (
        first.id,
        1,
        "going",
        None,
        True,
        True,
    )
    assert gone.can == GOING, "a link opens whenever the panel is up"
    joining = plan(events, at(-1), State(id=first.id, mode="going"))
    assert joining is not None
    assert joining.can == GOING
    assert plan(events, at(-4), State(id="0" * 16, muted=True)) == plan(events, at(-4))


def test_ending_early_counts_to_the_next_start_and_a_told_time_holds() -> None:
    events = [current(), following(start=4)]
    first = plan(events, at(-8))
    assert first is not None
    ended = plan(events, at(-8), State(id=first.id, mode="free"))
    assert ended is not None
    assert (ended.mode, ended.target) == ("free", int(at(4).timestamp()))
    told = plan(events, at(-8), State(id=first.id, mode="free", target=int(at(9).timestamp()), told=True))
    assert told is not None
    assert (told.target, told.next_start, told.told) == (int(at(9).timestamp()), int(at(4).timestamp()), True)


def test_done_closes_the_object_until_a_live_one_exists() -> None:
    events = [following(end=60)]
    first = plan(events, at(-1))
    assert first is not None
    joined = State(id=first.id, done=Done(kind="joined", at=int(at(-1).timestamp())))
    closed = plan(events, at(-1) + timedelta(seconds=29), joined)
    assert closed is not None
    assert (closed.done, closed.can) == (joined.done, [])
    assert plan(events, at(-1) + timedelta(seconds=30), joined) is None, "answered: gone, as in the prototype"
    assert plan(events, at(14), joined) is None
    later = plan(events, at(50), joined)
    assert later is not None
    assert (later.mode, later.done) == ("meet-none", None)


def test_a_nearby_target_replaces_an_overdue_one() -> None:
    events = [current(), event("later", 17, 40)]
    overdue = plan(events, at(11))
    nearby = plan(events, at(12))
    assert overdue is not None
    assert nearby is not None
    assert (overdue.mode, overdue.target) == ("meet-none", int(ELEVEN.timestamp()))
    assert (nearby.mode, nearby.target) == ("free", int(at(17).timestamp()))


def test_an_overlapping_start_is_the_boundary_and_unsafe_links_are_dropped() -> None:
    next_one = following(start=-10).model_copy(update={"conference_url": "javascript:alert(1)"})
    item = plan([current(), next_one], at(-12))
    assert item is not None
    assert (item.mode, item.target) == ("meet-follow", int(at(-10).timestamp()))
    assert item.next is not None
    assert item.next.join is None


def test_stage_rounds_minutes_up() -> None:
    item = plan([following()], at(-5))
    assert item is not None
    seconds = (-301, -300, -61, -60, -1, 0, 59, 60)
    assert [stage(item, ELEVEN + timedelta(seconds=s)) for s in seconds] == [0, 1, 2, 3, 3, 4, 4, 5]


def test_an_overdue_end_does_not_return_once_the_later_start_was_missed() -> None:
    events = [event("earlier", -30, -6), following()]
    missed = plan(events, at(5))
    assert missed is not None
    assert (missed.mode, missed.target, missed.done) == (
        "free",
        int(ELEVEN.timestamp()),
        Done(kind="missed", at=int(at(5).timestamp())),
    )
    first = plan(events, at(-2))
    assert first is not None
    joined = State(id=first.id, done=Done(kind="joined", at=int(at(-1).timestamp())))
    after = plan(events, at(-1) + timedelta(seconds=10), joined)
    assert after is not None
    assert (after.id, after.done) == (first.id, joined.done)
    assert plan(events, at(1), joined) is None, "the old end stays away once the joined line is gone"
    assert plan(events, at(14)) == missed.model_copy(update={"rev": 0}), "a missed start stays to be seen"


def test_an_unanswered_invitation_is_quiet_and_offers_no_message() -> None:
    invited = following().model_copy(update={"response": "pending"})
    before = plan([invited], at(-1))
    assert before is not None
    assert (before.quiet, before.can) == (
        True,
        ["accept", "tentative", "decline", "join", "onmyway", "mute", "skip"],
    )
    during = plan([current(), invited], at(-1))
    assert during is not None
    assert (during.mode, during.quiet, during.can) == ("meet-none", False, ["ended", "extend", "mute", "skip"])
    assert during.also is not None
    assert (during.also.title, during.also.unanswered) == ("Supplier review", True), "named, and not as settled"


def test_a_start_at_the_end_of_a_meeting_counts_after_a_meeting_inside_it() -> None:
    events = [event("long", -60, 0), event("inside", -45, -25), following()]
    first = plan(events, at(-50))
    assert first is not None
    assert (first.mode, first.target) == ("meet-follow", int(at(-45).timestamp())), "the long one hands over once"
    for minute in (-10, -5, -1, 0):
        item = plan(events, at(minute))
        assert item is not None, minute
        assert (item.mode, item.target, item.next and item.next.title) == (
            "free",
            int(ELEVEN.timestamp()),
            "Supplier review",
        )


def test_without_a_speaker_the_generic_heinzel_speaks_and_has_no_session() -> None:
    item = plan([current(), following()], at(-10), provider="example")
    assert item is not None
    assert (item.speaker.name, item.speaker.session) == ("Heinzel", None)


def test_the_calendar_heinzel_becomes_the_speaker_with_its_hat_colour() -> None:
    found = CalendarSpeaker(session="hz-01ARZ3NDEKTSV4RRFFQ69G5FAV", name="Helmi", hat="purple")
    assert speaker_of(found) == Speaker(name="Helmi", hat="#8E5BD8", session=found.session)
    assert speaker_of(CalendarSpeaker(session=found.session, name="Helmi")).hat == "#E8572A"
    assert speaker_of(None) is None


def test_the_hat_table_is_the_one_the_web_app_draws() -> None:
    source = (Path(__file__).parents[3] / "web/src/components/heinzel.ts").read_text(encoding="utf-8")
    block = re.search(r"export const HATS = \{(.*?)\} as const", source, re.DOTALL)
    assert block is not None
    drawn = dict(re.findall(r'(\w+): "(#[0-9A-Fa-f]{6})"', block.group(1)))
    assert drawn == HATS


def test_running_is_the_real_meeting_now_for_its_whole_length() -> None:
    meeting = event("long", -20, 52, title="Quarterly planning")
    expected = Running(title="Quarterly planning", start=int(at(-20).timestamp()), end=int(at(52).timestamp()))
    assert running([meeting], at(14)) == expected  # 38 minutes left: long before the countdown's ten
    assert plan([meeting], at(14)) is None
    assert running([meeting], at(52)) is None
    assert running([meeting], at(-21)) is None


def test_running_counts_only_meetings_and_takes_the_one_ending_first() -> None:
    whole_day = event("day", -600, 600).model_copy(update={"all_day": True})
    declined = event("declined", -10, 5).model_copy(update={"response": "declined"})
    short = event("short", -5, 20)
    assert running([whole_day, declined, event("long", -20, 52), short], at(0)) == Running(
        title="short", start=int(at(-5).timestamp()), end=int(at(20).timestamp())
    )
    assert running([whole_day, declined], at(0)) is None


@pytest.mark.parametrize(
    ("kind", "counted"),
    [
        ("default", True),
        ("from_gmail", True),
        ("focus_time", False),
        ("out_of_office", False),
        ("working_location", False),
    ],
)
def test_running_skips_kinds_that_are_not_meetings(kind: str, counted: bool) -> None:
    meeting = event("block", -10, 30)
    object.__setattr__(meeting, "kind", kind)  # the field arrives with Event.kind; an event without it is ordinary
    assert (running([meeting], at(0)) is not None) is counted


def test_an_all_day_only_day_has_no_title() -> None:
    days = [event("week", -600, 6000).model_copy(update={"all_day": True}), event("home", -600, 840)]
    days[1] = days[1].model_copy(update={"all_day": True, "kind": "working_location"})
    assert running(days, at(0)) is None
    assert coming(days, at(0)) is None


def test_a_running_real_meeting_is_the_title_and_the_next_one_follows() -> None:
    now, later = event("now", -10, 20, title="Standup"), event("later", 30, 60, title="Review")
    assert running([later, now], at(0)) == Running(
        title="Standup", start=int(at(-10).timestamp()), end=int(at(20).timestamp())
    )
    assert coming([later, now], at(0)) == Running(
        title="Review", start=int(at(30).timestamp()), end=int(at(60).timestamp())
    )
    assert coming([now], at(0)) is None, "a meeting that has begun is not the next one"


@pytest.mark.parametrize(("start", "end"), [(-60, 23 * 60), (-60, 3 * 24 * 60)], ids=["day-long", "multi-day"])
def test_a_block_of_a_day_or_more_is_never_a_meeting(start: int, end: int) -> None:
    block = event("block", start, end, title="On call")
    assert not block.all_day, "from 10:00, not midnight: a long block, not a day"
    assert not is_meeting(block)
    assert running([block], at(0)) is None
    assert coming([event("later", 5, 5 + 1440)], at(0)) is None
    assert is_meeting(event("short", start, start + 1439)), "a minute short of a day still counts"


@pytest.mark.parametrize(
    ("changes", "countdown"),
    [
        ({"response": "declined"}, False),
        ({"response": "tentative"}, True),
        ({"response": "pending"}, True),
        ({"free": True}, False),
        ({"status": "cancelled"}, False),
    ],
    ids=["declined", "tentative", "unanswered", "free", "cancelled"],
)
def test_declined_tentative_unanswered_and_free_events_never_make_the_title(
    changes: dict[str, object], countdown: bool
) -> None:
    meeting = event("m", -10, 30).model_copy(update=changes)
    following = event("n", 5, 30).model_copy(update=changes)
    assert running([meeting], at(0)) is None
    assert coming([following], at(0)) is None
    assert is_meeting(meeting) is countdown, "an invitation still unanswered keeps its quiet countdown"


@pytest.mark.parametrize("kind", ["default", "out_of_office"])
def test_someone_elses_time_off_is_never_the_title(kind: EventKind) -> None:
    colleague = Participant(email="colleague@example.com")
    off = Event(
        id="off", title="Colleague - Time Off", start=at(-60), end=at(120), organizer=colleague, kind=kind
    )  # on a shared calendar: organized by them, the user not invited
    assert not is_meeting(off)
    assert running([off], at(0)) is None
    assert coming([off.model_copy(update={"start": at(5)})], at(0)) is None


def test_an_own_block_without_guests_counts() -> None:
    mine = Event(id="prs", title="PRs", start=at(4), end=at(170), organizer=Participant(email="me@example.com"))
    mine = mine.model_copy(update={"organized_by_user": True})
    plain = Event(id="plain", title="Plain", start=at(-5), end=at(30))  # a connector that names no organizer
    found = coming([mine], at(0))
    assert found is not None
    assert found.title == "PRs"
    assert running([plain], at(0)) is not None


def test_running_needs_an_aware_instant() -> None:
    with pytest.raises(ValueError, match="timezone"):
        running([], datetime(2026, 12, 7, 10, 0))  # noqa: DTZ001 - naive on purpose


def boss_invite(start: int = 0) -> Event:
    """An invitation whose organizer is listed apart from the attendees, as Google sends it; the user: one guest."""
    return Event(
        id="boss",
        title="Supplier review",
        start=at(start),
        end=at(start + 30),
        organizer=Participant(email="boss@example.com"),
        attendees=[Participant(email="me@example.com")],
        response="accepted",
        conference_url="https://meet.example.com/x",
    )


def test_an_organizer_who_is_someone_else_counts_as_others_and_join_stays_two_minutes() -> None:
    for seconds in (-60, 0, 60, 119):
        item = plan([boss_invite()], ELEVEN + timedelta(seconds=seconds))
        assert item is not None, seconds
        assert (item.mode, item.can, item.quiet) == ("free", FREE_JOIN, False), seconds
    late = plan([boss_invite()], at(4))
    assert late is not None
    assert "join" in late.can, "someone waits: Join stays until the meeting counts as missed"


def test_a_block_of_ones_own_with_a_link_keeps_join_for_two_minutes() -> None:
    block = [following(end=120, others=False)]
    early = plan(block, at(-2))
    assert early is not None
    assert (early.can, early.quiet) == (["join", "onmyway", "mute", "skip"], True)
    for seconds in (-600, -60, 0, 60, 119):
        item = plan(block, ELEVEN + timedelta(seconds=seconds))
        assert item is not None, seconds
        assert (item.mode, item.can, item.done) == ("free", ["join", "onmyway", "mute", "skip"], None), seconds
    assert plan(block, at(2)) is None, "nobody waits: gone once Join closes"


def test_a_block_of_ones_own_without_a_link_is_gone_after_one_minute() -> None:
    block = [unlinked(end=120, others=False)]
    item = plan(block, ELEVEN + timedelta(seconds=59))
    assert item is not None
    assert item.can == ["onmyway", "mute", "skip"]
    assert plan(block, at(1)) is None


def test_a_normal_meeting_offers_join_whenever_it_is_shown_until_it_is_missed() -> None:
    meeting = [following()]
    assert plan(meeting, ELEVEN - timedelta(seconds=601)) is None, "not shown yet"
    for seconds in (-600, -82, -60, 0, 119, 299):
        assert plan(meeting, ELEVEN + timedelta(seconds=seconds)).can == FREE_JOIN, seconds  # type: ignore[union-attr]
    missed = plan(meeting, at(5))
    assert missed is not None
    assert (missed.can, missed.done) == ([], Done(kind="missed", at=int(at(5).timestamp())))


def test_an_open_join_is_not_replaced_by_a_nearby_target_for_two_minutes() -> None:
    short = event("short", 0, 3)
    events = [short.model_copy(update={"conference_url": "https://meet.example.com/s"}), event("later", 4, 30)]
    for seconds in (1, 60, 119):
        item = plan(events, ELEVEN + timedelta(seconds=seconds))
        assert item is not None
        assert (item.mode, item.target, "join" in item.can) == ("free", int(ELEVEN.timestamp()), True), seconds
    after = plan(events, at(2))
    assert after is not None
    assert after.mode == "meet-follow", "the nearby end takes over once Join closes"


def test_on_my_way_switches_the_countdown_to_going_and_keeps_join() -> None:
    street = following().model_copy(update={"location": "1 Example Street"})
    first = plan([street], at(-5))
    assert first is not None
    going = plan([street], at(-5), State(id=first.id, mode="going"))
    assert going is not None
    assert (going.mode, going.can) == ("going", GOING), "Join stays"
    assert going.target == first.target
    assert alerts(first), "before: it alerts"
    assert alerts(going) == [], "on the way, nothing rings or pushes"
    assert plan([street], at(4), State(id=first.id, mode="going")).done is None, "never missed"  # type: ignore[union-attr]
    assert plan([street], at(5), State(id=first.id, mode="going")) is None, "gone five minutes after the start"


def test_what_is_open_before_the_next_settled_meeting_has_a_name_of_its_own() -> None:
    open_one = event("a", 10, 40, title="Review").model_copy(update={"response": "pending"})
    settled = event("b", 30, 60, title="Planning")
    found = asked([open_one, settled], at(0))
    assert found is not None
    assert (found.title, found.answer, found.start) == ("Review", "pending", int(at(10).timestamp()))
    assert asked([event("b", 5, 60), open_one], at(0)) is None, "after the next one: it waits"
    maybe = asked([open_one.model_copy(update={"response": "tentative"})], at(0))
    assert maybe is not None
    assert maybe.answer == "tentative"
    assert asked([open_one.model_copy(update={"response": "declined"})], at(0)) is None


def test_a_copy_you_declined_in_another_calendar_is_gone_too() -> None:
    own = event("own", 0, 30).model_copy(update={"response": "declined", "ical_uid": "uid-1"})
    copy = event("copy", 0, 30).model_copy(update={"response": None, "ical_uid": "uid-1", "organized_by_user": True})
    merged = [found for _, found in merge_copies([("team", False, copy), ("me", True, own)])]
    assert [found.id for found in merged] == ["own"]
    assert plan(merged, at(-5)) is None
