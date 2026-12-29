"""An approval does exactly what the preview showed, by a calendar read just now; else it is asked again (ADR 0191)."""

import json
import logging
from datetime import timedelta
from http import HTTPStatus

import pytest

from heinzel import Event, HeinzelError, Participant
from heinzel.modules import org
from heinzel.modules.org import _extend_run, _steady
from heinzel.modules.org._attention_consent import CHANGED, ELSEWHERE, MOVED, UNREAD, WITHOUT
from heinzel.modules.org._attention_service import FEATURE
from heinzel.modules.org._steady import LastGood
from heinzel.spec._calendar import Invitee
from heinzel.testing import scaled
from tests.integration.web_attention_test import BOUNDARY, OUTSIDE, TOKEN, World, _meeting

pytestmark = pytest.mark.integration
SESSION = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def zone(request, monkeypatch) -> str:
    """The time zone in the person's profile, whatever zone the computer is in; asked for before `world`."""
    monkeypatch.setenv("HZ_ORG__TIMEZONE", request.param)
    return request.param


@pytest.fixture
def world(make_kernel, monkeypatch) -> World:
    """The running meeting in the person's own calendar `work`, the next one in a shared one, `team`."""
    monkeypatch.setenv("HZ_FEATURES", FEATURE)
    found = World(make_kernel, monkeypatch, writes=True, calendars=("work", "team"))
    found.register()
    found.events = [_meeting("current", -30, 0), _meeting("next", 0, 30)]
    found.held = {"next": "team"}
    return found


def later(world: World, minutes: float) -> None:
    world.now += timedelta(minutes=minutes)


def ask(world: World, act: str) -> tuple[dict, dict]:
    """The object and the preview of `act` on it."""
    if act == "tell":
        world.done(world.read(), "onmyway")
    item = world.read()
    fields = {"minutes": 5} if act in {"late", "extend"} else {}
    answer = world.act(item, act, **fields)
    assert answer.status_code == 200, answer.text
    return answer.json()["object"], answer.json()["draft"]


def approve(world: World, item: dict, draft: dict):
    return world.act(item, "approve", draft=draft["id"])


def went(world: World) -> int:
    return len(world.mailed) + len(world.declined)


ACTS = ["late", "tell", "decline", "extend"]


def without(name: str) -> str:
    return WITHOUT.format(calendars=f'The calendar "{name}"', them="it")


@pytest.mark.parametrize("act", ["late", "tell", "decline"])
def test_while_the_calendar_cannot_be_read_only_a_read_of_two_minutes_counts(world, act):
    item, draft = ask(world, act)
    world.failing = {"team"}
    later(world, 2.5)

    refused = approve(world, item, draft)

    body = refused.json()
    assert refused.status_code == 502, "an app keeps the message on screen for this one"
    assert body["error"] == UNREAD
    assert body["draft"] == draft, "the same message, to try again"
    assert (body["object"]["id"], body["object"]["rev"]) == (item["id"], item["rev"])
    assert went(world) == 0
    world.failing = set()
    assert approve(world, item, draft).status_code == 200, "the choice was not lost"
    assert went(world) == 1


@pytest.mark.parametrize("act", ACTS)
def test_a_read_of_a_moment_ago_is_good_enough(world, act):
    item, draft = ask(world, act)
    world.failing = {"team"}
    later(world, 1.5)
    assert approve(world, item, draft).status_code == 200
    assert went(world) == 1


def test_another_calendar_that_fails_holds_back_no_message(world):
    """A message about the next meeting needs only that one's calendar."""
    item, draft = ask(world, "late")
    world.failing = {"work"}
    world.events[0] = _meeting("current", -30, 0)
    later(world, 3)
    assert approve(world, item, draft).status_code == 200


def test_with_no_calendar_at_all_the_app_hears_why_and_keeps_the_message(world):
    item, draft = ask(world, "late")
    world.unreadable = True
    world.kernel.resolve(LastGood)._held = {}  # nothing kept either
    refused = approve(world, item, draft)
    assert (refused.status_code, refused.json()) == (503, {"v": 1, "error": UNREAD})
    world.unreadable = False
    assert approve(world, item, draft).json()["sent"] is True


