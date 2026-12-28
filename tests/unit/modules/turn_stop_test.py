"""A person stops a running answer: it ends at once, keeps what it did, and never cuts a change off in the middle."""

import asyncio
import json
import sqlite3
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, UserPromptPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

from heinzel import HeinzelError
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_pace import TurnPace
from heinzel.modules.heinzel._turn_stop import STOP, StopWatch, TurnWork, ask_to_stop
from heinzel.testing._timing import scaled
from tests.unit.modules.long_turn_test import (  # noqa: F401 - fixtures
    LOOK,
    FakeClaude,
    desk,
    finish,
    look,
    say,
    size,
    time_is_up,
)
from tests.unit.modules.user_chat_plugin_test import Models, Plugin

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def told(desk) -> list[dict]:  # noqa: F811
    """The conversation as the newest request gave it to the model."""
    parts = [part for message in desk.sent[-1] for part in message.parts if isinstance(part, UserPromptPart)]
    return [json.loads(line) for line in str(parts[0].content).split("\n")]


@pytest.fixture
def run(desk):  # noqa: F811 - the fixture
    """Answer a message on another thread, as a server does; the test's own thread is the person's."""
    with ThreadPoolExecutor(1) as pool:

        def start(request: str, text: str = "Do the long thing"):
            desk.crud.accept(desk.session, MessageRequest(request_id=request, text=text))

            def answer():
                with desk.current.local("cli"):
                    return asyncio.run(desk.chat.answer(desk.session, request)).message

            return pool.submit(answer)

        yield start


def hangs(desk, reached: threading.Event, *, after: int = 1):  # noqa: F811
    """A model that looks at `after` pages, then thinks for ever."""

    async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        desk.asked.append(info)
        if len(desk.asked) <= after:
            return look(len(desk.asked))
        reached.set()
        await asyncio.Event().wait()
        raise AssertionError

    desk.chat._models = Models(Plugin(model_factory=lambda name: FunctionModel(respond, model_name=name)))


def test_stop_ends_a_thinking_model_at_once_and_the_next_message_works(desk, run):  # noqa: F811
    thinking = threading.Event()
    hangs(desk, thinking)
    reply = run("long")
    assert thinking.wait(scaled(5))
    begun = time.monotonic()
    said = desk.chat.stop(desk.session, "long")
    assert said.stopping
    message = reply.result(scaled(5))
    assert said.answer == desk.chat.stop(desk.session, "long").answer == message  # a second tap changes nothing
    assert time.monotonic() - begun < scaled(2)
    assert (message.status, message.ending) == ("interrupted", "stopped")
    assert message.text.startswith("You stopped this answer.")
    assert "- desk look" in message.text
    assert len(desk.asked) == 2  # nothing more is asked of the model
    assert len(desk.events(STOP)) == 1
    assert not desk.chat.stop(desk.session, "long").stopping  # it has ended
    desk.respond = lambda _messages, info: say(info, "Going on.")
    desk.chat._models = Models(Plugin(model_factory=lambda name: FunctionModel(desk.respond, model_name=name)))
    assert run("next", "Go on").result(scaled(5)).text == "Going on."


def test_stop_ends_claude_code_and_its_process(desk, run, tmp_path):  # noqa: F811
    thinking = threading.Event()

    def respond(_payload):
        if len(claude.asked) == 1:
            return LOOK, {"page": 1}
        thinking.set()
        return "hang", {}

    claude = FakeClaude(respond)
    claude.attach(desk, tmp_path)
    reply = run("long")
    assert thinking.wait(scaled(5))
    desk.chat.stop(desk.session, "long")
    assert reply.result(scaled(5)).ending == "stopped"
    claude.respond = lambda _payload: finish("Going on.")
    assert run("next").result(scaled(5)).text == "Going on."


