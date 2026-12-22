"""What comes after a meeting decides the row, by the calendar's own types (ADR 0191)."""

import json
from datetime import timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from heinzel.services.core._attention import Done, Object, Saved, State, end_key, for_apps, plan, stage
from heinzel.services.core._attention_alerts import alerts
from heinzel.services.core._attention_next import lead
from heinzel.spec._calendar import Event, Invitee, WorkingLocation
from tests.unit.modules.attention_choices_test import LINK, ME, ROOM, START, STREET, at, meeting, shown

pytestmark = pytest.mark.unit

ZONE = "Europe/Berlin"
FIXTURE = Path(__file__).parents[3] / "apple/tests/fixtures/attention-endings.json"
NOW = meeting("now", -60, 0)
HOUR = 60


def entry(name: str, kind: str, start: float, end: float, **fields: Any) -> Event:
    base = Event(id=name, title=name, start=at(start), end=at(end), organizer=ME, organized_by_user=True, kind=kind)  # type: ignore[arg-type]
    return base.model_copy(update=fields)


def place(name: str, start: float, end: float) -> Event:
    return entry(name, "working_location", start, end, working_location=WorkingLocation(type="custom", label=name))


NEXT = meeting("next", 0, 30, conference_url=LINK)
IN_TEN = meeting("next", 10, 40, conference_url=LINK, location=ROOM)
PLAIN = ["*ended", "extend"]
ROWS: dict[str, tuple[list[Event], str | None, list[str], list[str]]] = {
    # what follows: the events, `after.kind`, first click, behind More
    "meeting-back-to-back": ([NEXT], None, ["*join", "onmyway", "stay"], ["late", "break_late", "ended", "decline"]),
    "meeting-in-ten-minutes": (
        [IN_TEN],
        None,
        ["join", "*onmyway", "break", "stay"],
        ["late", "ended", "decline"],
    ),
    "meeting-overlaps": (
        [meeting("next", -2, 30, conference_url=LINK)],
        None,
        ["*join", "onmyway", "stay_here"],
        ["stay", "late", "break_late", "ended", "decline"],
    ),
    "meeting-later-today": ([meeting("next", 35, 60)], "later", PLAIN, []),
    "focus-time": ([entry("Deep work", "focus_time", 0, 90)], "focus", ["*focus", "ended", "extend"], []),
    "focus-time-later": ([entry("Deep work", "focus_time", 40, 90)], "later", PLAIN, []),
    "out-of-office": ([entry("Away", "out_of_office", 5, 240)], "away", PLAIN, []),
    "another-place": ([place("Office", -300, 20), place("Home office", 20, 400)], "place", PLAIN, []),
    "the-same-place": ([place("Office", -300, 20), place("Office", 20, 400)], "last", PLAIN, []),
    "own-block": ([meeting("Lunch", 0, 45, None)], "own", PLAIN, []),
    "own-block-before-a-meeting": (
        [meeting("Commute", 0, 10, None), IN_TEN],
        None,
        ["join", "*onmyway", "break", "stay"],
        ["late", "ended", "decline"],
    ),
    "nothing-more-today": ([], "last", PLAIN, []),
    "a-birthday-and-a-task": (
        [entry("Cake", "birthday", 0, 30), entry("File it", "task", 0, 30)],
        "last",
        PLAIN,
        [],
    ),
}


def planned(events: list[Event], minute: float = -4, state: State | None = None) -> Object:
    item = plan([NOW, *events], at(minute), state, home=ZONE)
    assert item is not None
    return item


@pytest.mark.parametrize("name", ROWS)
def test_what_follows_decides_the_row(name: str) -> None:
    events, kind, first, more = ROWS[name]
    item = planned(events)
    row, behind = shown(item)
    assert (None if item.after is None else item.after.kind, row, behind) == (kind, first, [*more, "mute", "hide"])
    visible = [choice for choice in item.choices if not choice.more]
    assert len(visible) <= 4
    assert not any(choice.act == "extend" and choice.primary for choice in item.choices), "longer is never filled"
    ends = {"ended", "focus", "join", "onmyway", "break"}
    assert visible[0].act in ends or not visible[0].enabled, "ending stands first"
    assert visible[-1].act in {"extend", "stay"}


def test_after_the_last_one_tomorrows_first_is_named() -> None:
    item = planned([meeting("Planning", 23 * HOUR, 24 * HOUR), meeting("Review", 25 * HOUR, 26 * HOUR)])
    assert item.after is not None
    assert item.after.tomorrow is not None
    assert (item.after.kind, item.after.tomorrow.title) == ("last", "Planning")