def by(name: str | None, address: str) -> Participant:
    return Participant(email=address, name=name)


@pytest.mark.parametrize("act", ["late", "tell", "decline"])
@pytest.mark.parametrize("title", ["the same", "Budget"])
def test_a_message_is_never_offered_for_the_meeting_that_took_the_place_of_the_one_shown(world, act, title):
    """The first click sent nothing, but offered the same words for the other meeting, and the second one sent them."""
    item, draft = ask(world, act)
    changed = {"id": "in-its-place"} | ({} if title == "the same" else {"title": title})
    world.events[1] = world.events[1].model_copy(update=changed)

    refused = approve(world, item, draft)

    body = refused.json()
    assert (refused.status_code, body.get("draft")) == (409, None)
    assert approve(world, body.get("object") or item, draft).status_code == 409
    assert went(world) == 0


@pytest.mark.parametrize("act", ["late", "tell", "decline"])
@pytest.mark.parametrize("name", [None, "Jonas Example"])
def test_another_organiser_behind_the_same_words_is_asked_again(world, act, name):
    first, second = by(name, "one@example.com"), by(name, "two@example.com")
    world.events[1] = world.events[1].model_copy(update={"organizer": first})
    item, draft = ask(world, act)
    world.events[1] = world.events[1].model_copy(update={"organizer": second})

    again = approve(world, item, draft)

    body = again.json()
    assert (again.status_code, body["error"]) == (502, CHANGED)
    assert went(world) == 0
    assert body["draft"]["id"] != draft["id"]
    assert (body["draft"]["to"], body["draft"]["text"]) == (draft["to"], draft["text"]), "the words are the same"
    assert approve(world, item, draft).status_code == 409, "the first one is void"
    assert approve(world, body["object"], body["draft"]).status_code == 200
    assert [to for to, _, _ in world.mailed] in ([], [["two@example.com"]])


@pytest.mark.parametrize("act", ["late", "tell", "decline"])
def test_a_meeting_that_ends_at_another_time_now_is_asked_again(world, act):
    """The countdown says nothing of its end, so its revision stays the same; the card shows it all the same."""
    item, draft = ask(world, act)
    world.events[1] = _meeting("next", 0, 120)
    again = approve(world, item, draft)
    assert (again.status_code, again.json()["error"], went(world)) == (502, CHANGED, 0)
    assert approve(world, again.json()["object"], again.json()["draft"]).status_code == 200


def test_a_new_name_for_the_same_person_asks_nobody_twice(world):
    item, draft = ask(world, "late")
    world.events[1] = world.events[1].model_copy(update={"organizer": by("Jonas Example", "other@example.com")})
    assert approve(world, item, draft).json()["sent"] is True


def test_another_guest_of_my_own_meeting_is_asked_again(world):
    world.events[1] = _meeting("next", 0, 30, mine=True)
    item, draft = ask(world, "late")
    guests = [Invitee(email="new@example.com") if g.email == "other@example.com" else g for g in _guests(world)]
    world.events[1] = world.events[1].model_copy(update={"attendees": guests})
    again = approve(world, item, draft).json()
    assert (again["error"], again["draft"]["to"], world.mailed) == (CHANGED, draft["to"], [])
    assert approve(world, again["object"], again["draft"]).status_code == 200
    assert world.mailed[0][0] == ["new@example.com"]


def _guests(world: World) -> list[Invitee]:
    return list(world.events[1].attendees)


@pytest.mark.parametrize("polled", [False, True], ids=["at-once", "after-a-read"])
def test_a_meeting_that_moved_shows_the_message_as_it_is_now(world, polled):
    world.events, world.now = [_meeting("next", 3, 30)], BOUNDARY + timedelta(minutes=5)
    item, draft = ask(world, "late")
    assert draft["subject"] == "Running 7 min late: next"
    world.events = [_meeting("next", 4, 30)]
    if polled:
        world.read()
    again = approve(world, item, draft)
    body = again.json()
    assert (again.status_code, body["error"], world.mailed) == (502, CHANGED, [])
    assert body["draft"]["subject"] == "Running 6 min late: next"
    assert body["object"]["id"] != item["id"]
    sent = approve(world, body["object"], body["draft"]).json()
    assert (sent["sent"], world.mailed[0][1]) == (True, "Running 6 min late: next")