def test_what_was_written_stays(desk, run):  # noqa: F811
    written = threading.Event()

    def recorded(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        desk.sent.append(messages)
        return say(info, "The wind.")

    async def stream(messages: list[ModelMessage], info: AgentInfo):
        yield {0: DeltaToolCall(name=info.output_tools[0].name, json_args='{"report": "Done", "summary": "First, ')}
        yield {0: DeltaToolCall(json_args="the wind turned")}
        written.set()
        await asyncio.Event().wait()

    desk.chat._models = Models(
        Plugin(model_factory=lambda name: FunctionModel(stream_function=stream, model_name=name))
    )
    heard: list[str] = []
    desk.chat._emitter = lambda: lambda kind, data: heard.append(str(data.get("text", ""))) if kind == "text" else None
    reply = run("long")
    assert written.wait(scaled(5))
    desk.chat.stop(desk.session, "long")
    message = reply.result(scaled(5))
    assert message.text == "".join(heard) == "First, the wind turned"
    assert message.ending == "stopped"
    # The next turn hears that this is half a sentence, though no tool was used.
    desk.chat._models = Models(Plugin(model_factory=lambda name: FunctionModel(recorded, model_name=name)))
    assert run("next", "What turned?").result(scaled(5)).text == "The wind."
    before = [line for line in told(desk) if line["role"] == "assistant"]
    assert before == [{"role": "assistant", "text": "First, the wind turned", "ended_early": "stopped"}]


@pytest.fixture
def hammer(desk, monkeypatch):  # noqa: F811
    """The desk's one tool as a change that takes as long as the test wants."""
    from heinzel.modules.heinzel import _direct_tools

    begun, go, done = threading.Event(), threading.Event(), []
    original = _direct_tools.TurnToolbox.pydantic_tools

    def tools(self, **kwargs):
        for tool in self.tools:
            if tool.name == "desk_look":
                monkeypatch.setattr(type(tool), "read_only", property(lambda _self: False))
                monkeypatch.setattr(type(tool), "call", slow)
        return original(self, **kwargs)

    def slow(_self, arguments):
        begun.set()
        assert go.wait(scaled(5))
        done.append(arguments)
        return "nailed"

    monkeypatch.setattr(_direct_tools.TurnToolbox, "pydantic_tools", tools)
    desk.respond = lambda _messages, info: look(1)
    return begun, go, done


def test_stop_waits_for_a_change_that_has_begun(desk, run, hammer):  # noqa: F811
    begun, go, done = hammer
    reply = run("long")
    assert begun.wait(scaled(5))
    desk.chat.stop(desk.session, "long")
    assert not done
    with pytest.raises(TimeoutError):
        reply.result(1)  # unscaled: it is still waiting for the change
    go.set()
    message = reply.result(scaled(5))
    assert done == [{"page": 1}]
    assert message.ending == "stopped"
    assert "Done:\n\n- desk look" in message.text


def test_a_change_that_never_comes_back_is_named_and_the_conversation_is_free(desk, run, hammer):  # noqa: F811
    begun, go, done = hammer
    desk.chat.pace = lambda: TurnPace(write_seconds=0.1)
    reply = run("long")
    assert begun.wait(scaled(5))
    desk.chat.stop(desk.session, "long")
    message = reply.result(scaled(5))
    assert not done
    assert "I don't know whether this happened:\n\n- desk look" in message.text
    assert desk.chat.turn_state(desk.session, "long").status == "completed"
    go.set()  # it comes back after all: its end is recorded, and nobody does it again
    until(lambda: desk.events("interactive.tool")[-1].data["status"] == "completed")
    assert done == [{"page": 1}]


def test_a_change_with_an_unknown_end_is_named_under_the_models_own_answer(desk, run, hammer, time_is_up):  # noqa: F811
    begun, go, _done = hammer
    desk.chat.pace = lambda: TurnPace(seconds=90, write_seconds=0.1)
    desk.respond = lambda _messages, info: look(1) if info.function_tools else say(info, "The nail is next.")
    reply = run("long")
    assert begun.wait(scaled(5))
    time_is_up.set()
    message = reply.result(scaled(5))
    go.set()
    assert message.ending == "time"
    assert message.text == "The nail is next.\n\nI don't know whether this happened:\n\n- desk look"


def test_a_read_that_never_comes_back_is_dropped(desk, run, monkeypatch):  # noqa: F811
    from heinzel.services.session import _chat_policy

    begun, go, back = threading.Event(), threading.Event(), threading.Event()

    def slow(_tool, _arguments):
        begun.set()
        go.wait(scaled(5))
        back.set()
        return "late"

    monkeypatch.setattr(_chat_policy.ChatTool, "call", slow)
    desk.respond = lambda _messages, info: look(1)
    reply = run("long")
    assert begun.wait(scaled(5))
    desk.chat.stop(desk.session, "long")
    message = reply.result(scaled(5))
    assert "Nothing was done yet." in message.text
    go.set()
    assert back.wait(scaled(5))
    assert [event.data["status"] for event in desk.events("interactive.tool")] == ["requested"]


def until(met: Callable[[], bool]) -> None:
    deadline = time.monotonic() + scaled(4)
    while not met():
        assert time.monotonic() < deadline
        time.sleep(0.01)  # unscaled: the pause between two looks


def test_a_stop_before_the_turn_begins_counts(desk):  # noqa: F811
    desk.crud.accept(desk.session, MessageRequest(request_id="long", text="Do it"))
    assert desk.chat.stop(desk.session, "long").stopping

    async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        await asyncio.Event().wait()
        raise AssertionError

    desk.chat._models = Models(Plugin(model_factory=lambda name: FunctionModel(respond, model_name=name)))
    message = asyncio.run(desk.chat.answer(desk.session, "long")).message
    assert message.ending == "stopped"


def test_a_server_that_stops_ends_the_turn_with_an_answer(desk, run):  # noqa: F811
    thinking, stopping = threading.Event(), threading.Event()
    hangs(desk, thinking)
    desk.chat._ends = lambda: stopping.is_set
    reply = run("long")
    assert thinking.wait(scaled(5))
    stopping.set()
    message = reply.result(scaled(5))
    assert (message.status, message.ending) == ("interrupted", "restart")
    assert "hz was restarted" in message.text


@pytest.mark.parametrize("ending", ["restart", "stopped"])
def test_a_server_that_stops_never_waits_long_for_a_change(desk, run, hammer, ending):  # noqa: F811
    begun, go, done = hammer
    stopping = threading.Event()
    desk.chat._ends = lambda: stopping.is_set
    desk.chat.pace = lambda: TurnPace(leaving_seconds=0.2)  # a change may still take its minute
    reply = run("long")
    assert begun.wait(scaled(5))
    if ending == "stopped":  # the person's Stop waits for the change already when the server stops as well
        desk.chat.stop(desk.session, "long")
        with pytest.raises(TimeoutError):
            reply.result(1)  # unscaled: it is still waiting for the change
    stopping.set()
    message = reply.result(scaled(5))
    assert not done
    assert (message.status, message.ending) == ("interrupted", ending)
    assert "I don't know whether this happened:\n\n- desk look" in message.text
    assert "Done:" not in message.text
    assert "not done" not in message.text
    assert desk.chat.turn_state(desk.session, "long").status == "completed"
    go.set()


def test_the_wait_for_a_change_is_shorter_than_the_servers_own_limit():
    from heinzel.heads.web._shutdown import RESTART_SECONDS, STOP_SECONDS
    from heinzel.modules.heinzel._long_turn import _LET_GO
    from heinzel.modules.heinzel._turn_stop import LOOK_SECONDS

    longest = LOOK_SECONDS + TurnPace().leaving_seconds + _LET_GO
    assert longest + 1 <= min(STOP_SECONDS, RESTART_SECONDS)  # a second to write the answer down


def test_stop_during_the_closing_answer_ends_that_too(desk, run):  # noqa: F811
    closing = threading.Event()
    desk.chat.pace = lambda: TurnPace(requests=2)

    async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if info.function_tools:
            return look(1)
        closing.set()
        await asyncio.Event().wait()
        raise AssertionError

    desk.chat._models = Models(Plugin(model_factory=lambda name: FunctionModel(respond, model_name=name)))
    reply = run("long")
    assert closing.wait(scaled(5))
    desk.chat.stop(desk.session, "long")
    assert reply.result(scaled(5)).ending == "stopped"


def test_an_old_stop_does_not_end_the_answer_that_is_asked_for_again(desk, run, monkeypatch):  # noqa: F811
    from heinzel.modules.heinzel import _turn_stop

    desk.crud.accept(desk.session, MessageRequest(request_id="long", text="Do the long thing"))
    # An hz before `_stop_now.py` only wrote the wish down, and the turn never began: its access was refused.
    assert ask_to_stop(desk.crud.repository, desk.session, "long", "cli")
    monkeypatch.setattr(_turn_stop, "JUST_BEFORE", 0.0)  # that was a while ago
    thinking = threading.Event()
    hangs(desk, thinking)
    reply = run("long")
    assert thinking.wait(scaled(5))
    assert not desk.chat.turn_state(desk.session, "long").stopping
    with pytest.raises(TimeoutError):
        reply.result(1)  # unscaled: longer than two looks for a wish to stop
    assert desk.chat.stop(desk.session, "long").answer.ending == "stopped"  # a new one counts
    assert reply.result(scaled(5)).ending == "stopped"


@pytest.mark.parametrize("error", [sqlite3.OperationalError("disk I/O error"), RuntimeError("a bug")])
def test_a_look_that_fails_costs_neither_the_answer_nor_the_stop(desk, run, monkeypatch, error):  # noqa: F811
    repo, failed, stays = desk.crud.repository, threading.Event(), threading.Event()
    real = repo.control_indexed_page

    def broken(*args, **kwargs):
        if failed.is_set():
            return real(*args, **kwargs)
        failed.set()
        raise error

    monkeypatch.setattr(repo, "control_indexed_page", broken)

    async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        assert await asyncio.to_thread(failed.wait, scaled(5))
        if stays.is_set():
            await asyncio.Event().wait()
        return say(info, "Here is the answer.")

    desk.chat._models = Models(Plugin(model_factory=lambda name: FunctionModel(respond, model_name=name)))
    assert run("one").result(scaled(5)).text == "Here is the answer."
    failed.clear()
    stays.set()
    reply = run("two")
    assert failed.wait(scaled(5))
    desk.chat.stop(desk.session, "two")
    assert reply.result(scaled(5)).ending == "stopped"


# --- who may ---


def test_an_agent_can_not_stop_an_answer(desk):  # noqa: F811
    desk.crud.accept(desk.session, MessageRequest(request_id="long", text="Do it"))
    with calling(Caller("local-agent", "cli")), pytest.raises(HeinzelError, match="Only the person"):
        desk.chat.stop(desk.session, "long")
    with desk.current.local("mcp-stdio"), pytest.raises(HeinzelError):
        desk.chat.stop(desk.session, "long")
    assert desk.events(STOP) == []


def test_a_message_nobody_sent_and_a_turn_whose_process_is_gone_can_not_be_stopped(desk):  # noqa: F811
    with pytest.raises(HeinzelError, match="no authenticated user-chat origin"):
        desk.chat.stop(desk.session, "never")
    desk.crud.accept(desk.session, MessageRequest(request_id="gone", text="Do it"))
    turn = interactive_turn_id("gone")
    with desk.crud.repository.control_writer(desk.session) as writer:
        writer.append("interactive.started", key=turn, turn=turn, data={"message_id": "gone"})
    assert not desk.chat.stop(desk.session, "gone").stopping
    assert desk.events(STOP) == []


# --- the parts ---


def test_the_watch_reads_only_what_is_new_and_survives_an_index_it_can_not_read(desk, monkeypatch):  # noqa: F811
    repo, turn = desk.crud.repository, interactive_turn_id("long")
    desk.crud.accept(desk.session, MessageRequest(request_id="long", text="Do it"))
    watch = StopWatch(repo, desk.session, turn)
    assert not watch.wanted()
    whole = []
    monkeypatch.setattr(repo, "control_read", lambda *_args: whole.append(1))
    for number in range(120):  # more than one page
        with repo.control_writer(desk.session) as writer:
            writer.append(
                "interactive.tool", key=f"{turn}-{number}", turn=turn, data={"tool": "x", "status": "requested"}
            )
    assert not watch.wanted()
    assert whole == []  # never the whole journal again
    monkeypatch.undo()

    def broken(*_args, **_kwargs):
        msg = "The session index is unavailable or needs repair"
        raise HeinzelError(msg)

    monkeypatch.setattr(repo, "control_indexed_page", broken)
    desk.chat.stop(desk.session, "long")
    assert not watch.wanted()
    assert watch.wanted()  # it falls back to the journal itself


def test_nothing_begins_once_the_turn_is_ending():
    work = TurnWork()
    with work.step("hz:a", writes=True) as wanted:
        assert wanted is not None
        work.end("time")
        assert work.writing() == ["hz:a"]
    with work.step("hz:b", writes=True) as wanted:
        assert wanted is None
    work.end("stopped")
    assert work.ending == "stopped"  # the person's Stop always counts
    work.end("restart")
    assert work.ending == "stopped"


def test_the_web_server_tells_a_turn_that_it_stops():
    from heinzel import Progress
    from heinzel.heads._stream import StreamProgress
    from heinzel.modules.heinzel._turn_stop import process_ends

    stopping = threading.Event()
    asked = process_ends(StreamProgress(stopping.is_set))
    assert not asked()
    stopping.set()
    assert asked()
    assert not process_ends(StreamProgress())()
    assert not process_ends(Progress())()  # a head that never says so
