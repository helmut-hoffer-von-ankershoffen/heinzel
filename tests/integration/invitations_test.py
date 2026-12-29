"""Invitations through the served routes: what pops up, the answer, later, the list, and what is kept (ADR 0190)."""

import json
import logging
from collections.abc import Callable
from datetime import timedelta

import pytest

from heinzel import Event, HeinzelError
from heinzel.modules.org import _invitation_service
from heinzel.modules.org._attention_consent import ELSEWHERE
from heinzel.modules.org._attention_service import FEATURE
from heinzel.modules.org._attention_store import opened
from heinzel.modules.org._invitation_service import InvitationReads
from heinzel.testing import scaled
from tests.integration.web_attention_test import BOUNDARY, OUTSIDE, READ, TOKEN, World, _meeting

pytestmark = pytest.mark.integration


@pytest.fixture
def world(make_kernel, monkeypatch) -> World:
    monkeypatch.setenv("HZ_FEATURES", FEATURE)
    found = World(make_kernel, monkeypatch, writes=True)
    found.register()
    monkeypatch.setattr(_invitation_service, "local_now", lambda _: found.now)
    monkeypatch.setattr(_invitation_service, "clock", lambda: found.now)
    asked = InvitationReads.events

    def at_once(self, name, read, now):
        asked(self, name, read, now)
        self.thread.join(timeout=scaled(10))
        return asked(self, name, read, now)

    monkeypatch.setattr(InvitationReads, "events", at_once)
    return found


def invited(name: str, start: float, end: float, **changes: object):
    return _meeting(name, start, end).model_copy(update={"response": "pending", **changes})


def look(world: World, minutes: float = 0) -> dict | None:
    """What the Mac shows `minutes` after ten o'clock, with a fresh read."""
    world.now = BOUNDARY + timedelta(minutes=minutes)
    answer = world.client.get(READ, headers=world.widget)
    assert answer.status_code == 200, answer.text
    return answer.json()["invitation"]


def listed(world: World) -> list[dict]:
    answer = world.client.get("/api/org/meetings", headers={"Authorization": f"Bearer {TOKEN}"})
    return answer.json()["invitations"]


@pytest.fixture
def fresh(world) -> World:
    """After the first read ever, which makes nothing new, and the morning's review."""
    assert look(world) is None
    with opened(world.now) as store:
        store.reviewed = "2026-12-07"
    return world


def test_what_was_there_at_the_first_read_waits_in_the_list(world):
    world.events = [invited("old", 3 * 1440, 3 * 1440 + 30)]
    assert look(world) is None
    assert [item["title"] for item in listed(world)] == ["old"]


def test_a_new_one_pops_up_while_free_and_its_answer_reaches_the_calendar(fresh):
    fresh.events = [invited("supplier", 120, 150), _meeting("mine", 130, 160)]
    shown = look(fresh, 3)
    assert shown is not None
    (item,) = shown["invitations"]
    assert (item["title"], item["day"]["kind"], item["day"]["title"]) == ("supplier", "overlaps", "mine")

    answer = fresh.act({"id": item["id"], "rev": 0}, "accept")

    assert answer.status_code == 200, answer.text
    assert answer.json()["answered"] is True
    assert answer.json()["invitation"] is None
    assert fresh.declined == ["supplier"], "what the calendar was asked to answer"
    assert look(fresh, 4) is None, "also while the calendar still says it is open"
    assert listed(fresh) == []


def test_declining_needs_that_the_person_saw_it(fresh):
    fresh.events = [invited("supplier", 120, 150)]
    item = look(fresh, 3)["invitations"][0]
    assert fresh.act({"id": item["id"], "rev": 0}, "decline").status_code == 400
    assert fresh.declined == []
    assert fresh.act({"id": item["id"], "rev": 0}, "decline", confirmed=True).status_code == 200
    assert fresh.declined == ["supplier"]