def test_the_time_a_message_names_is_the_time_that_counts_down(world):
    world.events, world.now = [_meeting("next", 0, 30)], BOUNDARY + timedelta(minutes=3)
    item, draft = ask(world, "late")
    assert draft["subject"] == "Running 8 min late: next"
    later(world, 1.5)
    told = approve(world, item, draft).json()["object"]
    assert (told["target"] - told["next_start"], world.mailed[0][1]) == (480, draft["subject"])


def test_a_promise_whose_time_is_over_is_made_again(world):
    world.events, world.now = [_meeting("next", 0, 30)], BOUNDARY + timedelta(minutes=3)
    item = world.read()
    draft = world.act(item, "late", minutes=1).json()["draft"]
    later(world, 1.2)
    again = approve(world, item, draft).json()
    assert (again["error"], again["draft"]["subject"], world.mailed) == (CHANGED, "Running 6 min late: next", [])


def test_nothing_of_it_reaches_the_log(world, caplog):
    caplog.set_level(logging.DEBUG)
    world.events[1] = world.events[1].model_copy(
        update={"title": "Salary round", "private": True, "organizer": by("Jonas Example", "one@example.com")}
    )
    item, draft = ask(world, "late")
    world.events[1] = world.events[1].model_copy(update={"organizer": by("Jonas Example", "two@example.com")})
    again = approve(world, item, draft).json()
    world.failing = {"team"}
    later(world, 3)
    assert approve(world, again["object"], again["draft"]).status_code == 502
    said = caplog.text + "".join(str(record.__dict__) for record in caplog.records)
    for secret in ("Salary", "Jonas", "one@example.com", "two@example.com"):
        assert secret not in said


@pytest.mark.parametrize("raises", [HeinzelError, RuntimeError])
@pytest.mark.parametrize("act", ["late", "decline", "accept", "details"])
def test_no_card_and_no_log_repeats_what_a_vendor_said(world, caplog, act, raises):
    caplog.set_level(logging.DEBUG)
    if act in {"accept", "details"}:
        world.events = [_meeting("next", 3, 30).model_copy(update={"response": "pending"})]
    world.refuse, world.raises = OUTSIDE, raises
    if act in {"late", "decline"}:
        answer = approve(world, *ask(world, act)).json()["error"]
    elif act == "accept":
        answer = world.act(world.read(), "accept").json()["error"]
    else:
        body = {"event": "next", "response": "declined", "confirmed": True}
        answer = world.client.post("/api/stream/org/calendar-answer", headers=SESSION, json=body).text
    assert ("It may have been sent. Look in Sent" if act == "late" else "Your answer may have gone out.") in answer
    assert act != "details" or '"code": "unsure"' in answer
    logged = caplog.text + "".join(str(record.__dict__) for record in caplog.records)
    assert raises.__name__ in logged
    for secret in ("ada@example.com", "Salary round", "Room Birke"):
        assert secret not in logged + answer


# ------------------------------------------------------------------------------- what a stay-longer does beside a mail


@pytest.fixture
def longer(world, monkeypatch):
    """Both switches of a stay-longer on, a chat that takes every message, and what went out."""
    monkeypatch.setenv("HZ_ORG_COUNTDOWN__EXTEND_NOTIFY_SLACK", "true")
    monkeypatch.setenv("HZ_ORG_COUNTDOWN__EXTEND_UPDATES_CALENDAR", "true")
    told: list[tuple[str, str]] = []
    moved: list[tuple[str, object]] = []
    threads = []
    for module in (org, _extend_run):
        monkeypatch.setattr(module, "sender", lambda _: lambda to, text: told.append((to, text)) or True)
    real = org.in_background
    monkeypatch.setattr(org, "in_background", lambda work: threads.append(real(work)) or threads[-1])
    monkeypatch.setattr(_extend_run, "_in_time", lambda _: lambda event, change: moved.append((event, change)))
    world.events = [_meeting("current", -30, 0, mine=True), _meeting("next", 0, 30, mine=True)]

    def settle() -> tuple[list[tuple[str, str]], list[str]]:
        for thread in threads:
            thread.join(timeout=scaled(10))
        return told, [event for event, _ in moved]

    return settle


