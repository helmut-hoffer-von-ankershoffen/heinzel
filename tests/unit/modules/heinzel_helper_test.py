"""A Heinzel's helpers: several at once, no more than it may, its limits, and the person's Stop (ADR 0228)."""

import contextlib
import contextvars
import threading
import time
from types import SimpleNamespace

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo

from heinzel import HeinzelError, Module
from heinzel.kernel import McpChatSessions
from heinzel.modules.heinzel import _helper_record as record
from heinzel.modules.heinzel import _helpers as helpers_at_work
from heinzel.modules.heinzel._command_operations import _listed
from heinzel.modules.heinzel._command_others import others
from heinzel.modules.heinzel._direct_tools import turn_toolbox
from heinzel.modules.heinzel._helper_record import ANSWER
from heinzel.modules.heinzel._helper_tools import Turn, offer_helpers
from heinzel.modules.heinzel._helpers import running, stop
from heinzel.modules.heinzel._key_limit import KeyLimit, LimitReachedError, limits_now
from heinzel.spec._helper_note import ASKED_BY
from heinzel.testing._timing import scaled
from tests.unit.modules import long_turn_test
from tests.unit.modules.long_turn_test import LOOK, Desk, FakeClaude, finish, results, say

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "without_claude_code")]

HELPER = "mcp__hz__helper"
size = long_turn_test.size


@pytest.fixture
def desk(make_kernel):
    module = Module("desk", "Test-only operations for a Heinzel's turn.")

    @module.operation(audience="everyday")
    def look(page: int) -> str:
        """Look at one page on the desk."""
        return f"page {page}"

    @module.operation(read_only=False, audience="everyday")
    def publish(title: str) -> str:
        """Publish a note; no marker, so it is proposed."""
        return title

    kernel = make_kernel(builtins=True, desk=module)
    yield from long_turn_test.desk_on(kernel)


def helps(info: AgentInfo) -> bool:
    return (info.instructions or "").startswith("You are a sub-Heinzel")


def task_of(messages: list[ModelMessage]) -> str:
    said = str(messages[0].parts[-1].content)
    first = said.split("\n", maxsplit=1)[0]
    assert first.startswith("Right now. ")  # both clocks, and no town (ADR 0251)
    assert "place" not in first
    return said.partition("Your task:\n")[2].split("\n")[0]


def ask_helpers(*tasks: str, **more) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart(HELPER, {"task": task, **more}) for task in tasks])


def answered(messages: list[ModelMessage]) -> bool:
    return any(isinstance(part, ToolReturnPart) for part in messages[-1].parts)


def test_three_helpers_work_at_the_same_time_and_their_answers_come_back(desk: Desk):
    together = threading.Barrier(3, timeout=scaled(10))
    seen: list[AgentInfo] = []

    def respond(messages, info):
        if helps(info):
            seen.append(info)
            together.wait()  # only passes when all three are at work
            return say(info, f"found {task_of(messages)}")
        if not answered(messages):
            return ask_helpers("alpha", "beta", "gamma")
        return say(info, " | ".join(sorted(results(messages))))

    desk.respond = respond
    reply = desk.ask("one")
    for task in ("alpha", "beta", "gamma"):
        assert f"found {task}" in reply.text
    assert len(seen) == 3
    offered = {tool.name for tool in seen[0].function_tools}
    assert LOOK in offered
    assert HELPER not in offered, "no helper of a helper"
    assert not any("ui_browser" in name for name in offered)
    titles = [step.title for step in desk.chat.steps(desk.session, desk.events("interactive.started")[0].key).items]
    assert sorted(titles) == ["Ask a sub-Heinzel: alpha", "Ask a sub-Heinzel: beta", "Ask a sub-Heinzel: gamma"], (
        "one line each"
    )
    rows = running(desk.chat._tools_kernel, desk.session)
    assert [(row.state, row.id.startswith("h-")) for row in rows] == [("done", True)] * 3


def test_a_helper_runs_on_the_heinzels_model_with_low_effort_unless_it_is_told_another(desk: Desk):
    def respond(messages, info):
        if helps(info):
            return say(info, "ok")
        if not answered(messages):
            return ModelResponse(
                parts=[
                    ToolCallPart(HELPER, {"task": "own"}),
                    ToolCallPart(HELPER, {"task": "other", "model": "slow"}),
                    ToolCallPart(HELPER, {"task": "stranger", "model": "gpt-9"}),
                ]
            )
        return say(info, " | ".join(results(messages)))

    desk.respond = respond
    text = desk.ask("one").text
    assert "“gpt-9” isn't one of the models" in text
    ran = {row.name: row.state for row in running(desk.chat._tools_kernel, desk.session)}
    assert ran == {"own": "done", "other": "done", "stranger": "failed"}
    events = desk.events("helper.ran")
    assert sorted(e.data["model"] for e in events) == ["fast", "slow"]