@pytest.mark.parametrize("raises", [HeinzelError, RuntimeError])
def test_a_refused_answer_claims_nothing_and_keeps_the_card(fresh, caplog, raises):
    caplog.set_level(logging.DEBUG)
    fresh.events = [invited("supplier", 120, 150)]
    shown = look(fresh, 3)
    fresh.refuse, fresh.raises = OUTSIDE, raises
    answer = fresh.act({"id": shown["invitations"][0]["id"], "rev": 0}, "accept")
    assert answer.status_code == 502
    error = answer.json()["error"]
    assert error == "Your answer may have gone out. Look in your calendar before you answer again."
    assert answer.json()["unsure"] is True
    logged = caplog.text + "".join(str(record.__dict__) for record in caplog.records)
    assert raises.__name__ in logged
    assert "Salary round" not in logged + error
    assert "answered" not in answer.json()
    assert look(fresh, 6)["id"] == shown["id"], "still open"


def test_later_puts_it_away_for_good_and_leaves_it_in_the_list(fresh):
    fresh.events = [invited(name, 120 + 40 * n, 150 + 40 * n) for n, name in enumerate(("a", "b", "c"))]
    shown = look(fresh, 3)
    assert shown["shows"] == "several"
    assert fresh.act({"id": shown["id"], "rev": 0}, "later").json()["invitation"] is None
    assert look(fresh, 9) is None
    assert len(listed(fresh)) == 3


def test_the_morning_reviews_what_is_open_and_only_once(world):
    world.events = [
        invited("today", 120, 150),
        invited("tomorrow", 1440, 1470),
        invited("later", 4 * 1440, 4 * 1440 + 30),
    ]
    shown = look(world)
    assert (shown["shows"], [item["title"] for item in shown["invitations"]]) == ("morning", ["today", "tomorrow"])
    assert world.act({"id": shown["id"], "rev": 0}, "later").json()["invitation"] is None
    assert look(world, 5) is None
    assert look(world, 1440 - 50)["shows"] == "morning", "the next working day"


def test_a_countdown_wins_and_in_a_meeting_it_waits(fresh):
    fresh.events = [invited("supplier", 180, 210), _meeting("mine", 5, 60)]
    assert look(fresh, 3) is None, "the countdown to mine"
    assert look(fresh, 30) is None, "in it"
    assert look(fresh, 80) is not None, "free again"


@pytest.mark.parametrize(("mode", "pops", "lists"), [("menu", False, 1), ("off", False, 0), ("pop-up", True, 1)])
def test_the_switch(fresh, monkeypatch, mode, pops, lists):
    monkeypatch.setenv("HZ_ORG_COUNTDOWN__INVITATIONS", mode)
    fresh.events = [invited("supplier", 120, 150)]
    assert (look(fresh, 3) is not None) is pops
    assert len(listed(fresh)) == lists
    with opened(fresh.now, keep=False) as store:
        assert (store.invitations is None) is (mode == "off")


def test_what_is_kept_has_no_titles_people_or_event_ids(fresh, settings):
    fresh.events = [invited("supplier", 120, 150)]
    look(fresh, 3)
    kept = json.loads((settings.state_dir / "calendar-reminders" / "attention-more.json").read_text())["invitations"]
    assert "supplier" not in json.dumps(kept)
    assert "example.com" not in json.dumps(kept)
    with opened(fresh.now, keep=False) as store:
        assert store.invitations is not None
        assert len(store.invitations) == 1


def test_an_unknown_invitation_is_refused(fresh):
    assert fresh.act({"id": "0" * 16, "rev": 0}, "accept").status_code == 404
    assert fresh.act({"id": "0" * 16, "rev": 0}, "later").status_code in {400, 404}


def test_focus_time_keeps_it_waiting(fresh):
    focus = _meeting("focus", 0, 60).model_copy(update={"kind": "focus_time", "organized_by_user": True})
    fresh.events = [invited("supplier", 180, 210), focus]
    assert look(fresh, 5) is None
    assert look(fresh, 65) is not None


