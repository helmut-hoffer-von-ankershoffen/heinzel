"""Several accepted meetings at once: each row of the design's Part D, and the choice hz remembers (ADR 0191)."""

import json
from pathlib import Path
from typing import Any

import pytest

from heinzel.services.core._attention import (
    AttentionRead,
    CountdownAlert,
    Known,
    Object,
    anchor_of,
    counted,
    going,
    plan_day,
    questions,
    start_key,
)
from heinzel.services.core._attention_alerts import alerts
from heinzel.services.core._attention_overlap import (
    Overlap,
    Picked,
    choose,
    long_run,
    once,
    settle_aside,
    shortened,
    stay,
)
from heinzel.spec._calendar import Event, Invitee
from tests.unit.modules.attention_choices_test import ME, OTHER, at, meeting, shown
from tests.unit.modules.attention_next_test import NOW, entry

pytestmark = pytest.mark.unit


def on(name: str, start: float, end: float, answer: str | None = "accepted", **fields: Any) -> Event:
    """A meeting with a call of its own."""
    made = meeting(
        name, start, end, answer, **{"conference_url": f"https://meet.example.com/{name.replace(' ', '-')}", **fields}
    )
    return Event.model_validate(made.model_dump())


def goes(events: list[Event], *names: str) -> dict[str, Picked]:
    """The person said that they go to these, one after the other."""
    picks: dict[str, Picked] = {}
    for name in names:
        picks = choose(picks, counted(Known(events)), next(e for e in events if e.id == name))
    return picks


def shows(events: list[Event], minute: float, picks: dict[str, Picked] | None = None) -> Object:
    item = plan_day(Known(events, picks=picks or {}), at(minute))
    assert item is not None
    return item


def asks(events: list[Event], minute: float, picks: dict[str, Picked] | None = None) -> Overlap | None:
    found = questions(Known(events, picks=picks or {}), at(minute))
    return found[0] if found else None


def acts(overlap: Overlap, name: str) -> list[str]:
    option = next(option for option in overlap.options if option.title == name)
    return [("*" if c.primary else "") + c.word for c in option.choices if not c.more]


A, B = on("A", 0, 30), on("B", 0, 60)


def test_same_start_both_are_named_and_neither_is_counted_down_to_alone() -> None:
    item = shows([A, B], -8)
    assert (item.next and item.next.title, item.also and item.also.title) == ("A", "B")
    assert item.either is not None
    assert [choice.word for choice in item.either] == ["mute", "hide"], "each meeting has its own Join"
    assert shown(item)[0] == ["*join", "onmyway", "late"], "an app from before still offers the first"
    found = asks([A, B], -8)
    assert found is not None
    assert (found.kind, found.ask, found.decided) == ("same", "now", False)
    assert [option.minutes for option in found.options] == [30, 30]
    assert acts(found, "A") == ["join", "choose"], "nothing speaks for one of them, so none is filled"


def test_after_the_choice_only_the_chosen_one_counts_and_the_other_is_a_quiet_line() -> None:
    picks = goes([A, B], "B")
    item = shows([A, B], -8, picks)
    assert (item.either, item.next and item.next.title) == (None, "B")
    assert item.also is not None
    assert (item.also.title, item.also.aside, item.also.join) == ("A", True, "https://meet.example.com/A")
    found = asks([A, B], -8, picks)
    assert found is not None
    assert (found.ask, found.decided) == (None, True)
    assert acts(found, "B") == []
    assert acts(found, "A") == ["decline", "leave"], "over before B is: no joining late"
    other = asks([A, B], -8, goes([A, B], "A"))
    assert other is not None
    assert acts(other, "B") == ["decline", "join_late", "leave"]
    assert [option.late for option in other.options if option.title == "B"] == [30]
    left = settle_aside(goes([A, B], "A"), anchor_of(B))
    quiet = asks([A, B], -8, left)
    assert quiet is not None
    assert acts(quiet, "B") == ["choose_instead"], "asked once, changeable until the end"