def test_a_change_a_helper_wants_waits_on_a_card_that_names_its_task(desk: Desk):
    def respond(messages, info):
        if helps(info):
            publish = ModelResponse(parts=[ToolCallPart("mcp__hz__desk_publish", {"title": "Larch"})])
            return say(info, "asked") if answered(messages) else publish
        return say(info, "done") if answered(messages) else ask_helpers("put the files in order")

    desk.respond = respond
    desk.ask("one")
    sessions = desk.chat._tools_kernel.resolve(McpChatSessions)
    chat = sessions.load(sessions.heinzel_actions(desk.session))
    [card] = [a for a in chat.actions if a.status == "pending"]
    assert "put the files in order" in card.note
    assert ASKED_BY.get() == "", "nothing of it stays outside the helper"


def test_a_heinzel_has_four_helpers_at_work_at_most(desk: Desk):
    hold = threading.Event()

    def respond(messages, info):
        if helps(info):
            hold.wait(scaled(5))
            return say(info, "ok")
        if not answered(messages):
            return ask_helpers("a", "b", "c", "d", "e")
        return say(info, " | ".join(results(messages)))

    desk.respond = respond
    release = threading.Timer(scaled(1.5), hold.set)
    release.start()
    text = desk.ask("one").text
    release.cancel()
    assert text.count("all one Heinzel takes") == 1
    assert [row.state for row in running(desk.chat._tools_kernel, desk.session)] == ["done"] * 4


def test_stop_on_one_helper_leaves_the_others(desk: Desk):
    hold, stopped, listed = threading.Event(), [], []

    def respond(messages, info):
        if helps(info):
            hold.wait(scaled(8))
            return say(info, f"found {task_of(messages)}")
        if not answered(messages):
            return ask_helpers("keep", "end")
        return say(info, " | ".join(sorted(results(messages))))

    def press() -> None:
        kernel = desk.chat._tools_kernel
        with desk.current.local("web-session"):
            until = time.monotonic() + scaled(8)
            while time.monotonic() < until:
                rows = {row.name: row for row in running(kernel, desk.session)}
                if len(rows) == 2:
                    listed.extend(others(kernel, desk.session))  # what `commands` shows and Stop ends
                    threading.Timer(scaled(1), hold.set).start()
                    stopped.append(stop(kernel, desk.session, rows["end"].id))
                    return
                time.sleep(scaled(0.05))

    desk.respond = respond
    other = threading.Thread(target=press)
    other.start()
    text = desk.ask("one").text
    other.join()
    states = {row.name: row.state for row in running(desk.chat._tools_kernel, desk.session)}
    assert states == {"keep": "done", "end": "stopped"}, (stopped, text)
    assert "found keep" in text
    assert sorted((row.name, row.state, row.words) for row in listed) == [
        ("end", "running", ""),
        ("keep", "running", ""),
    ]


def test_the_list_tells_the_helper_an_answer_waits_for_from_one_beside_it(desk: Desk):
    hold, listed = threading.Event(), []

    def respond(messages, info):
        if helps(info):
            hold.wait(scaled(8))
            return say(info, "found")
        if answered(messages):
            return say(info, "all found")
        return ModelResponse([*ask_helpers("waited for").parts, *ask_helpers("beside", wait=False).parts])

    def look() -> None:
        with desk.current.local("web-session"):
            until = time.monotonic() + scaled(8)
            while time.monotonic() < until and len(listed) < 2:
                listed[:] = _listed(desk.chat._tools_kernel, desk.crud, desk.session).running
                time.sleep(scaled(0.05))
        hold.set()

    desk.respond = respond
    other = threading.Thread(target=look)
    other.start()
    desk.ask("one")
    other.join()
    assert {each.name: each.background for each in listed} == {"waited for": False, "beside": True}


def test_a_helper_lost_with_its_process_is_said_to_be_and_is_not_begun_again(desk: Desk):
    with desk.crud.repository.control_writer(desk.session) as writer:
        writer.append(record.STARTED, key="h-gone", data={"id": "h-gone", "name": "sweep", "task": "sweep"})
    kernel = desk.chat._tools_kernel
    [row] = running(kernel, desk.session)
    assert (row.state, row.words) == ("cut-off", record.LOST)
    assert [row.state for row in running(kernel, desk.session)] == ["cut-off"]
    assert len(desk.events(record.ENDED)) == 1


def test_one_that_ends_while_somebody_looks_is_done_and_not_lost(desk: Desk, monkeypatch):
    """The look has read the journal without its end; before it asks who is at work, the helper ends."""
    go = threading.Event()

    def respond(messages, info):
        if helps(info):
            go.wait(scaled(10))
            return say(info, "the larch is green")
        return say(info, "it goes on") if answered(messages) else ask_helpers("look at the larch", wait=False)

    at_work, looks = record.at_work, []

    def ends_first(*asked) -> bool:
        looks.append(asked)
        go.set()
        for thread in threading.enumerate():
            if thread.name == "hz-helper":
                thread.join(scaled(10))
        return at_work(*asked)

    desk.respond = respond
    assert desk.ask("one").text == "it goes on"
    monkeypatch.setattr(record, "at_work", ends_first)
    [row] = running(desk.chat._tools_kernel, desk.session)
    assert len(looks) == 1, "the look had read of no end yet"
    assert (row.state, row.last) == ("done", "the larch is green")
    assert [event.data["state"] for event in desk.events(record.ENDED)] == ["done"]


