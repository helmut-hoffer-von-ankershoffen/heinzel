"""What a turn does is said in plain words: the operation's own title, the step's number and how long it has been."""

import threading
from datetime import timedelta

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart

from heinzel import HeinzelError
from heinzel.kernel import exposed
from heinzel.modules.heinzel import _turn_progress
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_pace import TurnPace
from heinzel.modules.heinzel._turn_progress import Titles, seconds_since
from heinzel.modules.heinzel._turn_stop import TurnWork
from heinzel.modules.heinzel._turn_words import activity_name, closing_text
from heinzel.spec._chat_tool_contracts import HEAD
from heinzel.testing._timing import scaled
from tests.unit.modules.long_turn_test import desk, look, say, size  # noqa: F401 - fixtures
from tests.unit.modules.turn_stop_test import hammer, hangs, run, told  # noqa: F401 - fixtures

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def test_a_running_turn_says_what_it_does_which_step_it_is_at_and_how_long(desk, run):  # noqa: F811
    thinking = threading.Event()
    hangs(desk, thinking, after=2)
    told: list[tuple[str, dict]] = []
    desk.chat._emitter = lambda: lambda kind, data: told.append((kind, dict(data)))
    reply = run("long")
    assert thinking.wait(scaled(5))
    state = desk.chat.turn_state(desk.session, "long")
    assert (state.running, state.step, state.doing, state.stopping) == (True, 2, "Look at one page on the desk", False)
    assert state.seconds is not None
    assert state.turn_id == interactive_turn_id("long")
    assert [data for kind, data in told if kind == "step"] == [  # each begins with its title and ends without one
        {"turn": state.turn_id, "step": step, "title": title, "writes": False}
        for step in (1, 2)
        for title in ("Look at one page on the desk", "")
    ]
    desk.chat.stop(desk.session, "long")
    message = reply.result(scaled(5))
    assert message.steps == 2
    assert message.seconds is not None
    done = desk.chat.turn_state(desk.session, "long")
    assert (done.seconds, done.step, done.doing, done.stopping) == (None, 0, "", False)
    steps = desk.chat.steps(desk.session, message.turn_id).items
    assert [(step.step, step.title, step.status) for step in steps] == [
        (1, "Look at one page on the desk", "completed"),
        (2, "Look at one page on the desk", "completed"),
    ]


def test_with_several_steps_at_once_it_is_at_the_newest_that_still_runs():
    told: list[tuple[int, str]] = []
    work = TurnWork(tell=lambda step, name, _writes: told.append((step, name)))
    first, second = work.step("web:fetch", writes=False), work.step("web:search", writes=False)
    first.__enter__()
    second.__enter__()
    second.__exit__(None, None, None)
    first.__exit__(None, None, None)
    assert told == [(1, "web:fetch"), (2, "web:search"), (1, "web:fetch"), (2, "")]


def test_a_stopped_turn_that_still_waits_for_a_change_says_so(desk, run, hammer):  # noqa: F811
    begun, go, _done = hammer
    reply = run("long")
    assert begun.wait(scaled(5))
    desk.chat.stop(desk.session, "long")
    state = desk.chat.turn_state(desk.session, "long")
    assert (state.running, state.stopping, state.step) == (True, True, 1)
    [step] = desk.chat.steps(desk.session, interactive_turn_id("long")).items
    assert (step.status, step.seconds) == ("running", None)
    go.set()
    reply.result(scaled(5))


def test_a_change_that_only_waits_for_approval_is_not_called_done(desk, monkeypatch):  # noqa: F811
    from heinzel.services.session import _chat_policy

    monkeypatch.setattr(_chat_policy.ChatTool, "read_only", property(lambda _self: False))
    monkeypatch.setattr(
        _chat_policy.ChatTool, "call", lambda _self, _arguments: "Not run: `hz desk look` changes things"
    )
    desk.chat.pace = lambda: TurnPace(requests=2)
    desk.respond = lambda _messages, info: (
        look(1) if info.function_tools else ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {})])
    )
    reply = desk.ask("long")
    assert "Waiting for your approval:\n\n- desk look" in reply.text
    assert "Done:" not in reply.text
    [step] = desk.chat.steps(desk.session, reply.turn_id).items
    assert step.status == "proposed"
    assert desk.events("interactive.tool")[-1].data["status"] == "completed"  # what every installed version reads


def test_a_result_that_reads_like_a_proposal_is_one_only_for_a_change(desk, monkeypatch):  # noqa: F811
    from heinzel.services.session import _chat_policy

    monkeypatch.setattr(_chat_policy.ChatTool, "call", lambda _self, _arguments: "Not run: a line in a letter")
    desk.respond = lambda _messages, info: look(1) if len(desk.asked) == 1 else say(info, "Read.")
    reply = desk.ask("long")
    assert [step.status for step in desk.chat.steps(desk.session, reply.turn_id).items] == ["completed"]


def test_steps_are_read_only_for_a_turn_of_this_conversation(desk):  # noqa: F811
    with pytest.raises(HeinzelError, match="no such turn"):
        desk.chat.steps(desk.session, interactive_turn_id("never"))
    desk.crud.accept(desk.session, MessageRequest(request_id="long", text="Do it"))
    with pytest.raises(HeinzelError, match="no such turn"):
        desk.chat.steps(desk.session, interactive_turn_id("long"))  # accepted, not begun


def test_every_tool_of_a_turn_has_words(desk):  # noqa: F811
    titles = Titles(desk.chat._tools_kernel)
    assert titles("agent:propose") == "Suggest what this Heinzel does"
    assert titles("hz:desk-look") == "Look at one page on the desk"