@pytest.mark.parametrize(
    ("follows", "expected"),
    [
        ([], [("nothing", 0, 0)] * 3),
        ([NEXT], [("waits", 5, 1), ("waits", 10, 1), ("waits", 15, 1)]),
        ([IN_TEN], [("nothing", 0, 0), ("nothing", 0, 0), ("waits", 5, 1)]),
        ([entry("Deep work", "focus_time", 0, 90)], [("focus", 5, 0), ("focus", 10, 0), ("focus", 15, 0)]),
        ([meeting("Lunch", 5, 45, None)], [("nothing", 0, 0), ("own", 5, 0), ("own", 10, 0)]),
        ([entry("Away", "out_of_office", 10, 240)], [("nothing", 0, 0), ("nothing", 0, 0), ("away", 5, 0)]),
        ([meeting("Lunch", 0, 10, None), IN_TEN], [("own", 5, 0), ("own", 10, 0), ("waits", 5, 1)]),
    ],
)
def test_longer_shows_its_price(follows: list[Event], expected: list[tuple[str, int, int]]) -> None:
    found = planned(follows).prices
    assert [price.minutes for price in found] == [5, 10, 15]
    assert [(price.costs, price.takes, price.people) for price in found] == expected


def test_the_price_counts_from_now_once_the_time_is_up() -> None:
    late = planned([meeting("next", 10, 40)], 0).prices
    over = plan([NOW], at(4), home=ZONE)
    assert [price.takes for price in late] == [] or late[2].takes == 5
    assert over is not None
    assert over.prices[0].costs == "nothing"


@pytest.mark.parametrize(
    ("fields", "travel", "minutes"),
    [
        ({"conference_url": LINK}, None, 2),
        ({"location": ROOM}, None, 5),
        ({"location": "Room Linde", "conference_url": LINK}, None, 5),
        ({}, None, 5),
        ({"location": STREET}, None, 20),
        ({"location": STREET}, 32, 37),
    ],
)
def test_when_to_set_out_depends_on_how_one_gets_there(
    fields: dict[str, Any], travel: int | None, minutes: int
) -> None:
    assert lead(meeting("next", 0, 30, **fields), travel) == minutes


def test_a_longer_way_opens_sooner_and_has_its_own_step() -> None:
    far = meeting("next", 0, 30, location=STREET)
    key = plan([far], at(-5)).id  # type: ignore[union-attr]
    assert plan([far], at(-21)) is None
    opened = plan([far], at(-20))
    assert opened is not None
    assert opened.go_at == int(at(-20).timestamp())
    assert [(alert.offset, alert.body) for alert in alerts(opened)][:2] == [
        (-20, "Time to leave for Supplier review."),
        (-5, "Supplier review in 5 minutes."),
    ]
    known = State(id=key, travel=45)
    assert plan([far], at(-51), known) is None, "knowing the way does not open it"
    assert plan([far], at(-50), known) is not None


def test_a_break_is_silent_until_it_is_time_to_go() -> None:
    first = planned([IN_TEN])
    state = State(id=first.id, mode="free", pause=True, since=int(at(-4).timestamp()))
    quiet = planned([IN_TEN], 2, state)
    assert (quiet.mode, quiet.pause, quiet.level, quiet.go_at) == ("free", True, "full", int(at(5).timestamp()))
    assert [alert.offset for alert in alerts(quiet)] == [-5, -2, -1, 0, 2], "nothing before it is time to go"
    go = planned([IN_TEN], 5, state)
    assert (go.pause, go.level) == (False, "full")


def test_a_short_meeting_shows_its_end_only_in_its_last_five_minutes() -> None:
    short = meeting("Daily", -15, 0)
    begun = State(id=plan([short], at(-15)).id, done=Done(kind="joined", at=int(at(-15).timestamp())))  # type: ignore[union-attr]
    assert plan([short], at(-6), begun) is None
    ending = plan([short], at(-5), begun)
    assert ending is not None
    assert ending.mode == "meet-none"
    usual = meeting("Weekly", -16, 0)
    assert plan([usual], at(-10)) is not None


def test_the_end_of_a_meeting_calls_in_time_and_that_of_my_own_block_softly() -> None:
    assert [(alert.offset, alert.body, alert.sound) for alert in alerts(planned([]))] == [
        (-5, "5 minutes left. Decide, and who does what.", "tap"),
        (-2, "2 minutes. Wrap up.", "tap"),
        (0, "Time is up.", "standard"),
    ]
    block = plan([meeting("Lunch", -45, 0, None)], at(-4))
    assert block is not None
    assert (block.level, [(alert.offset, alert.sound) for alert in alerts(block)]) == ("soft", [(0, "tap")])