@pytest.mark.parametrize(
    ("minute", "ask"),
    [(-200, "quiet"), (-31, "quiet"), (-29, "quiet"), (-11, "quiet"), (-10, "now"), (0, "now"), (9, "now"), (10, None)],
)
def test_when_it_asks_on_a_free_day(minute: float, ask: str | None) -> None:
    found = asks([A, B], minute)
    assert found is not None
    assert found.ask == ask


def test_it_asks_quietly_only_half_an_hour_before_once_the_day_began_and_never_in_a_meeting() -> None:
    early, running = on("early", -120, -60), on("running", -60, -12)
    for minute, ask in ((-40, None), (-30, "quiet"), (-10, "now")):
        found = asks([early, A, B], minute)
        assert found is not None
        assert found.ask == ask, minute
    busy = asks([running, A, B], -20)
    assert busy is not None
    assert busy.ask is None


def test_the_order_is_a_hint_with_its_reason() -> None:
    crowd = [Invitee(email=f"{n}@example.com", response="accepted") for n in "abcdef"]
    mine = on("Mine", 0, 30, organizer=ME, organized_by_user=True)
    big, small = on("Big", 0, 30, attendees=[ME, *crowd]), on("Small", 0, 30)
    optional = on("Optional", 0, 30, attendees=[Invitee(email="me@example.com", optional=True), OTHER])
    for events, first, why in (
        ([big, mine], "Mine", "organise"),
        ([optional, big], "Big", "required"),
        ([big, small], "Small", "smaller"),
        ([A, B], "A", None),
    ):
        (found,) = questions(Known(events, me="me@example.com"), at(-8))
        assert (found.options[0].title, found.options[0].why) == (first, why)
        assert any(choice.primary for choice in found.options[0].choices) is (why is not None)
        assert not any(choice.primary for option in found.options[1:] for choice in option.choices)


LONG, SHORT = on("Long", -60, 30), on("Short", 0, 15)


def stays(events: list[Event], *pairs: tuple[str, str]) -> dict[str, Picked]:
    """The person stayed in the first of each pair instead of leaving for the second."""
    picks: dict[str, Picked] = {}
    by_name = {event.id: event for event in events}
    for current, following in pairs:
        picks = stay(picks, counted(Known(events)), by_name[current], by_name[following])
    return picks


def test_partly_overlapping_the_end_that_counts_is_the_next_start() -> None:
    events = [on("One", -60, 15), on("Two", 0, 60)]
    item = shows(events, -5)
    assert (item.mode, item.target, item.runs_until) == (
        "meet-follow",
        int(at(0).timestamp()),
        int(at(15).timestamp()),
    )
    assert shown(item)[0] == ["*join", "onmyway", "stay_here"]
    picks = stays(events, ("One", "Two"))
    end = shows(events, 11, picks)
    assert (end.mode, end.target) == ("meet-none", int(at(15).timestamp())), "stayed: this one's own end counts"
    assert end.after is not None
    assert (end.after.kind, end.after.title, end.after.join) == ("still", "Two", "https://meet.example.com/Two")
    assert "join_still" in shown(end)[0]
    late = asks(events, -4, picks)
    assert late is not None
    assert (late.decided, [option.late for option in late.options if option.aside]) == (True, [15])


def test_partly_overlapping_is_asked_quietly_before_the_first_one() -> None:
    first, second = on("One", 0, 60), on("Two", 45, 75)
    for minute, ask in ((-100, "quiet"), (-20, "quiet"), (0, None), (15, None), (40, None)):
        found = asks([first, second], minute)
        assert found is not None
        assert (found.kind, found.ask, found.decided) == ("partly", ask, False), minute
        assert found.start == int(at(45).timestamp()), "it is about the later start"
    found = asks([first, second], -20)
    assert found is not None
    assert [option.minutes for option in found.options] == [15, 15]
    assert [acts(found, name) for name in ("One", "Two")] == [["choose"], ["choose"]], "nothing speaks for one"
    assert {option.title: option.leave_at for option in found.options} == {"One": int(at(45).timestamp()), "Two": None}