def test_one_that_goes_on_is_heard_of_with_the_next_turn(desk: Desk, monkeypatch):
    # Where hz can't wake a Heinzel at the end of its helper; else that turn could be there before the next question.
    monkeypatch.setattr(helpers_at_work, "_WAKES", "heinzel.modules.heinzel._no_wakes_here")
    said: list[str] = []
    go = threading.Event()

    def respond(messages, info):
        if helps(info):
            go.wait(scaled(5))
            return say(info, "the larch is green")
        said.append(info.instructions or "")
        if answered(messages):
            return say(info, "it goes on")
        return ask_helpers("look at the larch", wait=False) if len(said) == 1 else say(info, "heard")

    desk.respond = respond
    assert desk.ask("one").text == "it goes on"
    go.set()
    until = time.monotonic() + scaled(5)
    while running(desk.chat._tools_kernel, desk.session)[0].state == "running" and time.monotonic() < until:
        time.sleep(scaled(0.05))
    desk.ask("two", "And?")
    assert "the larch is green" in said[-1]
    desk.ask("three", "Still?")
    assert "the larch is green" not in said[-1], "told once"


def test_stopping_an_unknown_helper_says_so(desk: Desk):
    with pytest.raises(HeinzelError, match="no such sub-Heinzel"):
        stop(desk.chat._tools_kernel, desk.session, "h-nothing")


def test_a_helper_works_on_claude_code_too(desk: Desk, tmp_path):
    def answer(payload):
        said = str(payload["system"])
        if said.startswith("You are a sub-Heinzel"):
            return finish("the birch is tall")
        if "the birch is tall" in str(payload["messages"]):
            return finish("Heard: the birch is tall")
        return HELPER, {"task": "look at the birch", "model": "haiku"}

    claude = FakeClaude(answer)
    claude.attach(desk, tmp_path)
    assert desk.ask("one").text == "Heard: the birch is tall", [p["messages"][-1] for p in claude.asked]
    assert [row.state for row in running(desk.chat._tools_kernel, desk.session)] == ["done"]


def test_a_run_of_a_job_is_offered_no_helper(desk: Desk):
    box = turn_toolbox(desk.chat._tools_kernel, desk.session, desk.crud.repository.principal_id, attended=False)
    turn = Turn(desk.session, "run", None, lambda: None, SimpleNamespace())
    offer_helpers(box, desk.chat, desk.chat._tools_kernel, turn, False, [])  # noqa: FBT003 - as the turn has it
    assert box is not None
    assert box.helpers is None
    own = Turn(desk.session, "one", None, lambda: None, None)
    offer_helpers(box, desk.chat, desk.chat._tools_kernel, own, True, [])  # noqa: FBT003
    assert box.helpers is not None


def test_a_long_answer_is_kept_whole_and_read_in_parts(desk: Desk):
    long = "a" * ANSWER + "the end of it"
    heard: list[str] = []

    def respond(messages, info):
        if helps(info):
            return say(info, long)
        said = results(messages)
        if not said:
            return ask_helpers("write much")
        if len(said) == 1:
            helper = said[0].split('rest="')[1].split('"')[0]
            return ModelResponse(parts=[ToolCallPart("mcp__hz__helper", {"rest": helper, "at": ANSWER})])
        heard.extend(said)
        return say(info, "done")

    desk.respond = respond
    desk.ask("one")

    assert f"{ANSWER} of {len(long)} letters" in heard[0]
    assert heard[1].strip() == "the end of it"


def test_four_asking_at_once_pass_a_limit_in_dollars_by_one_request_at_most(desk: Desk, monkeypatch):
    """What four helpers do: each looks at what was spent and writes down what it may cost, in one step."""
    monkeypatch.setattr(desk.crud, "costs", lambda: limits_now().model_copy(update={"message_max_usd": 1.0}))
    look = KeyLimit._check

    def slow(self, costs):
        look(self, costs)
        time.sleep(scaled(0.2))  # the others look meanwhile, if they can

    monkeypatch.setattr(KeyLimit, "_check", slow)
    passed: list[str] = []

    def ask() -> None:
        with contextlib.suppress(LimitReachedError):
            KeyLimit(desk.crud, desk.session, "one").ask(1.0)
            passed.append("asked")

    threads = [threading.Thread(target=contextvars.copy_context().run, args=(ask,)) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert passed == ["asked"]


@pytest.mark.usefixtures("without_commands")
def test_its_person_sees_the_helpers_where_commands_are_off(desk: Desk):
    with desk.crud.repository.control_writer(desk.session) as writer:
        writer.append(record.STARTED, key="h-gone", data={"id": "h-gone", "name": "sweep", "task": "sweep"})
    with desk.current.local("web-session"):
        shown = _listed(desk.chat._tools_kernel, desk.crud, desk.session)
    assert not shown.able
    assert [(each.kind, each.name, each.state) for each in shown.ended] == [("helper", "sweep", "cut-off")]