def test_a_date_of_a_series_says_that_the_answer_is_for_it(fresh):
    first = BOUNDARY + timedelta(minutes=120)
    fresh.events = [
        invited(f"weekly-{n}", 120 + n * 1440, 150 + n * 1440, ical_uid="series@example.com").model_copy(
            update={"original_start": first + timedelta(days=n)}
        )
        for n in range(2)
    ]
    (item,) = look(fresh, 3)["invitations"]
    assert item["repeats"] is True
    assert [(one["repeats"], one["event"]) for one in listed(fresh)] == [(True, "weekly-0")]
    assert fresh.act({"id": item["id"], "rev": 0}, "accept").status_code == 200
    assert fresh.declined == ["weekly-0"], "this date and no other"


def test_an_invitation_that_moved_since_it_was_seen_is_not_answered(fresh):
    fresh.events = [invited("supplier", 120, 150)]
    item = look(fresh, 3)["invitations"][0]
    fresh.events = [invited("supplier", 180, 210)]
    look(fresh, 6)
    seen = {"start": item["start"], "end": item["end"]}
    for act, more in (("accept", {}), ("decline", {"confirmed": True})):
        answer = fresh.act({"id": item["id"], "rev": 0}, act, **seen, **more)
        assert answer.status_code == 409
        assert answer.json()["error"] == "It moved meanwhile. Nothing was answered."
    assert fresh.declined == []
    now = look(fresh, 9)["invitations"][0]
    assert fresh.act(now | {"rev": 0}, "accept", start=now["start"], end=now["end"]).status_code == 200


def test_the_calendar_is_read_again_for_an_answer(fresh):
    fresh.events = [invited("supplier", 120, 150)]
    item = look(fresh, 3)["invitations"][0]
    seen = {"start": item["start"], "end": item["end"]}
    fresh.events = [invited("supplier", 180, 210)]  # moved, and no screen asked since
    refused = fresh.act({"id": item["id"], "rev": 0}, "accept", **seen)
    assert (refused.status_code, refused.json()["error"]) == (409, "It moved meanwhile. Nothing was answered.")
    fresh.events = []
    gone = fresh.act({"id": item["id"], "rev": 0}, "decline", confirmed=True, **seen)
    assert (gone.status_code, gone.json()["error"]) == (404, "That invitation is gone. Nothing was answered.")
    assert fresh.declined == []


@pytest.mark.parametrize(("minutes", "status", "answered"), [(1.5, 200, ["supplier"]), (2.5, 502, [])])
def test_while_the_calendar_cannot_be_read_an_answer_waits(fresh, minutes, status, answered):
    fresh.events = [invited("supplier", 120, 150)]
    shown = look(fresh, 3)
    item = shown["invitations"][0]
    fresh.unreadable = True
    fresh.now += timedelta(minutes=minutes)
    answer = fresh.act({"id": item["id"], "rev": 0}, "decline", confirmed=True, start=item["start"], end=item["end"])
    assert (answer.status_code, fresh.declined) == (status, answered)
    if status != 200:
        assert "can't be read right now" in answer.json()["error"]
        assert answer.json()["invitation"]["id"] == shown["id"], "still on the card, to try again"


# ------------------------------------------------------------------------- one further ahead than anything that is read

FAR = 12 * 1440
"""Twelve days ahead, in minutes."""


def times(event: Event) -> dict[str, int]:
    return {"start": int(event.start.timestamp()), "end": int(event.end.timestamp())}


def respond(world: World, response: str, **seen: int):
    body = {"event": "far", "response": response, "confirmed": True, **seen}
    session = {"Authorization": f"Bearer {TOKEN}"}
    return world.client.post("/api/org/calendar-answer", headers=session, json=body)


@pytest.fixture
def one(world, monkeypatch) -> Callable[[Callable[[], Event | None]], list[str]]:
    """Give the connector a read of one event; what was read: that event's id, or a window."""

    def give(found: Callable[[], Event | None]) -> list[str]:
        asked: list[str] = []
        window = world.calendar.events
        monkeypatch.setattr(world.calendar, "events", lambda self, w: asked.append("window") or window(self, w))
        read = lambda self, event: asked.append(event) or found()  # noqa: E731 - as an adapter's method
        monkeypatch.setattr(world.calendar, "event", read, raising=False)
        return asked

    return give