def test_the_later_one_chosen_is_leaving_the_first_at_its_start() -> None:
    events = [on("One", 0, 60), on("Two", 45, 75)]
    picks = goes(events, "Two")
    found = asks(events, -20, picks)
    assert found is not None
    assert (found.decided, found.ask) == (True, None)
    assert [option.leave_at for option in found.options if option.title == "One"] == [int(at(45).timestamp())]
    item = shows(events, 38, picks)
    assert (item.target, item.next and item.next.title) == (int(at(45).timestamp()), "Two")


def test_the_first_one_chosen_is_staying_and_asks_about_the_later_one() -> None:
    events = [on("One", 0, 60), on("Two", 45, 75), on("Three", 58, 90)]
    picks = stays(events, ("One", "Two"))
    found = asks(events, -20, picks)
    assert found is not None
    assert (found.start, found.decided) == (int(at(58).timestamp()), False), "the next later start is a new question"
    assert acts(found, "Two") == ["decline", "join_late", "leave"]
    assert [option.late for option in found.options if option.title == "Two"] == [15]
    assert acts(found, "One") == ["choose"], "chosen for the start before, asked about this one"


def test_staying_counts_for_that_start_only_and_every_later_one_asks_again() -> None:
    events = [on("One", -60, 120), on("Two", 0, 20), on("Three", 60, 90), on("Four", 100, 140)]
    picks = stays(events, ("One", "Two"))
    assert [event.id for event in going(Known(events, picks=picks))] == ["One", "Three", "Four"]
    item = shows(events, 52, picks)
    assert (item.target, item.next and item.next.title) == (int(at(60).timestamp()), "Three")
    assert [alert.body for alert in alerts(item)][3] == "Three now. One is still on."
    picks = stays(events, ("One", "Two"), ("One", "Three"))
    assert [event.id for event in going(Known(events, picks=picks))] == ["One", "Four"]
    later = shows(events, 95, picks)
    assert (later.next and later.next.title, later.level) == ("Four", "full")


def test_choosing_one_of_two_never_silences_a_third_that_starts_later() -> None:
    events = [on("A", 0, 120), on("B", 0, 30), on("C", 90, 150)]
    picks = goes(events, "A")
    assert [event.id for event in going(Known(events, picks=picks))] == ["A", "C"]
    item = shows(events, 82, picks)
    assert (item.next and item.next.title, item.level, len(alerts(item))) == ("C", "full", 5)


def test_an_appointment_of_my_own_during_a_meeting_is_announced_like_one() -> None:
    street = "1 Example Street, Exampleton"
    doctor = meeting("Doctor", 0, 40, None, location=street)
    item = shows([on("One", -60, 30), doctor], -8)
    assert (item.next and item.next.title, item.target, item.level) == ("Doctor", int(at(0).timestamp()), "full")
    assert [alert.offset for alert in alerts(item)] == [-5, -2, -1, 0, 2]
    assert item.prices[0].costs == "own", "nobody waits for me there"
    both = asks([on("A", 0, 30), doctor], -8)
    assert both is not None
    assert both.ask == "now", "it competes with a meeting at the same time"


@pytest.mark.parametrize("end", [30, 5])
def test_a_plain_block_of_mine_during_a_meeting_is_one_soft_line(end: int) -> None:
    events = [on("One", -60, end), meeting("Call the plumber", 0, 15, None)]
    due: list[CountdownAlert] = []
    for minute in range(-10, 3):  # what is due at the minute hz looks
        item = plan_day(Known(events), at(minute))
        due += [alert for alert in alerts(item) if alert.due == at(minute).timestamp()] if item is not None else []
    own = [alert for alert in due if "plumber" in alert.body]
    assert [(alert.body, alert.due, alert.sound) for alert in own] == [
        ("Call the plumber starts now.", int(at(0).timestamp()), "tap")
    ]


def test_a_short_one_inside_a_long_one_is_stepping_out_and_back() -> None:
    out = shows([LONG, SHORT], -5)
    assert (out.mode, out.target, out.next and out.next.title) == ("meet-follow", int(at(0).timestamp()), "Short")
    end = shows([LONG, SHORT], 12)
    assert (end.current and end.current.title, end.target) == ("Short", int(at(15).timestamp()))
    assert end.after is not None
    assert (end.after.kind, end.after.title) == ("back", "Long")
    assert shown(end)[0] == ["*rejoin", "ended", "extend"]
    again = [item for minute in range(20, 31) if (item := plan_day(Known([LONG, SHORT]), at(minute)))]
    assert {item.target for item in again if item.current and item.current.title == "Long"} == {int(at(30).timestamp())}
    found = asks([LONG, SHORT], -5)
    assert found is not None
    assert found.kind == "inside"