def swapped(event: Event, address: str) -> Event:
    guests = [
        Invitee(email=address, response="accepted") if g.email != "me@example.com" else g for g in event.attendees
    ]
    return event.model_copy(update={"attendees": guests})


def test_a_guest_without_a_name_who_is_somebody_else_now_gets_nothing_unseen(world, longer):
    world.events[1] = swapped(world.events[1], "bo@example.com")
    item, draft = ask(world, "extend")
    assert "to a guest:" in draft["text"], "the preview has no name to show"
    world.events[1] = swapped(world.events[1], "cy@example.com")

    again = approve(world, item, draft)

    body = again.json()
    assert (again.status_code, body["error"], longer()) == (502, CHANGED, ([], []))
    assert body["draft"]["text"] == draft["text"], "the words cannot tell them apart"
    assert "@" not in json.dumps(body["draft"])
    assert approve(world, body["object"], body["draft"]).status_code == 200
    told, moved = longer()
    assert [to for to, _ in told] == ["cy@example.com"]
    assert moved == ["current", "next"]


@pytest.mark.parametrize("zone", ["UTC", "Europe/Berlin"], indirect=True)
@pytest.mark.parametrize(("failing", "moves"), [("work", ["next"]), ("team", ["current"])])
def test_a_calendar_that_fails_first_at_the_click_is_left_out_by_the_second_one(zone, world, longer, failing, moves):
    """Nothing is sent or moved by an old read, and nobody is kept from staying longer by it."""
    read, moved = {"UTC": ("09:56", "10:05"), "Europe/Berlin": ("10:56", "11:05")}[zone]
    world.events[1] = swapped(world.events[1], "bo@example.com")
    item, draft = ask(world, "extend")
    world.failing = {failing}
    later(world, 3)
    asked = approve(world, item, draft).json()
    assert (asked["error"], asked["object"]["target"], longer()) == (without(failing), item["target"], ([], []))
    alone = "current keeps its time in the calendar" if failing == "work" else "next isn't told"
    assert f'Without the calendar "{failing}": it can\'t be read since {read}.\nSo {alone}.' in asked["draft"]["text"]
    verb = "starts" if failing == "work" else "ends"
    assert f"{moves[0]} {verb} at {moved} in the calendar" in asked["draft"]["text"]
    assert approve(world, asked["object"], asked["draft"]).json()["object"]["target"] > item["target"]
    told, changed = longer()
    assert (len(told), changed) == (1 if failing == "work" else 0, moves)


# ------------------------------------------------------------------------ a stay-longer that goes out without a preview


@pytest.fixture
def plain(world, longer):
    """The next meeting is another person's: by the standing yes a stay-longer goes out at once; what went out."""
    ada = Participant(email="ada@example.com")
    world.events[1] = _meeting("next", 0, 30).model_copy(update={"organizer": ada})
    return longer


def line(world: World, minutes: int = 5) -> tuple[dict, dict]:
    """The object, and what the line above "Extend" stands for."""
    item = world.read()
    assert [choice["tells"] for choice in item["choices"] if choice["act"] == "extend"] == [False]
    price = next(price for price in item["prices"] if price["minutes"] == minutes)
    return item, price


def press(world: World, item: dict, price: dict):
    return world.act(item, "extend", minutes=price["minutes"], until=price["until"], key=price["key"])


def shown_instead(answer, error: str) -> tuple[dict, dict]:
    """The preview it shows, with the reason: nothing was made longer."""
    body = answer.json()
    assert (answer.status_code, body["error"], body["sent"]) == (502, error, False), answer.text
    return body["object"], body["draft"]