@pytest.mark.parametrize("response", ["accepted", "declined"])
def test_one_far_ahead_is_read_by_itself_before_it_is_answered(world, one, response):
    world.events = [invited("far", FAR, FAR + 30)]
    asked = one(lambda: world.events[0])
    said = respond(world, response, **times(world.events[0])).json()
    assert (said["written"], said["moved"], said["checked"]) == (True, None, True)
    assert (asked[:1], world.declined) == (["far"], ["far"])
    assert "window" not in asked, "one request, not every calendar"


@pytest.mark.parametrize("to", [FAR + 1440, 60], ids=["further", "tomorrow"])
@pytest.mark.parametrize("response", ["accepted", "tentative", "declined"])
def test_one_far_ahead_that_moved_shows_its_new_time_first(world, one, response, to):
    seen = times(invited("far", FAR, FAR + 30))
    world.events = [invited("far", to, to + 45)]
    one(lambda: world.events[0])
    said = respond(world, response, **seen).json()
    assert (said["written"], said["moved"], world.declined) == (False, times(world.events[0]), [])
    assert respond(world, response, **said["moved"]).json()["written"] is True
    assert world.declined == ["far"]


@pytest.mark.parametrize("to", [5, 30], ids=["in-5-days", "in-30-days"])
@pytest.mark.parametrize("response", ["accepted", "tentative", "declined"])
def test_one_shown_for_tomorrow_that_moved_far_away_shows_its_new_time_first(world, one, response, to):
    """The countdown's read does not hold it any more: it is asked for by its id."""
    seen = times(invited("far", 1440, 1470))
    world.events = [invited("far", to * 1440, to * 1440 + 30)]
    asked = one(lambda: world.events[0])
    said = respond(world, response, **seen).json()
    assert (said["written"], said["moved"], world.declined) == (False, times(world.events[0]), [])
    assert asked == ["window", "far"], "one more request"
    again = respond(world, response, **said["moved"]).json()
    assert (again["written"], again["checked"], world.declined) == (True, True, ["far"])


def test_one_shown_for_tomorrow_that_is_gone_or_cannot_be_asked_for_is_not_answered(world, one):
    seen = times(invited("far", 1440, 1470))
    one(lambda: None)
    assert _invitation_service.GONE in respond(world, "accepted", **seen).text

    def fails() -> Event | None:
        raise HeinzelError(OUTSIDE)

    one(fails)
    assert ELSEWHERE in respond(world, "accepted", **seen).text, "it isn't at its time any more, that much is read"
    assert world.declined == []


@pytest.mark.parametrize("left", [None, "cancelled"])
def test_one_far_ahead_that_is_gone_is_not_answered(world, one, left):
    event = invited("far", FAR, FAR + 30)
    one(lambda: None if left is None else event.model_copy(update={"status": left}))
    refused = respond(world, "accepted", **times(event))
    assert refused.status_code >= 400
    assert _invitation_service.GONE in refused.text
    assert world.declined == []


@pytest.mark.parametrize("raises", [HeinzelError, RuntimeError])
def test_one_that_cannot_be_read_takes_an_accept_and_no_decline(world, one, raises):
    world.events = [invited("far", FAR, FAR + 30)]

    def fails() -> Event | None:
        raise raises(OUTSIDE)

    one(fails)
    refused = respond(world, "declined", **times(world.events[0]))
    assert _invitation_service.UNREAD in refused.text
    assert world.declined == []
    said = respond(world, "accepted", **times(world.events[0])).json()
    assert (said["written"], said["checked"], world.declined) == (True, False, ["far"])


def test_a_connector_without_that_read_answers_as_before_and_says_so(world):
    world.events = [invited("far", FAR, FAR + 30)]
    said = respond(world, "accepted", **times(world.events[0])).json()
    assert (said["written"], said["moved"], said["checked"], world.declined) == (True, None, False, ["far"])