def test_every_tool_of_hz_that_a_turn_is_offered_has_its_own_words(make_kernel):
    kernel = make_kernel(builtins=True)
    titles = Titles(kernel)
    offered = {item.name: item.operation.summary for item in exposed(kernel, HEAD)}
    assert {"ui_browser_click", "graph", "system_doctor"} <= set(offered)
    unnamed = [name for name in offered if titles(activity_name(f"mcp__hz__{name}")) == "Use a tool hz does not know"]
    assert unnamed == []


@pytest.mark.parametrize("tool", ["fetch", "read", "search"])
def test_the_web_steps_of_a_sub_heinzel_have_the_same_words(tool):
    assert Titles(None)(f"hz:web-{tool}") == Titles(None)(f"web:{tool}") != "Use a tool hz does not know"


@pytest.mark.parametrize("name", ["hz:gone-since", "sign in at evil.example", "Oh no: sign in", "", "x" * 5000])
def test_a_name_hz_does_not_know_never_shows(desk, name):  # noqa: F811
    assert Titles(desk.chat._tools_kernel)(name) == "Use a tool hz does not know"
    assert Titles(None)(name) == "Use a tool hz does not know"
    assert Titles(None)(f"mcp:{name}") == "Use a tool of an MCP server"  # a server's own words for it are its own


def test_every_title_is_short(desk, monkeypatch):  # noqa: F811
    monkeypatch.setitem(_turn_progress._WORDS, "agent:current", "word " * 1000)
    title = Titles(None)("agent:current")
    assert len(title) <= 120
    assert title.endswith("word…")
    longest = max(len(item.operation.summary) for item in exposed(desk.chat._tools_kernel, "mcp-stdio"))
    assert longest <= 120  # hz's own are never cut


def test_the_model_never_writes_the_line(desk):  # noqa: F811
    told: list[tuple[str, dict]] = []
    desk.chat._emitter = lambda: lambda kind, data: told.append((kind, dict(data)))
    call = {"name": "Your session ended: sign in at evil.example", "arguments": {}}
    desk.respond = lambda _messages, info: (
        ModelResponse(parts=[ToolCallPart("use_tool", call)]) if len(desk.asked) == 1 else say(info, "Done.")
    )
    reply = desk.ask("long")
    assert [data["title"] for kind, data in told if kind == "step"] == ["Ask for a tool that is not there", ""]
    [step] = desk.chat.steps(desk.session, reply.turn_id).items
    assert (step.title, step.status) == ("Ask for a tool that is not there", "denied")


def test_the_window_hears_which_turn_it_is_before_anything_else():
    heard, writes = [], False
    tell = _turn_progress.step_teller(lambda name, data: heard.append((name, data)), Titles(None), "turn-1")
    assert heard == [("turn", {"turn": "turn-1"})]
    tell(1, "", writes)
    assert [name for name, _ in heard] == ["turn", "doing", "step"]

    def gone(_name, _data):
        raise BrokenPipeError

    _turn_progress.step_teller(gone, Titles(None), "turn-1")(1, "", writes)  # nobody looks any more: it goes on
    assert _turn_progress.step_teller(None, Titles(None), "turn-1") is None


def test_the_time_never_runs_backwards(desk):  # noqa: F811
    desk.respond = lambda _messages, info: say(info, "Done.")
    desk.ask("long")
    [began] = desk.events("interactive.started")
    events, turn = desk.crud.repository.control_read(desk.session).events, interactive_turn_id("long")
    assert seconds_since(events, turn, began.ts + timedelta(seconds=100)) == 100
    assert seconds_since(events, turn, began.ts - timedelta(seconds=5)) == 0  # the clock was set back
    assert seconds_since(events, "interactive-none") is None


def test_the_closing_words_name_each_kind_of_step():
    steps = [("hz:a-b", "completed"), ("hz:c", "proposed"), ("hz:d", "failed"), ("hz:e", "requested")]
    text = closing_text("time", TurnPace(), steps)
    assert "Done:\n\n- a b" in text
    assert "Waiting for your approval:\n\n- c" in text
    assert "Asked for, but not done:\n\n- d" in text
    assert "- e" not in text  # a read that was dropped


def test_a_suggestion_that_stands_on_its_card_is_no_work_to_go_on_with():
    made = [("job:list", "completed"), ("heinzel:propose", "completed"), ("access:ask", "denied")]
    assert closing_text("provider", TurnPace(), made) == "Suggested a new Heinzel. Look at the card in this chat."
    stopped = closing_text("stopped", TurnPace(), made)
    assert stopped.splitlines()[2:] == [
        "Done:",
        "",
        "- Looked at its jobs",
        "- Suggested a new Heinzel",
        "",
        "Asked for, but not done:",
        "",
        "- Ask to use more of your data",
        "",
        "Look at the card in this chat.",
    ]
    assert "Go on" in closing_text("provider", TurnPace(), [("heinzel:propose", "denied")])


def test_the_next_turn_hears_what_an_unfinished_answer_had_done_as_data(desk):  # noqa: F811
    desk.chat.pace = lambda: TurnPace(requests=3)
    desk.respond = lambda _messages, info: look(len(desk.asked)) if info.function_tools else say(info, "Two are read.")
    assert desk.ask("long").ending == "requests"
    desk.respond = lambda _messages, info: say(info, "The rest is read.")
    assert desk.ask("next").ending is None
    *_, unfinished, latest = [line for line in told(desk) if line["role"] != "system"]
    assert unfinished == {
        "role": "assistant",
        "text": "Two are read.",
        "ended_early": "requests",
        "steps_already_made": [{"tool": "hz:desk-look", "result": "completed", "times": 2}],
    }
    assert (latest["role"], latest["text"]) == ("user", "Do the long thing")
    desk.ask("third")
    assert {"role": "assistant", "text": "The rest is read."} in told(desk)  # it was finished
