"""A clock that was ahead for a while and is right again silences no meeting (the countdown's own memory).

While it is ahead, the meetings of later hours begin, are missed or are answered. None of that has happened once the
clock is right: a time that lies in the future proves nothing.
"""

from datetime import timedelta

import pytest

from heinzel.modules.org import _attention_service, _attention_store
from heinzel.modules.org._attention_store import opened
from heinzel.modules.org._steady import LastGood
from tests.integration.meeting_sequences_test import FULL, World, act, at, calendar, day, runs, said
from tests.integration.web_attention_test import TOKEN, _meeting

pytestmark = pytest.mark.integration
__all__ = ["day"]
EARLIER = pytest.mark.parametrize("earlier", [30, 180, 24 * 60], ids=["half an hour", "three hours", "a day"])
"""By how many minutes the clock was ahead."""


def corrected(world: World, minute: float, earlier: int) -> None:
    """The clock showed `minute`, is set back by `earlier` minutes, and hz looks once."""
    world.now = at(minute - earlier)
    world.read()


def rung(found: list[str]) -> list[bool]:
    return [bool(said(found, line)) for line in FULL]


@EARLIER
def test_a_meeting_missed_by_a_wrong_clock_is_counted_down_to(day: World, earlier: int) -> None:
    day.events = [_meeting("next", 0, 60)]
    runs(day, -10, 8)
    assert day.read()["done"]["kind"] == "missed"
    corrected(day, 8, earlier)
    assert rung(runs(day, -10, 3)) == [True] * 5


@pytest.mark.parametrize("name", ["join", "onmyway"])
@EARLIER
def test_a_click_at_a_wrong_time_says_nothing_about_the_true_one(day: World, name: str, earlier: int) -> None:
    day.events = [_meeting("next", 0, 60)]
    runs(day, -10, -1, {-3: act(day, name)})
    corrected(day, -1, earlier)
    assert rung(runs(day, -10, 3)) == [True] * 5


def test_what_the_person_chose_without_a_time_stays(day: World) -> None:
    day.events = [_meeting("next", 0, 60)]
    runs(day, -10, 8, {-6: act(day, "mute", on=True)})
    corrected(day, 8, 180)
    day.now = at(-9)
    assert (day.read()["muted"], day.read()["done"]) == (True, None)


def test_a_clock_set_right_by_a_minute_asks_nobody_again(day: World) -> None:
    day.events = [_meeting("next", 0, 60)]
    runs(day, -10, -2, {-3: act(day, "join")})
    corrected(day, -2, 2)
    assert runs(day, -4, 3) == []


def test_the_calendar_is_believed_at_once_after_a_decline_at_a_wrong_time(day: World) -> None:
    session = {"Authorization": f"Bearer {TOKEN}"}
    day.events = [_meeting("next", 0, 60).model_copy(update={"response": "pending"})]
    day.now = at(-1)
    body = {"event": "next", "response": "declined", "confirmed": True}
    assert day.client.post("/api/org/calendar-answer", headers=session, json=body).status_code == 200
    calendar(day, next="accepted")()
    corrected(day, -1, 180)
    assert rung(runs(day, -10, 3)) == [True] * 5


def test_an_answer_on_its_way_at_a_wrong_time_holds_no_other_back(day: World) -> None:
    session = {"Authorization": f"Bearer {TOKEN}"}
    day.events = [_meeting("next", 60, 90).model_copy(update={"response": "pending"})]
    day.now = at(24 * 60)
    name = _attention_service.anchor_name("next", "fixturecalendar")
    with opened(day.now) as store:  # the process ended while the calendar was asked
        _attention_service.claim(store, name, "accepted", ("pending", 0), day.now)
    day.now, day.unreadable = at(0), True
    body = {"event": "next", "response": "accepted"}
    assert day.client.post("/api/org/calendar-answer", headers=session, json=body).status_code == 200


def test_a_cancellation_said_at_a_wrong_time_is_not_said_for_a_day(day: World) -> None:
    day.events = [_meeting("next", 0, 60)]
    day.now = at(-9)
    assert day.read()["next"]["title"] == "next"
    calendar(day, next="cancelled")()
    day.now = at(-8)
    session = day.client.get("/api/_web/attention", headers=day.widget).json()
    assert session["notice"]["kind"] == "cancelled"
    day.now = at(-8 - 180)
    day.read()
    with opened(day.now) as store:
        records = list(store.records.values())
    assert all(record.said is None or record.said <= day.now for record in records)
    assert all(record.touched <= day.now + timedelta(minutes=5) for record in records)
    assert timedelta(days=1) == _attention_store.KEEP


def test_a_calendar_read_at_a_wrong_time_is_nothing_known() -> None:
    """It reached from the wrong time on, so today's meetings may be missing in it."""
    held = LastGood(None)
    held.keep("fixturecalendar", "mine", [("mine", True, _meeting("tomorrow", 24 * 60, 25 * 60))], at(24 * 60 - 10))
    assert held.of("fixturecalendar", "mine", at(24 * 60 - 9)) is not None
    assert held.of("fixturecalendar", "mine", at(0)) is None
    assert held.whole("fixturecalendar", set(), at(0)) is None