def test_focus_time_is_no_countdown_and_ends_with_one_soft_line() -> None:
    focus = entry("Deep work", "focus_time", 0, 90)
    for minute in (-5, 10, 60, 89, 90, 91):
        found = plan([focus], at(minute))
        assert found is None, "not started from here: never said"
    first = planned([focus])
    started = State(id=first.id, done=None, focus=end_key(focus))
    assert plan([focus], at(89), started) is None
    over = plan([focus], at(90), started)
    assert over is not None
    assert over.current is not None
    assert (over.current.kind, over.level, [alert.body for alert in alerts(over)]) == (
        "focus",
        "soft",
        ["Focus time is over."],
    )
    assert plan([focus], at(92), started) is None
    before = plan([focus, meeting("next", 92, 120)], at(88), started)
    assert before is not None
    assert (before.mode, before.level) == ("free", "full"), "the next meeting is said as always"


def test_after_sleep_only_what_is_true_now_is_shown() -> None:
    events = [NOW, meeting("next", 0, 30), meeting("afternoon", 180, 240)]
    awake = plan(events, at(175))
    assert awake is not None
    assert awake.next is not None
    assert (awake.next.title, awake.mode, stage(awake, at(175))) == ("afternoon", "free", 1)
    assert plan(events, at(100)) is None, "nothing of the morning comes back"


def test_two_at_the_same_time_are_both_named() -> None:
    item = planned([NEXT, meeting("Design critique", 0, 30, conference_url=LINK + "y")])
    assert item.next is not None
    assert item.also is not None
    assert {item.next.title, item.also.title} == {"Supplier review", "Design critique"}
    assert item.next.join
    assert item.also.join


def test_the_day_ends_in_the_persons_own_time_zone() -> None:
    late = START.astimezone(ZoneInfo(ZONE)).replace(hour=22, minute=0)
    evening = NOW.model_copy(update={"start": late - timedelta(hours=1), "end": late})
    after_midnight = meeting("Call", 0, 30).model_copy(
        update={"start": late + timedelta(hours=3), "end": late + timedelta(hours=4)}
    )
    item = plan([evening, after_midnight], late - timedelta(minutes=4), home=ZONE)
    assert item is not None
    assert item.after is not None
    assert item.after.kind == "last"
    assert item.after.tomorrow is not None


def moments() -> dict[str, Object]:
    """Every row four minutes before the end, and the moments between two meetings, as the apps get them."""
    found = {name: for_apps(planned(events)) for name, (events, _, _, _) in ROWS.items()}
    found["nothing-more-today-with-tomorrow"] = planned([meeting("Planning", 23 * HOUR, 24 * HOUR)])
    first = planned([IN_TEN])
    resting = State(id=first.id, mode="free", pause=True, since=int(at(-4).timestamp()))
    found["on-a-break"] = planned([IN_TEN], 1, resting)
    found["break-over"] = planned([IN_TEN], 5, resting)
    given = Saved(minutes=7, people=5, at=int(at(-7).timestamp()))
    alone = planned([], -7)
    done = Done(kind="ended", at=given.at)
    found["ended-early-last-one"] = planned([], -7, State(id=alone.id, done=done, saved=given))
    later = planned([meeting("next", 35, 60)], -7)
    found["ended-early-free-until"] = planned([meeting("next", 35, 60)], -7, State(id=later.id, done=done, saved=given))
    found["ended-early-next-soon"] = planned([IN_TEN], -7, State(id=first.id, mode="free", saved=given))
    found["over-nothing-after"] = planned([], 3)
    crowd = [
        Invitee(email="me@example.com", response="accepted"),
        *(Invitee(email=f"{name}@example.com", response="accepted") for name in "abcd"),
    ]
    found["over-people-wait"] = planned([NEXT.model_copy(update={"attendees": crowd})], 3)
    found["made-longer-again"] = planned(
        [NEXT], 4, State(id=planned([NEXT]).id, target=int(at(5).timestamp()), extended=1)
    )
    focus = entry("Deep work", "focus_time", 0, 90)
    over = plan([focus], at(90), State(id=planned([focus]).id, focus=end_key(focus)))
    assert over is not None
    found["focus-is-over"] = over
    block = plan([meeting("Lunch", -45, 0, None)], at(-2))
    assert block is not None
    found["own-block-ends"] = block
    way = plan([meeting("next", 0, 30, location=STREET)], at(-20))
    assert way is not None
    found["time-to-leave"] = way
    return found


def test_the_apps_draw_these_moments() -> None:
    assert json.loads(FIXTURE.read_text(encoding="utf-8")) == {
        name: item.model_dump(mode="json") for name, item in moments().items()
    }


def test_ending_early_is_said_for_half_a_minute() -> None:
    first = planned([IN_TEN], -7)
    given = Saved(minutes=7, people=2, at=int(at(-7).timestamp()))
    held = State(id=first.id, mode="free", saved=given)
    assert planned([IN_TEN], -6.6, held).saved == given
    assert planned([IN_TEN], -6.4, held).saved is None
