"""A Stop counts from the moment it is pressed: while hz prepares, waits, thinks, uses a tool or writes."""

import asyncio
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models.function import AgentInfo, FunctionModel

from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._stop_now import NOTHING_YET, run_answer
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_pace import TurnPace
from heinzel.modules.heinzel._turn_stop import STOP
from heinzel.testing._timing import scaled
from tests.unit.modules.long_turn_test import desk, look, say, size  # noqa: F401 - fixtures
from tests.unit.modules.turn_stop_test import hammer, hangs  # noqa: F401 - fixtures
from tests.unit.modules.user_chat_plugin_test import Models, Plugin

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

AT_ONCE = 1.0
"""What the end after a Stop may take on a busy test machine, in seconds; a person waits a tenth of that."""


@pytest.fixture
def run(desk):  # noqa: F811
    """Answer a message on another thread as the page's own request does; the test's thread is the person's."""
    with ThreadPoolExecutor(3) as pool:

        def start(request: str, text: str = "Do the long thing", *, sent: bool = False):
            if not sent:
                desk.crud.accept(desk.session, MessageRequest(request_id=request, text=text))

            def answer():
                with desk.current.local("cli"):
                    return run_answer(desk.chat.answer(desk.session, request)).message

            return pool.submit(answer)

        yield start


def answers(desk, text: str) -> None:  # noqa: F811
    desk.respond = lambda _messages, info: say(info, text)
    desk.chat._models = Models(
        Plugin(
            model_factory=lambda name: FunctionModel(
                lambda messages, info: (desk.asked.append(info), desk.respond(messages, info))[1], model_name=name
            )
        )
    )


def replies(desk):  # noqa: F811
    return [message for message in desk.crud.snapshot(desk.session).messages if message.role == "assistant"]


def test_a_stop_while_hz_prepares_asks_no_ai_and_does_not_wait_for_the_preparation(desk, run, monkeypatch):  # noqa: F811
    answers(desk, "Never said.")
    preparing, go = threading.Event(), threading.Event()
    chosen = desk.chat.plugin_selected

    def slow(*args):
        preparing.set()
        go.wait(scaled(5))
        return chosen(*args)

    monkeypatch.setattr(desk.chat, "plugin_selected", slow)
    reply = run("long")
    assert preparing.wait(scaled(5))
    begun = time.monotonic()
    said = desk.chat.stop(desk.session, "long")
    message = reply.result(scaled(5))
    assert time.monotonic() - begun < scaled(AT_ONCE)
    assert not go.is_set()
    assert said.answer == message
    assert (message.text, message.status, message.ending) == (NOTHING_YET, "interrupted", "stopped")
    go.set()
    monkeypatch.setattr(desk.chat, "plugin_selected", chosen)
    answers(desk, "Going on.")
    assert run("next", "Go on").result(scaled(5)).text == "Going on."
    assert len(desk.asked) == 1  # the stopped one never asked
    assert desk.chat.turn_state(desk.session, "long").status == "completed"


def test_a_stop_before_anybody_answers_is_the_answer(desk, run):  # noqa: F811
    answers(desk, "Never said.")
    desk.crud.accept(desk.session, MessageRequest(request_id="long", text="Do it"))
    said = desk.chat.stop(desk.session, "long")
    assert said.answer.ending == "stopped"
    assert run("long", sent=True).result(scaled(5)) == said.answer  # the page's request comes a moment later
    assert desk.asked == []
    assert [event.kind for event in desk.events("interactive.started")] == []
    again = desk.chat.stop(desk.session, "long")
    assert (again.stopping, again.answer) == (False, said.answer)
    assert len(replies(desk)) == 1