def test_without_a_preview_it_does_what_the_line_before_the_click_said(world, plain):
    item, price = line(world)
    assert price["says"].startswith('Slack, else mail, to the organiser: "I\'m running 5 min late for next."')
    done = press(world, item, price)
    assert done.status_code == 200, done.text
    assert "draft" not in done.json()
    assert (done.json()["object"]["target"], done.json()["object"]["followed"]) == (price["until"], price["says"])
    assert plain() == ([("ada@example.com", "I'm running 5 min late for next.")], ["current"])


def somebody_else(world: World) -> None:
    world.events[1] = world.events[1].model_copy(update={"organizer": Participant(email="bo@example.com")})


def starts_earlier(world: World) -> None:
    world.events[1] = _meeting("next", -2, 30).model_copy(update={"organizer": world.events[1].organizer})


def ends_earlier(world: World) -> None:
    world.events[0] = _meeting("current", -30, -1, mine=True)


def is_mine_now(world: World) -> None:
    world.events[1] = _meeting("next", 0, 30, mine=True)


def has_a_twin(world: World) -> None:
    world.events.append(_meeting("twin", 0, 45))  # another length: not a copy of the same call


def is_not_mine_now(world: World) -> None:
    world.events[0] = _meeting("current", -30, 0)


CHANGES = [somebody_else, starts_earlier, ends_earlier, is_mine_now, has_a_twin, is_not_mine_now]


@pytest.mark.parametrize("change", CHANGES)
def test_a_line_that_is_no_longer_true_becomes_a_preview(world, plain, change):
    item, price = line(world)
    change(world)

    now, draft = shown_instead(press(world, item, price), CHANGED)

    assert plain() == ([], [])
    assert now["target"] <= item["target"], "not made longer either"
    done = approve(world, now, draft)
    assert (done.status_code, done.json()["sent"]) == (200, True)
    told, moved = plain()
    assert len(told) + len(moved) > 0


@pytest.mark.parametrize("failing", ["work", "team"])
def test_a_calendar_that_fails_first_at_the_click_shows_the_preview(world, plain, failing):
    """Also right after a good read: an approval may use that one, a click that shows nothing may not."""
    item, price = line(world)
    world.failing = {failing}
    now, draft = shown_instead(press(world, item, price), without(failing))
    assert plain() == ([], [])
    assert approve(world, now, draft).status_code == 200, "the second click goes through without it"
    told, moved = plain()
    assert (len(told), moved) == ((1, []) if failing == "work" else (0, ["current"]))


def test_the_same_line_on_two_devices_tells_one_time(world, plain):
    item, price = line(world)
    assert press(world, item, price).status_code == 200
    shown_instead(press(world, item, price), CHANGED)
    assert len(plain()[0]) == 1


def test_after_the_end_the_announced_time_counts(world, plain):
    world.events[1] = _meeting("next", 60, 90)
    world.now = BOUNDARY + timedelta(minutes=1)
    item, price = line(world)
    assert price["says"].startswith("current ends at ")
    later(world, 0.8)
    assert press(world, item, price).json()["object"]["target"] == price["until"] < world.now.timestamp() + 300
    assert plain() == ([], ["current"])


def test_a_line_whose_time_is_over_is_shown_again(world, plain):
    item, price = line(world)
    world.now = BOUNDARY + timedelta(minutes=5)
    answer = press(world, item, price)
    assert answer.status_code >= 400
    assert plain() == ([], [])


def test_a_switch_turned_on_meanwhile_sends_nothing_that_was_not_shown(world, plain, monkeypatch):
    switches = ("HZ_ORG_COUNTDOWN__EXTEND_NOTIFY_SLACK", "HZ_ORG_COUNTDOWN__EXTEND_UPDATES_CALENDAR")
    world.events = world.events[:1]
    for switch in switches:
        monkeypatch.setenv(switch, "false")
    item, price = line(world)
    assert price["says"] == ""
    for switch in switches:
        monkeypatch.setenv(switch, "true")
    shown_instead(press(world, item, price), CHANGED)
    assert plain() == ([], [])