def test_a_chain_is_named_with_its_end_and_its_whole_price() -> None:
    events = [NOW, on("one", 0, 30), on("two", 30, 60), on("three", 60, 90), on("evening", 200, 230)]
    item = shows(events, -5)
    assert item.then is not None
    assert (item.then.more, item.then.until) == (2, int(at(90).timestamp()))
    assert [price.late for price in item.prices] == [3, 3, 3]
    loose = shows([NOW, on("one", 0, 30), on("two", 37, 60)], -5)
    assert loose.then is None
    assert [price.late for price in loose.prices] == [1, 2, 2], "seven minutes between them take the first five"


def test_two_next_ones_at_the_end_of_the_running_one_are_asked_about() -> None:
    item = shows([NOW, A, B], -5)
    assert item.mode == "meet-follow"
    acts_in_row = {choice.act for choice in item.either or []}
    assert {"extend", "ended"} <= acts_in_row
    assert not acts_in_row & {"join", "onmyway", "late", "decline"}
    found = asks([NOW, A, B], -5)
    assert found is not None
    assert found.ask == "now"


def test_the_same_meeting_twice_is_shown_once() -> None:
    copy = A.model_copy(update={"id": "copy", "response": "pending"})
    assert once([copy, A]) == [A]
    assert asks([copy, A], -8) is None
    item = shows([copy, A], -8)
    assert (item.next and item.next.title, item.also) == ("A", None)
    assert once([A, B.model_copy(update={"conference_url": A.conference_url})]) != [A], "another length is another one"


def test_a_meeting_over_focus_time_or_my_own_block_counts_and_shortens_it() -> None:
    focus, block = entry("Deep work", "focus_time", -60, 30), meeting("Lunch", 0, 45, None)
    assert shows([focus, A], -5).next.title == "A"  # type: ignore[union-attr]
    assert (shortened([A, B], focus), shortened([A], block), shortened([A, B], block)) == (30, 30, 45)
    assert asks([block, A], -8) is None, "my own block never competes"


@pytest.mark.parametrize("all_day", [False, True])
def test_out_of_office_declining_stands_first(all_day: bool) -> None:
    away = entry("Away", "out_of_office", -300, 300, all_day=all_day)
    item = shows([away, A], -8)
    assert item.away
    assert shown(item)[0] == ["decline", "*join", "onmyway", "late"]
    assert len(shown(shows([away, NOW, on("next", 12, 40)], -5))[0]) <= 4


def test_one_accepted_and_one_not_settled_is_no_question() -> None:
    for answer in ("tentative", "pending"):
        other = on("other", 0, 60, answer)
        item = shows([other, A], -8)
        assert (item.either, item.next and item.next.title, item.also and item.also.title) == (None, "A", "other")
        assert asks([other, A], -8) is None


@pytest.mark.parametrize("change", ["cancelled", "gone", "declined", "moved"])
def test_the_chosen_one_cancelled_or_moved_the_other_counts_again_in_full(change: str) -> None:
    picks = goes([A, B], "B")
    changed = {
        "cancelled": [A, B.model_copy(update={"status": "cancelled"})],
        "gone": [A],
        "declined": [A, B.model_copy(update={"response": "declined"})],
        "moved": [A, on("B", 90, 150)],
    }[change]
    item = shows(changed, -5, picks)
    assert (item.next and item.next.title, item.level, item.also) == ("A", "full", None)


def test_a_read_that_misses_a_calendar_proves_nothing_about_the_choice() -> None:
    picks = goes([A, B], "B")
    assert plan_day(Known([A], picks=picks, complete=False), at(-5)) is None, "B is still where I go"


