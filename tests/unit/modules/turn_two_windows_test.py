"""Two windows, or a computer and a phone, send at the same moment: both get their answer, one after the other."""

import threading
import time

import pytest

from heinzel.modules.heinzel import _behind_a_run, _stop_now
from heinzel.testing import process_hang, scaled
from tests.unit.modules.heinzel_message_test import crew  # noqa: F401 - a fixture
from tests.unit.modules.long_turn_test import say
from tests.unit.modules.turn_after_a_run_test import Home, home, state  # noqa: F401 - a fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.fixture
def slow(home, monkeypatch):  # noqa: F811 - the fixture
    """The AI answers as soon as `goes_on` is set."""

    def model(messages, info):
        home.asked.append(str(messages))
        home.at_work.set()
        home.goes_on.wait(process_hang())
        return say(info, f"Answer {len(home.asked)}")

    monkeypatch.setattr(home, "model", model, raising=False)
    return home


def begun(home: Home, page) -> None:  # noqa: F811 - the class's own name for it
    assert home.at_work.wait(process_hang()), page.failed


def test_a_message_from_a_second_window_waits_for_the_answer_of_the_first(slow):
    slow.write("first")
    first = slow.page("first")
    begun(slow, first)
    slow.write("second")
    second = slow.page("second")
    time.sleep(scaled(0.4))
    assert second.is_alive(), second.failed
    slow.goes_on.set()
    assert (first.end(), second.end()) == ("Answer 1", "Answer 2")


@pytest.mark.parametrize("ahead", ["second", "first"])
def test_two_that_ask_at_the_same_moment_are_answered_in_the_order_they_were_sent(slow, ahead):
    slow.goes_on.set()
    slow.write("first", "second")
    pages = {ahead: slow.page(ahead)}
    time.sleep(scaled(0.1))
    other = "first" if ahead == "second" else "second"
    pages[other] = slow.page(other)
    assert (pages["first"].end(), pages["second"].end()) == ("Answer 1", "Answer 2")


def test_many_at_once_each_get_one_answer(slow):
    slow.goes_on.set()
    names = [f"wish-{each}" for each in range(5)]
    slow.write(*names)
    pages = [slow.page(each) for each in reversed(names)]
    assert sorted(page.end() for page in pages) == [f"Answer {each}" for each in range(1, 6)]
    assert len(slow.asked) == 5


def test_an_answer_that_ends_while_a_later_one_looks_lets_the_one_between_go_first(slow, monkeypatch):
    """The third window saw the first answer at work, which ends before it asks whether it still runs."""
    looks, ended = _behind_a_run.record_and_running, threading.Event()
    slow.write("first")
    first = slow.page("first")
    begun(slow, first)

    def ends_first(*asked):
        if not ended.is_set():
            slow.goes_on.set()
            first.join(process_hang())
            ended.set()
        return looks(*asked)

    monkeypatch.setattr(_behind_a_run, "record_and_running", ends_first)
    slow.write("second", "third")
    third = slow.page("third")
    assert ended.wait(process_hang()), third.failed
    time.sleep(scaled(0.3))
    assert third.is_alive(), third.failed
    second = slow.page("second")
    assert (first.end(), second.end(), third.end()) == ("Answer 1", "Answer 2", "Answer 3")


def test_the_same_message_asked_for_twice_is_answered_once_and_both_read_it(slow):
    slow.write("first")
    first = slow.page("first")
    begun(slow, first)
    again = slow.page("first")
    time.sleep(scaled(0.3))
    slow.goes_on.set()
    assert first.end() == again.end() == "Answer 1"
    assert len(slow.asked) == 1


def test_words_sent_in_between_that_no_step_read_do_not_refuse_the_other_window(slow):
    """The window of `between` asks for it when the first answer is there; the second window only waits that long."""
    slow.write("first")
    first = slow.page("first")
    begun(slow, first)
    slow.write("between", when_busy="steer")
    slow.write("second")
    second = slow.page("second")
    slow.goes_on.set()
    first.end()
    between = slow.page("between")
    between.end()
    second.end()
    assert state(slow, "second").status == "completed"


def test_one_that_nobody_asks_for_is_named_in_plain_words(slow, monkeypatch):
    monkeypatch.setattr(_behind_a_run, "ASKS_WITHIN", _behind_a_run.timedelta(0))
    slow.goes_on.set()
    slow.write("first", "second")
    second = slow.page("second")
    second.join(process_hang())
    assert "An earlier message has no answer yet. Try it again or leave it" in str(second.failed)


def test_a_conversation_that_stays_busy_says_so_in_plain_words(slow, monkeypatch):
    """Something else holds it, and it is no answer: the request gives up with words a person understands."""
    monkeypatch.setattr(_behind_a_run, "LETS_GO", 0.2)
    monkeypatch.setattr(_stop_now, "_PUTS_AWAY", 0.2)
    slow.write("first")
    held, over = threading.Event(), threading.Event()

    def holds() -> None:
        with slow.user.local("web-session"), slow.crud.repository.main_writer(slow.session):
            held.set()
            over.wait(process_hang())

    holder = threading.Thread(target=holds)
    holder.start()
    assert held.wait(process_hang())
    page = slow.page("first")
    page.join(process_hang())
    over.set()
    holder.join(process_hang())
    assert "another writer" not in str(page.failed)
    assert "Try again in a moment" in str(page.failed)