def test_a_line_that_told_somebody_is_not_followed_by_silence(world, plain, monkeypatch):
    item, price = line(world)
    for switch in ("HZ_ORG_COUNTDOWN__EXTEND_NOTIFY_SLACK", "HZ_ORG_COUNTDOWN__EXTEND_UPDATES_CALENDAR"):
        monkeypatch.setenv(switch, "false")
    world.events = [world.events[0]]
    now, draft = shown_instead(press(world, item, price), CHANGED)
    assert draft["text"] == "Nobody is told, and nothing moves."
    assert approve(world, now, draft).json()["object"]["target"] > item["target"]
    assert plain() == ([], [])


def test_with_nobody_to_tell_it_is_made_or_refused_as_ever(world):
    world.events = world.events[:1]
    item, price = line(world)
    world.done(world.read(), "mute", on=True)
    assert press(world, item, price).status_code == 409, "another revision"
    item, price = line(world)
    assert press(world, item, price).json()["object"]["target"] == price["until"]


def test_an_app_from_before_the_line_was_bound_still_makes_it_longer(world, plain):
    item, price = line(world)
    done = world.done(item, "extend", minutes=5)
    assert done["target"] == price["until"]
    assert len(plain()[0]) == 1


def test_the_line_belongs_to_a_stay_longer_and_never_reaches_further(world, plain):
    item, price = line(world)
    whole = {"until": price["until"], "key": price["key"]}
    assert world.act(item, "mute", on=True, **whole).status_code == 400
    assert world.act(item, "extend", minutes=5, until=price["until"]).status_code == 400
    far = next(price for price in item["prices"] if price["minutes"] == 15)
    shown_instead(press(world, item, {**far, "minutes": 5}), CHANGED)
    assert plain() == ([], [])


# ------------------------------------------------------------------------------------ a calendar that always fails


@pytest.fixture
def three(make_kernel, monkeypatch) -> World:
    """The running and the next meeting in two calendars that work, and a third one, `dead`, that never answered."""
    monkeypatch.setenv("HZ_FEATURES", FEATURE)
    found = World(make_kernel, monkeypatch, writes=True, calendars=("work", "team", "dead"))
    found.register()
    found.events = [_meeting("current", -30, 0), _meeting("next", 0, 30)]
    found.held, found.failing = {"next": "team"}, {"dead"}
    return found


def test_a_calendar_that_always_fails_keeps_nobody_from_staying_longer(three):
    item, draft = ask(three, "extend")
    assert draft["text"].endswith('Without the calendar "dead": it can\'t be read.')
    later(three, 2.5)
    sent = approve(three, item, draft)
    assert (sent.status_code, sent.json()["sent"], len(three.mailed)) == (200, True, 1)
    assert sent.json()["object"]["target"] == item["target"] + 300


def test_the_line_before_the_click_names_it_and_one_click_is_enough(three, monkeypatch):
    monkeypatch.setenv("HZ_ORG_COUNTDOWN__EXTEND_NOTIFY_SLACK", "true")
    told: list[str] = []
    for module in (org, _extend_run):
        monkeypatch.setattr(module, "sender", lambda _: lambda to, _text: told.append(to) or True)
    monkeypatch.setattr(org, "in_background", lambda work: work())
    item, price = line(three)
    assert price["says"].startswith("Slack, else mail, to the organiser")
    assert price["without"] == 'Without the calendar "dead": it can\'t be read.'
    done = press(three, item, price)
    assert (done.status_code, done.json()["object"]["target"], len(told)) == (200, price["until"], 1)


SETS = [set(), {"dead"}, {"team"}, {"work", "team", "dead"}]