def test_the_choice_belongs_to_the_meeting_and_the_last_one_counts() -> None:
    picks = goes([A, B], "A", "B")
    assert [event.id for event in going(Known([A, B], picks=picks))] == ["B"]
    picks = goes([A, B], "B", "A")
    assert [event.id for event in going(Known([A, B], picks=picks))] == ["A"]
    nudged = [A.model_copy(update={"start": at(5), "end": at(35)}), B]
    assert [event.id for event in going(Known(nudged, picks=picks))] == ["A"], "a few minutes keep it"
    assert start_key(A) != start_key(nudged[0])


def test_two_hours_without_a_break_are_said_in_the_morning() -> None:
    events = [on("one", 0, 60), on("two", 60, 115), on("three", 115, 180), on("later", 240, 300)]
    found = long_run(events, at(-30))
    assert found is not None
    assert (found.start, found.end, found.title) == (int(at(0).timestamp()), int(at(180).timestamp()), "two")
    assert long_run(events, at(5)) is None, "only before the first one"
    assert long_run([on("one", 0, 60), on("two", 65, 125)], at(-30)) is None


def test_every_minute_of_a_crowded_hour_shows_something_that_counts() -> None:
    events = [on("a", 0, 30), on("b", 0, 45), on("c", 20, 60), on("d", 25, 35)]

    def starts(picks: dict[str, Picked]) -> set[str]:
        found: set[str] = set()
        for minute in range(-10, 61):
            item = plan_day(Known(events, picks=picks), at(minute))
            found |= {item.next.title} if item is not None and item.next is not None else set()
            if item is not None and item.also is not None:
                found.add(item.also.title)
        return found

    assert starts({}) == {"a", "b", "c", "d"}, "without a choice none is dropped silently"
    assert starts(goes(events, "b")) == {"a", "b", "c", "d"}, "a choice is about one start"


def test_the_pushes_name_both_or_say_when_to_leave() -> None:
    both = [alert.body for alert in alerts(shows([A, B], -8))]
    assert both[0] == "A or B in 5 minutes."
    assert next(alert.body for alert in alerts(shows([A, B], -8, goes([A, B], "B")))) == "B in 5 minutes."
    leaving = alerts(shows([on("One", -60, 15), on("Two", 0, 60)], -8))
    assert [(alert.offset, alert.body) for alert in leaving] == [
        (-5, "Leave in 5 minutes for Two."),
        (-2, "2 minutes. Say goodbye, then Two."),
        (-1, "One minute, then Two."),
        (0, "Two now. One is still on."),
        (2, "2 min late for Two."),
    ]


def test_what_was_said_about_an_earlier_time_is_asked_again() -> None:
    left = settle_aside(goes([A, B], "A"), anchor_of(B))
    later = [on("A", 60, 90), on("B", 60, 120)]
    again = choose(left, counted(Known(later)), later[0])
    found = asks(later, 52, again)
    assert found is not None
    assert acts(found, "B") == ["decline", "join_late", "leave"], "moved by an hour: a new question"


FIXTURE = Path(__file__).parents[3] / "apple/tests/fixtures/attention-overlap.json"


def cards() -> dict[str, dict[str, object]]:
    """What the apps get while two meetings begin together: asked, in a meeting, chosen, and all said."""
    mine = on("Roadmap sync", 0, 30, organizer=ME, organized_by_user=True)
    other = on("Budget round", 0, 60, attendees=[ME, *(Invitee(email=f"{n}@example.com") for n in "abc")])
    both, chosen = [mine, other], goes([mine, other], "Roadmap sync")

    def body(events: list[Event], picks: dict[str, Picked] | None = None) -> dict[str, object]:
        day = Known(events, picks=picks or {})
        read = AttentionRead(object=plan_day(day, at(-4)), overlap=questions(day, at(-4))[0])
        return read.model_dump(mode="json")

    return {
        "asked": body(both),
        "asked-in-a-meeting": body([NOW, *both]),
        "chosen": body(both, chosen),
        "chosen-in-a-meeting": body([NOW, *both], chosen),
        "all-said": body(both, settle_aside(chosen, anchor_of(other))),
    }


def test_the_apps_draw_the_question() -> None:
    assert json.loads(FIXTURE.read_text(encoding="utf-8")) == cards()