def test_a_stop_while_the_message_waits_for_another_answer_ends_only_that_message(desk, run, hammer):  # noqa: F811
    begun, go, done = hammer
    first = run("first")
    assert begun.wait(scaled(5))
    desk.chat.stop(desk.session, "first")  # it changes something: that ends first, and the next message waits for it
    second = run("second", "And then this")
    time.sleep(scaled(0.2))
    assert not second.done()
    said = desk.chat.stop(desk.session, "second")
    assert said.answer.ending == "stopped"
    assert second.result(scaled(5)) == said.answer
    assert not first.done()
    go.set()
    assert first.result(scaled(5)).ending == "stopped"
    assert done == [{"page": 1}]


def test_a_message_right_after_a_stop_waits_for_the_change_and_is_answered(desk, run, hammer):  # noqa: F811
    begun, go, _done = hammer
    first = run("first")
    assert begun.wait(scaled(5))
    said = desk.chat.stop(desk.session, "first")
    assert (said.stopping, said.answer) == (True, None)
    assert said.finishing == ["Look at one page on the desk"]
    assert desk.chat.turn_state(desk.session, "first").stopping
    answers(desk, "On to the next.")
    second = run("second", "Now this instead")
    go.set()
    assert first.result(scaled(5)).ending == "stopped"
    assert second.result(scaled(5)).text == "On to the next."


def test_a_stop_while_it_thinks_brings_the_end_back_with_it(desk, run):  # noqa: F811
    thinking = threading.Event()
    hangs(desk, thinking, after=0)
    reply = run("long")
    assert thinking.wait(scaled(5))
    begun = time.monotonic()
    said = desk.chat.stop(desk.session, "long")
    assert time.monotonic() - begun < scaled(AT_ONCE)
    assert said.answer == reply.result(scaled(5))
    assert said.answer.text == NOTHING_YET
    assert len(desk.events(STOP)) == 1


def test_the_next_message_right_after_the_stop_is_never_refused(desk, run):  # noqa: F811
    for number in range(3):
        thinking = threading.Event()
        hangs(desk, thinking, after=0)
        desk.asked.clear()
        reply = run(f"long-{number}")
        assert thinking.wait(scaled(5))
        assert desk.chat.stop(desk.session, f"long-{number}").answer.ending == "stopped"
        answers(desk, "Going on.")
        assert run(f"next-{number}", "Go on").result(scaled(5)).text == "Going on."
        assert reply.result(scaled(5)).ending == "stopped"


@pytest.mark.parametrize("after", [0.0, 0.001, 0.003, 0.01, 0.03])
def test_a_stop_in_the_moment_the_answer_ends_leaves_one_whole_answer(desk, run, after):  # noqa: F811
    answers(desk, "Here it is.")
    reply = run("quick")
    time.sleep(after)
    said = desk.chat.stop(desk.session, "quick")
    message = reply.result(scaled(5))
    assert said.answer == message
    assert message.ending in {None, "stopped"}
    assert message.text in {"Here it is.", NOTHING_YET}
    assert (message.text == "Here it is.") is (message.ending is None)
    assert replies(desk) == [message]


def test_two_stops_at_once_from_two_devices_are_one_end(desk, run):  # noqa: F811
    thinking = threading.Event()
    hangs(desk, thinking, after=0)
    reply = run("long")
    assert thinking.wait(scaled(5))

    def press():
        with desk.current.local("cli"):
            return desk.chat.stop(desk.session, "long").answer

    with ThreadPoolExecutor(2) as pool:
        both = [pool.submit(press) for _ in range(2)]
        assert [each.result(scaled(5)) for each in both] == [reply.result(scaled(5))] * 2
    assert len(desk.events(STOP)) == 1


def test_another_process_that_answers_hears_the_stop_too(desk, run, monkeypatch):  # noqa: F811
    from heinzel.modules.heinzel import _stop_now

    thinking = threading.Event()
    hangs(desk, thinking, after=0)
    reply = run("long")
    assert thinking.wait(scaled(5))
    monkeypatch.setattr(_stop_now, "_hears", {})  # as the terminal sees it: nothing of the server's memory
    said = desk.chat.stop(desk.session, "long")
    assert said.answer == reply.result(scaled(5))
    assert said.answer.ending == "stopped"