@pytest.mark.parametrize("slack", [False, True], ids=["mail", "slack"])
@pytest.mark.parametrize("second", SETS, ids=lambda s: "-".join(sorted(s)) or "none")
@pytest.mark.parametrize("first", SETS, ids=lambda s: "-".join(sorted(s)) or "none")
@pytest.mark.parametrize("card", SETS, ids=lambda s: "-".join(sorted(s)) or "none")
def test_whatever_fails_two_clicks_are_enough(three, monkeypatch, card, first, second, slack):  # noqa: PLR0913, PLR0917
    """The card, a click three minutes later, and a second one on what it shows then."""
    monkeypatch.setattr(org, "in_background", lambda work: work())
    if slack:
        monkeypatch.setenv("HZ_ORG_COUNTDOWN__EXTEND_NOTIFY_SLACK", "true")
        for module in (org, _extend_run):
            monkeypatch.setattr(module, "sender", lambda _: lambda *_: True)
    three.failing = set()
    three.read()
    three.failing = card
    item = three.read()
    if next(choice["tells"] for choice in item["choices"] if choice["act"] == "extend"):
        item, draft = ask(three, "extend")
        later(three, 3)
        three.failing = first
        answer = approve(three, item, draft)
    else:
        price = next(price for price in item["prices"] if price["minutes"] == 5)
        later(three, 3)
        three.failing = first
        answer = press(three, item, price)
    if answer.status_code != 200:
        body = answer.json()
        later(three, 0.3)
        three.failing = second
        answer = approve(three, body["object"], body["draft"])
    assert answer.status_code == 200, answer.text
    assert answer.json()["object"]["target"] == item["target"] + 300
    assert len(three.mailed) <= 1


# ------------------------------------------------------------------------------------ nobody knows whether it went out

WARNED = (
    "gws did not answer draft d-1 for 'Salary round' within 30 seconds; it may have happened: look in Google first."
)
MAYBE = "It may have been sent. Look in Sent before you send it again."


@pytest.mark.parametrize(
    ("late", "warning"),
    [(HeinzelError(WARNED), " It may have happened: look in Google first."), (TimeoutError(OUTSIDE), "")],
    ids=["the-connector-warns", "it-breaks"],
)
@pytest.mark.parametrize("act", ["late", "tell", "extend"])
def test_a_message_that_may_be_out_says_where_to_look_and_is_not_sent_again(world, act, late, warning):
    item, draft = ask(world, act)
    world.late = late
    body = approve(world, item, draft).json()
    assert (body["error"], body["sent"], body["unsure"]) == (MAYBE + warning, None, True)
    assert "draft" not in body, "no Send comes back by itself"
    world.late = None
    assert approve(world, body["object"], draft).status_code == 409, "nor does the old button send a second one"
    assert len(world.mailed) == 1
    longer = body["object"]["target"] - item["target"]
    assert longer == (300 if act == "extend" else 0), "the meeting is longer: asking for it again would write again"


def test_not_done_is_said_only_of_what_certainly_did_not_go_out(world):
    item, draft = ask(world, "late")
    world.undrafted = True
    body = approve(world, item, draft).json()
    assert body["error"].startswith("Not done: your mail could not take it.")
    assert (body["sent"], body["unsure"], body["draft"], world.mailed) == (False, False, draft, [])
    world.undrafted = False
    assert approve(world, body["object"], draft).json()["sent"] is True


def test_a_decline_that_may_be_out_says_where_to_look(world):
    item, draft = ask(world, "decline")
    world.refuse = WARNED
    body = approve(world, item, draft).json()
    assert body["error"].startswith("Your answer may have gone out. Look in your calendar before you answer again.")
    assert (body["declined"], body["unsure"], "draft" in body) == (None, True, False)
    assert "Salary" not in body["error"]


# ------------------------------------------------------------------------------------- an answer to an invitation


def epochs(event: Event) -> dict[str, int]:
    return {"start": int(event.start.timestamp()), "end": int(event.end.timestamp())}


def answer(world: World, response: str, **seen: int):
    body = {"event": "next", "response": response, "confirmed": True, **seen}
    return world.client.post("/api/org/calendar-answer", headers=SESSION, json=body)


