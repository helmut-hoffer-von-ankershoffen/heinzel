"""After a start hz answers what the person had written and nobody had begun to answer (ADR 0157)."""

import threading
from datetime import UTC, datetime, timedelta

import pytest
from pydantic_ai.exceptions import ModelHTTPError

from heinzel import HeinzelError
from heinzel.modules.heinzel import _next_in_line, _taken_up
from heinzel.modules.heinzel._job_records import STARTED
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._stop_now import run_answer
from heinzel.modules.heinzel._taken_up import TakenUp, left_waiting
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.services.core import _held_work
from heinzel.testing import scaled
from tests.unit.modules.long_turn_test import desk, say, size  # noqa: F401 - fixtures
from tests.unit.modules.why_unanswered_test import told

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.fixture
def phone(desk, monkeypatch):  # noqa: F811
    """A page of the person, whose sign-in counts for what it wrote; hz then looks without waiting."""
    monkeypatch.setattr(_next_in_line, "PAGE_ASKS", 0.05)
    monkeypatch.setattr(_taken_up, "PAGE_COMES", 0.0)
    monkeypatch.setattr(_taken_up, "PAGE_ASKS", 0.05)
    for module in (_next_in_line, _taken_up):
        monkeypatch.setattr(module, "APPS", _next_in_line.APPS | {"cli"})
    desk.respond = lambda _messages, info: say(info, f"Answer {len(desk.sent)}")
    return desk


def write(desk, *requests: str) -> None:  # noqa: F811
    for request in requests:
        desk.crud.accept(desk.session, MessageRequest(request_id=request, text=f"Say {request}", when_busy="follow_up"))


def starts(desk) -> None:  # noqa: F811
    """As after a start of hz: nobody in particular is there."""
    with desk.current.using(None):
        TakenUp(desk.chat, desk.crud, desk.current).look().join(scaled(30))


def said(desk) -> list[str]:  # noqa: F811
    return [item.text for item in desk.crud.snapshot(desk.session).messages if item.role == "assistant"]


def test_all_that_waited_is_answered_in_its_order(phone):
    write(phone, "first", "second")
    starts(phone)
    assert said(phone) == ["Answer 1", "Answer 2"]


def test_nobody_watches_it_and_the_owner_asks(phone, monkeypatch):
    seen, dispatch = [], phone.chat.dispatch

    def spy(*args, **more):
        seen.append((phone.current.context().authentication, more.get("attended", False)))
        return dispatch(*args, **more)

    monkeypatch.setattr(phone.chat, "dispatch", spy)
    write(phone, "first")
    starts(phone)
    assert seen == [("daemon", False)]


def test_an_update_waits_for_it(phone):
    running, seen = [], []

    def respond(_messages, info):
        seen.append(list(running))
        return say(info, "Done")

    phone.respond = respond
    write(phone, "first")
    token = _held_work.WORK.set((lambda: running.append(1), running.pop))
    try:
        starts(phone)
    finally:
        _held_work.WORK.reset(token)
    assert seen == [[1]]
    assert running == []


def test_an_ai_that_failed_leaves_the_others_waiting(phone):
    def fails(_messages, _info):
        raise ModelHTTPError(503, "scripted")

    write(phone, "first", "second")
    respond, phone.respond = phone.respond, fails
    run_answer(phone.chat.answer(phone.session, "first"))
    phone.respond = respond
    starts(phone)
    assert phone.chat.turn_state(phone.session, "second").status == "pending"


def test_one_that_cannot_begin_says_why_to_the_next_page(phone, monkeypatch):
    async def refuses(*_args, **_more):
        msg = "Your AI is signed out"
        raise HeinzelError(msg)

    write(phone, "first")
    monkeypatch.setattr(phone.chat, "dispatch", refuses)
    starts(phone)
    assert told(phone, "first") == ("pending", "Your AI is signed out")