def test_the_ai_hears_that_the_stopped_question_was_stopped(desk, run):  # noqa: F811
    from tests.unit.modules.turn_stop_test import told

    desk.crud.accept(desk.session, MessageRequest(request_id="long", text="Order the flowers"))
    desk.chat.stop(desk.session, "long")

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        desk.sent.append(messages)
        return say(info, "Fine.")

    desk.chat._models = Models(Plugin(model_factory=lambda name: FunctionModel(respond, model_name=name)))
    assert run("next", "What now?").result(scaled(5)).text == "Fine."
    asked, answered, *_ = [line for line in told(desk) if line["role"] != "system"]
    assert (asked["role"], asked["text"]) == ("user", "Order the flowers")
    assert answered == {"role": "assistant", "text": NOTHING_YET, "ended_early": "stopped"}


def test_a_card_that_waits_for_a_yes_stays_and_can_be_answered_after_the_stop(desk, run):  # noqa: F811
    from heinzel.modules.heinzel._job_journal import JobJournal
    from tests.unit.modules.heinzel_job_operations_test import CLOCK

    thinking, journal = threading.Event(), JobJournal(desk.crud)
    hangs(desk, thinking, after=0)
    reply = run("long")
    assert thinking.wait(scaled(5))
    ask = journal.ask(desk.session, CLOCK, by="heinzel")
    assert desk.chat.stop(desk.session, "long").answer == reply.result(scaled(5))
    assert [each.ask_id for each in journal.standing(desk.session).asks] == [ask.ask_id]
    journal.answer(desk.session, ask.ask_id, ask.digest, yes=False)
    assert journal.standing(desk.session).asks == []


def test_a_change_still_gets_its_time_after_the_stop(desk, run, hammer):  # noqa: F811
    begun, go, done = hammer
    desk.chat.pace = lambda: TurnPace(write_seconds=5)
    reply = run("long")
    assert begun.wait(scaled(5))
    asked = time.monotonic()
    assert desk.chat.stop(desk.session, "long").answer is None
    assert time.monotonic() - asked < scaled(1)  # the page can say at once what is finished first
    go.set()
    assert "Done:\n\n- desk look" in reply.result(scaled(5)).text
    assert done == [{"page": 1}]
    assert interactive_turn_id("long") == desk.chat.stop(desk.session, "long").answer.turn_id


def test_the_end_of_an_answer_waits_for_no_thread_that_nobody_needs():
    go = threading.Event()

    async def answer() -> str:
        waits = asyncio.create_task(asyncio.to_thread(go.wait, scaled(5)))
        await asyncio.sleep(0.01)  # unscaled: the thread has begun
        waits.cancel()
        return "over"

    begun = time.monotonic()
    assert run_answer(answer()) == "over"
    assert time.monotonic() - begun < scaled(1)
    go.set()


def test_a_program_that_does_not_end_when_asked_is_ended_at_once():
    from heinzel.kernel import run_bounded_process
    from heinzel.modules.heinzel._claude_subscription_model import _run_cancelable

    stubborn = (
        "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('up', flush=True); time.sleep(60)"
    )

    async def stopped() -> float:
        up = threading.Event()
        options = {"input": None, "cwd": None, "env": {}, "timeout": 60, "on_line": lambda _line: up.set()}
        waits = asyncio.create_task(_run_cancelable(run_bounded_process, [sys.executable, "-c", stubborn], **options))
        assert await asyncio.to_thread(up.wait, scaled(5))
        begun = time.monotonic()
        waits.cancel()
        await asyncio.wait({waits}, timeout=scaled(5))
        assert waits.cancelled()
        return time.monotonic() - begun

    assert run_answer(stopped()) < scaled(AT_ONCE)