@pytest.mark.parametrize("response", ["accepted", "tentative", "declined"])
def test_an_invitation_on_a_card_is_not_answered_for_another_time(world, response):
    world.events[1] = world.events[1].model_copy(update={"response": "pending"})
    seen = epochs(world.events[1])
    world.events[1] = _meeting("next", 60, 90).model_copy(update={"response": "pending"})
    shown = answer(world, response, **seen).json()
    assert (shown["written"], shown["moved"], world.declined) == (False, epochs(world.events[1]), [])
    again = answer(world, response, **shown["moved"]).json()
    assert (again["written"], again["moved"], again["checked"], world.declined) == (True, None, True, ["next"])


@pytest.mark.parametrize("response", ["accepted", "tentative", "declined"])
@pytest.mark.parametrize("days", [5, 30, None])
def test_one_shown_for_tomorrow_that_moved_away_is_not_answered(world, response, days):
    """The read around now does not hold it any more: that is an answer too, not a calendar nobody could read."""
    tomorrow = _meeting("next", 1440, 1470).model_copy(update={"response": "pending"})
    world.events[1:] = [] if days is None else [tomorrow]
    if days is not None:
        moved = {name: getattr(tomorrow, name) + timedelta(days=days - 1) for name in ("start", "end")}
        world.events[1] = tomorrow.model_copy(update=moved)
    said = answer(world, response, **epochs(tomorrow))
    assert world.declined == []
    if days == 5:  # among the invitations' days, which this connector is asked for: it reads no event by its id
        assert said.json()["moved"] == epochs(world.events[1])
    else:
        assert said.status_code >= 400
        assert ELSEWHERE in said.text


def test_one_that_is_not_there_while_a_calendar_fails_may_still_be_accepted(world):
    tomorrow = _meeting("next", 1440, 1470).model_copy(update={"response": "pending"})
    world.events[1] = tomorrow
    world.failing = {"team"}
    assert answer(world, "accepted", **epochs(tomorrow)).status_code == 200, "nobody knows that it moved"


def test_a_decline_on_a_card_needs_a_calendar_read_just_now(world):
    world.read()
    world.failing = {"team"}
    later(world, 3)
    refused = answer(world, "declined")
    assert UNREAD in refused.text
    assert world.declined == []
    assert answer(world, "accepted").status_code == 200, "the calendar takes it or refuses it itself (ADR 0181)"


def test_the_sentences_are_plain() -> None:
    for words in (UNREAD, without("Team"), CHANGED, MOVED):
        assert words.endswith(".")
        assert "Nothing was" in words
    assert timedelta(minutes=2) == _steady.FRESH


@pytest.mark.parametrize("by_id", [False, True], ids=["without-event", "with-event"])
@pytest.mark.parametrize("fails", ["its-calendar", "all"])
@pytest.mark.parametrize("moved", [False, True], ids=["as-it-was", "moved"])
@pytest.mark.parametrize("minutes", [1, 3, 60])
def test_a_decline_needs_a_calendar_read_just_now_however_it_is_looked_up(  # noqa: PLR0913, PLR0917
    make_kernel, monkeypatch, by_id, fails, moved, minutes
):
    """A connector without `event()` leaves out what it can't read, and "not found" was taken for "read"."""
    monkeypatch.setenv("HZ_FEATURES", FEATURE)
    world = World(make_kernel, monkeypatch, writes=True, calendars=("work", "team"))
    world.register()
    invited = _meeting("next", 60, 90).model_copy(update={"response": "pending"})
    world.events, world.held = [_meeting("current", -30, 0), invited], {"next": "team"}
    seen = epochs(invited)
    world.read()  # the last good read
    if by_id:

        def event(_self, _event):
            msg = "this calendar does not answer"
            raise HeinzelError(msg)

        monkeypatch.setattr(world.calendar, "event", event, raising=False)
    if moved:
        world.events[1] = _meeting("next", 240, 270).model_copy(update={"response": "pending"})
    world.unreadable = fails == "all"
    world.failing = {"team"} if fails == "its-calendar" else set()
    later(world, minutes)
    got = answer(world, "declined", **seen)
    recent = minutes < 2  # as an approval does
    assert (got.status_code == HTTPStatus.OK, bool(world.declined)) == (recent, recent), got.text