def test_a_page_that_asks_in_that_moment_comes_first(phone, monkeypatch):
    write(phone, "first")
    monkeypatch.setattr(_taken_up.time, "sleep", lambda _seconds: page_asks())
    asked = []

    def page_asks():
        if threading.current_thread().name == "hz-taken-up" and not asked:
            asked.append(True)
            with phone.current.local("cli"):
                run_answer(phone.chat.answer(phone.session, "first"))

    starts(phone)
    assert asked == [True]
    assert said(phone) == ["Answer 1"]


def test_what_was_written_after_a_stop_is_a_new_wish(phone):
    write(phone, "first")
    phone.chat.stop(phone.session, "first")
    write(phone, "second")
    starts(phone)
    assert said(phone)[-1] == "Answer 1"


def test_what_waited_before_a_stop_still_waits_when_more_is_written(phone):
    write(phone, "first", "second")
    phone.chat.stop(phone.session, "first")
    write(phone, "third")
    starts(phone)
    assert phone.chat.turn_state(phone.session, "second").status == "pending"
    assert phone.chat.turn_state(phone.session, "third").status == "pending"


def test_the_report_of_a_job_after_a_stop_does_not_begin_what_still_waits(phone):
    write(phone, "first", "second")
    phone.chat.stop(phone.session, "first")
    run = {"job_id": "job-letters", "title": "Letters", "meant_for": None, "until": "2126-12-26T12:00:00+00:00"}
    stopped = next(each for each in phone.crud.snapshot(phone.session).messages if each.role == "assistant")
    turn = interactive_turn_id("run-1")
    report = stopped.model_copy(update={"id": "report", "text": "All sorted.", "turn_id": turn, "ending": None})
    with phone.crud.repository.control_writer(phone.session) as writer:  # a job doesn't wait for what waits here
        writer.append(STARTED, key="run-1", data=run)
        body = immutable_body(writer, "reply", report.model_dump(mode="json"), control=True)
        data = {"message_id": "report", **body.model_dump(mode="json")}
        writer.append("message.replied", key=turn, turn=turn, data=data)
    assert phone.crud.snapshot(phone.session).messages[-1].job_run is not None
    starts(phone)
    assert phone.chat.turn_state(phone.session, "second").status == "pending"


def test_a_yes_for_once_waits_for_its_person(phone):
    write(phone, "data-answer-a")
    starts(phone)
    assert said(phone) == []


def test_what_was_answered_is_not_answered_again(phone):
    write(phone, "first")
    run_answer(phone.chat.answer(phone.session, "first"))
    starts(phone)
    assert said(phone) == ["Answer 1"]


def test_what_waited_longer_than_a_day_stays(phone):
    write(phone, "first")
    now = datetime.now(UTC)
    assert left_waiting(phone.crud, phone.session, now + timedelta(hours=23)) == "first"
    assert left_waiting(phone.crud, phone.session, now + timedelta(hours=25)) is None


def test_behind_an_answer_that_was_cut_off_the_person_decides(phone):
    write(phone, "first", "second")
    with phone.crud.repository.control_writer(phone.session) as writer:
        turn = interactive_turn_id("first")
        writer.append("interactive.started", key=turn, turn=turn, data={"message_id": "first"})
    starts(phone)
    assert said(phone) == []


def test_after_a_stop_nothing_is_taken_up(phone):
    write(phone, "first", "second")
    phone.chat.stop(phone.session, "first")
    starts(phone)
    assert len(said(phone)) == 1


def test_only_what_an_app_of_the_person_sent_is_taken_up(phone, monkeypatch):
    monkeypatch.setattr(_taken_up, "APPS", frozenset({"web-session"}))
    write(phone, "first")
    starts(phone)
    assert said(phone) == []


def test_an_archived_one_stays_silent(phone):
    write(phone, "first")
    phone.crud.retire(phone.session, "retires")
    starts(phone)
    assert said(phone) == []
