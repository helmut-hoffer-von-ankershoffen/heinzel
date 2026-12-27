"""Messages written while a Heinzel works are answered after it also when no page is open any more (ADR 0157)."""

import threading
import time

import pytest
from pydantic_ai.exceptions import ModelHTTPError

from heinzel import HeinzelError
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _next_in_line
from heinzel.modules.heinzel._next_in_line import hand_on
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._stop_now import run_answer
from heinzel.services.core import _held_work
from heinzel.testing import scaled
from tests.unit.modules.long_turn_test import desk, say, size  # noqa: F401 - fixtures
from tests.unit.modules.why_unanswered_test import told

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.fixture(autouse=True)
def soon(monkeypatch):
    monkeypatch.setattr(_next_in_line, "PAGE_ASKS", 0.05)
    monkeypatch.setattr(_next_in_line, "WAIT", 0.05)


@pytest.fixture
def phone(desk, monkeypatch):  # noqa: F811
    """A page of the person, whose sign-in counts for what it wrote."""
    monkeypatch.setattr(_next_in_line, "APPS", _next_in_line.APPS | {"cli"})
    desk.respond = lambda messages, info: say(info, f"Answer {len(desk.sent)}")
    return desk


def write(desk, *requests: str) -> None:  # noqa: F811
    for request in requests:
        desk.crud.accept(desk.session, MessageRequest(request_id=request, text=f"Say {request}", when_busy="follow_up"))


def answer(desk, request: str) -> threading.Thread | None:  # noqa: F811
    """As `answer-chat` does it; the page is closed afterwards."""
    return hand_on(desk.chat, desk.crud, run_answer(desk.chat.answer(desk.session, request)))


def said(desk) -> list[str]:  # noqa: F811
    return [item.text for item in desk.crud.snapshot(desk.session).messages if item.role == "assistant"]


def test_all_that_waits_is_answered_in_its_order_without_a_page(phone):
    write(phone, "first", "second", "third")
    answer(phone, "first").join(scaled(30))
    assert said(phone) == ["Answer 1", "Answer 2", "Answer 3"]
    assert len(phone.sent) == 3


def test_nobody_watches_an_answer_that_hz_began(phone, monkeypatch):
    watched, dispatch = [], phone.chat.dispatch

    def seen(*args, attended, **more):
        watched.append(attended)
        return dispatch(*args, attended=attended, **more)

    monkeypatch.setattr(phone.chat, "dispatch", seen)
    write(phone, "first", "second")
    with calling(Caller("person", "web-session", attended=True)):
        answer(phone, "first").join(scaled(30))
    assert watched == [True, False]
    assert said(phone) == ["Answer 1", "Answer 2"]


def test_nothing_begins_when_nothing_waits(phone):
    write(phone, "first")
    assert answer(phone, "first") is None


def test_an_open_page_asks_itself(phone, monkeypatch):
    monkeypatch.setattr(_next_in_line, "PAGE_ASKS", 20.0)
    write(phone, "first", "second")
    waits = answer(phone, "first")
    run_answer(phone.chat.answer(phone.session, "second"))
    waits.join(scaled(5))
    assert not waits.is_alive()
    assert len(phone.sent) == 2


def test_it_waits_while_something_else_works_in_the_conversation(phone):
    write(phone, "first", "second")
    first = run_answer(phone.chat.answer(phone.session, "first"))
    with phone.crud.repository.main_writer(phone.session):
        waits = hand_on(phone.chat, phone.crud, first)
        time.sleep(scaled(0.3))
        assert waits.is_alive()
        assert len(phone.sent) == 1
    waits.join(scaled(30))
    assert said(phone) == ["Answer 1", "Answer 2"]


def test_after_a_stop_the_person_says_what_comes_next(phone):
    write(phone, "first", "second")
    phone.chat.stop(phone.session, "first")
    assert phone.crud.snapshot(phone.session).messages[-1].ending == "stopped"
    assert answer(phone, "first") is None


def test_a_terminal_ends_with_its_own_answer(desk):  # noqa: F811
    desk.respond = lambda _messages, info: say(info, "Done")
    write(desk, "first", "second")
    assert answer(desk, "first") is None


def test_an_answer_that_cannot_begin_leaves_the_message_as_it_is(phone, monkeypatch):
    write(phone, "first", "second")
    first = run_answer(phone.chat.answer(phone.session, "first"))

    async def refuses(_session, _request):
        msg = "Your AI is signed out"
        raise HeinzelError(msg)

    monkeypatch.setattr(phone.chat, "answer", refuses)
    hand_on(phone.chat, phone.crud, first).join(scaled(10))
    assert said(phone) == ["Answer 1"]
    assert told(phone, "second") == ("pending", "Your AI is signed out"), "no page heard it, so the next one reads it"


@pytest.mark.parametrize("press", ["data-answer-a", "search-answer-a"])
def test_a_yes_for_once_waits_for_its_person_and_holds_up_what_is_behind_it(phone, press):
    write(phone, "first", press, "third")
    assert answer(phone, "first") is None
    assert len(phone.sent) == 1


def test_what_another_heinzel_wrote_in_the_persons_place_waits_for_them(phone):
    write(phone, "first")
    with calling(Caller("heinzel", "other", session="other")):
        write(phone, "second")
    assert answer(phone, "first") is None


def test_an_answer_that_failed_leaves_the_others_waiting(phone):
    def fails(_messages, _info):
        raise ModelHTTPError(503, "scripted")

    phone.respond = fails
    write(phone, "first", "second")
    assert answer(phone, "first") is None
    assert phone.chat.turn_state(phone.session, "second").status == "pending"


def test_one_that_is_taken_back_meanwhile_does_not_hold_up_the_next(phone, monkeypatch):
    monkeypatch.setattr(_next_in_line, "PAGE_ASKS", 1.0)
    write(phone, "first", "second", "third")
    waits = answer(phone, "first")
    phone.chat.stop(phone.session, "second")
    waits.join(scaled(30))
    assert said(phone)[-1] == "Answer 2"
    assert phone.chat.turn_state(phone.session, "third").status == "completed"


def test_a_look_that_fails_does_not_take_the_answer_away(phone, monkeypatch):
    write(phone, "first", "second")

    def broken(*_args):
        msg = "The journal is damaged"
        raise HeinzelError(msg)

    monkeypatch.setattr(_next_in_line, "next_after", broken)
    assert answer(phone, "first") is None


def test_an_update_and_a_stop_know_of_the_answer_hz_began(phone):
    running, seen = [0], []

    def counts(by):
        running[0] += by

    def respond(_messages, info):
        seen.append(running[0])
        return say(info, "Done")

    phone.respond = respond
    write(phone, "first", "second")
    token = _held_work.WORK.set((lambda: counts(1), lambda: counts(-1)))
    try:
        assert not answer(phone, "first").daemon
        _held_work.wait()
    finally:
        _held_work.WORK.reset(token)
    assert seen == [0, 1]
    assert running == [0]
    assert said(phone) == ["Done", "Done"]


def test_without_room_for_another_thread_nothing_is_held(phone, monkeypatch):
    running = []
    write(phone, "first", "second")
    first = run_answer(phone.chat.answer(phone.session, "first"))

    def full(_thread):
        msg = "can't start new thread"
        raise RuntimeError(msg)

    token = _held_work.WORK.set((lambda: running.append(1), running.pop))
    try:
        with monkeypatch.context() as no_room:
            no_room.setattr(threading.Thread, "start", full)
            assert hand_on(phone.chat, phone.crud, first) is None
    finally:
        _held_work.WORK.reset(token)
    assert running == []
    _held_work.wait()
