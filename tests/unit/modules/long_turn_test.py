"""A person's own turn works for many steps and always ends with an answer; the model is scripted, never a real one."""

import asyncio
import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import pairwise

import pytest
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from heinzel import CurrentUser, HeinzelError, Module
from heinzel.modules.heinzel._autonomous_schedule import ScheduleBinding
from heinzel.modules.heinzel._claude_subscription_model import CONTRACT_OPTIONS
from heinzel.modules.heinzel._direct_tools import turn_toolbox, what_it_did
from heinzel.modules.heinzel._long_turn import LongTurn, answer_text
from heinzel.modules.heinzel._models import HeinzelSettings
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._turn_bounds import BEGINNING, SAME_CALL, weight
from heinzel.modules.heinzel._turn_pace import WORK_ANYWHERE, TurnPace, chat_pace
from heinzel.modules.heinzel._turn_stop import TurnWork
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.modules.system.runner._process import Outcome
from heinzel.modules.system.runner._snapshot import RunnerSnapshotService
from heinzel.testing._timing import scaled
from tests._fake_claude import request_of
from tests.unit.modules.user_chat_plugin_test import Models, Plugin, Settings
from tests.unit.modules.user_chat_test import FixtureConfig, fake_claude

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

LOOK = "mcp__hz__desk_look"
Respond = Callable[[list[ModelMessage], AgentInfo], ModelResponse]


def look(page: int) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart(LOOK, {"page": page})])


def say(info: AgentInfo, text: str) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"report": "Done", "summary": text})])


def results(messages: list[ModelMessage]) -> list[str]:
    return [str(part.content) for message in messages for part in message.parts if isinstance(part, ToolReturnPart)]


@dataclass
class Desk:
    """One Heinzel with a desk to look at, and a person who talks to it."""

    crud: SessionCrud
    current: CurrentUser
    session: str
    chat: UserChatService
    asked: list[AgentInfo] = field(default_factory=list)
    sent: list[list[ModelMessage]] = field(default_factory=list)
    respond: Respond | None = None

    def ask(self, request: str, text: str = "Do the long thing"):
        self.crud.accept(self.session, MessageRequest(request_id=request, text=text))
        return asyncio.run(self.chat.answer(self.session, request)).message

    def events(self, kind: str):
        return [event for event in self.crud.repository.control_read(self.session).events if event.kind == kind]


@pytest.fixture
def size() -> int:
    """How long each page of the desk is."""
    return 1000


@pytest.fixture
def desk(make_kernel, size):
    module = Module("desk", "Test-only operations for a Heinzel's turn.")

    @module.operation(audience="everyday")
    def look(page: int) -> str:
        """Look at one page on the desk."""
        return f"page {page} ".ljust(size, "x")

    yield from desk_on(make_kernel(builtins=True, desk=module))


def desk_on(kernel):
    """A desk on `kernel`: one Heinzel and a model that does what `respond` says.

    Yields:
        The desk, for as long as its person is signed in.
    """
    current = kernel.resolve(CurrentUser)

    def factory(model_id: str) -> FunctionModel:
        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            made.asked.append(info)
            made.sent.append(messages)
            assert made.respond is not None
            return made.respond(messages, info)

        return FunctionModel(respond, model_name=model_id)

    with current.local("cli"):
        crud = kernel.resolve(SessionCrud)
        chat = UserChatService(
            crud,
            current,
            RunnerSnapshotService(),
            load=Settings,
            models=Models(Plugin(model_factory=factory)),
            usage=lambda _entry: None,
            tools_kernel=kernel,
        )
        made = Desk(crud, current, crud.new_chat("new").session_id, chat)
        yield made


@pytest.fixture
def changes(monkeypatch):
    """The desk's one tool as a change that hz lets a Heinzel make."""
    from heinzel.services.session import _chat_policy

    monkeypatch.setattr(_chat_policy.ChatTool, "read_only", property(lambda _self: False))


@pytest.fixture
def time_is_up(monkeypatch) -> threading.Event:
    """Set it when the turn hangs: only then the time for the work is over, however slow this machine was before.

    The turn has ninety seconds, one minute of it for the closing answer: so thirty are left for the work.
    """
    hung, finish_work = threading.Event(), TurnWork.finish

    async def finish(self, task, seconds, write_seconds, leaving_seconds):
        assert seconds == pytest.approx(30)
        task.add_done_callback(lambda _task: hung.set())  # a turn that never hangs is not waited for
        assert await asyncio.to_thread(hung.wait, scaled(5))
        await finish_work(self, task, 0.0, write_seconds, leaving_seconds)

    monkeypatch.setattr(TurnWork, "finish", finish)
    return hung


@pytest.mark.parametrize("size", [1000, 12_000])
def test_a_turn_of_thirty_steps_finishes(desk):
    desk.respond = lambda _messages, info: look(len(desk.asked)) if len(desk.asked) <= 30 else say(info, "All read.")
    reply = desk.ask("long")
    assert (reply.text, reply.status, reply.ending) == ("All read.", "completed", None)
    assert len(desk.asked) == 31
    assert len(desk.events("interactive.tool")) == 60


@dataclass
class FakeClaude:
    """The Claude Code CLI as the bridge runs it; `respond` gets the payload and gives a tool's name and arguments."""

    respond: Callable[[dict], tuple[str, dict]]
    asked: list[dict] = field(default_factory=list)

    def __call__(self, command, **options):
        if command[1:] == ["auth", "status", "--json"]:
            signed = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty"}
            return Outcome(0, json.dumps(signed), "")
        if command[1:] == ["--version"]:
            return Outcome(0, "2.1.312 (Claude Code)\n", "")
        if command[1:] == ["--help"]:
            return Outcome(0, " ".join(CONTRACT_OPTIONS), "")
        self.asked.append(request_of(command, options["input"]))
        answer = self.respond(self.asked[-1])
        if answer == ("hang", {}):
            assert options["cancel"].wait(scaled(5)), "the bridge never ended its process"
            return Outcome(None, "", "")
        if answer[0] == "error":
            said = {name: value for name, value in answer[1].items() if name != "says"}
            return Outcome(1, json.dumps({"type": "result", "is_error": True, "result": answer[1]["says"], **said}), "")
        wire = {"kind": "tool", "name": answer[0], "arguments": answer[1], "text": None}
        result = {"type": "result", "subtype": "success", "is_error": False, "permission_denials": []}
        return Outcome(0, json.dumps({**result, "structured_output": wire}), "")

    def attach(self, desk: Desk, directory) -> None:
        desk.chat._models = None
        desk.chat._load = lambda: FixtureConfig(fake_claude(directory))
        desk.chat._execute = self


def finish(text: str) -> tuple[str, dict]:
    return "final_result", {"report": "Done", "summary": text}


def tools_in(payload: dict) -> set[str]:
    return set(payload["tools"])


@pytest.mark.parametrize(("size", "steps"), [(6000, 20), (20_000, 12)])
def test_a_long_turn_finishes_on_claude_code(desk, tmp_path, steps):
    claude = FakeClaude(
        lambda _p: (LOOK, {"page": len(claude.asked)}) if len(claude.asked) <= steps else finish("Read.")
    )
    claude.attach(desk, tmp_path)
    assert desk.ask("long").text == "Read."
    assert len(claude.asked) == steps + 1


def test_a_hung_claude_code_is_ended_and_still_gives_the_closing_answer(desk, tmp_path, time_is_up):
    desk.chat.pace = lambda: TurnPace(seconds=90)

    def respond(payload):
        if LOOK not in tools_in(payload):
            return finish("One page read.")
        if len(claude.asked) == 1:
            return LOOK, {"page": 1}
        time_is_up.set()
        return "hang", {}

    claude = FakeClaude(respond)
    claude.attach(desk, tmp_path)
    reply = desk.ask("long")
    assert (reply.text, reply.ending) == ("One page read.", "time")
    assert len(claude.asked) == 3


@pytest.mark.parametrize("size", [9000])
def test_claude_code_that_finds_a_request_too_long_gets_a_shorter_one(desk, tmp_path):
    refused = []

    def respond(payload):
        if len(json.dumps(payload["messages"])) > 40_000:
            refused.append(payload)
            return "error", {"says": "Prompt is too long"}
        page = len(claude.asked) - len(refused)
        return (LOOK, {"page": page}) if page <= 6 else finish("Read.")

    claude = FakeClaude(respond)
    claude.attach(desk, tmp_path)
    assert desk.ask("long").text == "Read."
    assert len(refused) == 1


def test_at_the_step_limit_the_last_request_says_what_is_done_and_the_next_message_works_at_once(desk):
    desk.chat.pace = lambda: TurnPace(requests=6)

    def respond(messages, info):
        return look(len(desk.asked)) if info.function_tools else say(info, "Five pages read, two are left.")

    desk.respond = respond
    reply = desk.ask("long")
    assert (reply.text, reply.status, reply.ending) == ("Five pages read, two are left.", "budget", "requests")
    assert len(desk.asked) == 6
    assert [bool(info.function_tools) for info in desk.asked] == [True] * 5 + [False]
    # Pydantic AI adds a line of its own after it: the tools are gone.
    closing = [part for part in desk.sent[-1][-1].parts if isinstance(part, UserPromptPart)]
    assert "limit of 6 steps" in str(closing[0].content)
    assert desk.chat.turn_state(desk.session, "long").status == "completed"  # nothing to set aside
    desk.respond = lambda _messages, info: say(info, "Going on.")
    assert desk.ask("next", "Go on").text == "Going on."
    assert "Five pages read, two are left." in str(desk.sent[-1][0].parts)


def test_the_closing_answer_is_asked_for_in_the_language_of_the_persons_message(desk):
    """“The language of the conversation” can be another one than the question's: what was read, or said long ago."""
    desk.chat.pace = lambda: TurnPace(requests=2)
    desk.respond = lambda _messages, info: look(len(desk.asked)) if info.function_tools else say(info, "Read a page.")
    desk.ask("long", "What is on the desk?")
    closing = next(part for part in desk.sent[-1][-1].parts if isinstance(part, UserPromptPart))
    assert "the language of this turn's message" in str(closing.content)
    assert "language of the conversation" not in str(closing.content)


def test_an_answer_stopped_in_the_middle_of_its_words_still_names_what_is_there():
    """Half a sentence said nothing of the files, and nobody knew that they were made."""
    names = {"file:make": ["Files/s1.txt", "Files/s2.txt"], "note:write": ["n-1"]}
    steps = [("file:make", "completed")] * 2 + [("note:write", "completed")]

    def ends(written: str) -> str:
        turn = LongTurn(None, "stopped", written=written)
        return answer_text(turn, TurnPace(), TurnWork(), steps, names=names)

    assert ends("Your files are") == (
        "Your files are\n\nDone before it ended:\n\n- Made or changed a file: “Files/s1.txt”, “Files/s2.txt”"
    )
    assert ends("There is s1.txt and").endswith("\n\n- Made or changed a file: “Files/s2.txt”")
    assert ends("s1.txt and s2.txt are") == "s1.txt and s2.txt are"
    assert ends("There are “s1.txt”, Files/s2.txt.") == "There are “s1.txt”, Files/s2.txt."
    for other in ("my-s1.txt", "s1.txt.zip", "s1.txt-old"):
        assert ends(f"s2.txt and {other} are").endswith("\n\n- Made or changed a file: “Files/s1.txt”")
    names = {"file:make": ["Files/s1.txt", "Files/my s1.txt"]}
    assert ends("my s1.txt is").endswith("\n\n- Made or changed a file: “Files/s1.txt”")
    names = {"file:make": ["A/x.txt", "B/x.txt", "_y.txt"]}
    for said in ("A/x.txt and B/x.txt and _y.txt are", "_x.txt_ and ___y.txt__ are", "**x.txt**, __x.txt__, _y.txt"):
        assert ends(said) == said
    assert ends("_x.txt and y.txt are").count("x.txt”") == 2


def test_hz_writes_the_closing_answer_when_the_model_gives_no_valid_one(desk):
    desk.chat.pace = lambda: TurnPace(requests=4)

    def respond(messages, info):
        if info.function_tools:
            return look(len(desk.asked))
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"nonsense": True})])

    desk.respond = respond
    reply = desk.ask("long")
    assert (reply.status, reply.ending) == ("budget", "requests")
    assert "it reached its limit of 4 steps" in reply.text
    assert "- desk look (3 times)" in reply.text
    assert "Go on" in reply.text
    assert len(desk.asked) == 4  # never more requests than the limit


def test_a_turn_that_works_too_long_keeps_time_for_its_answer(desk, time_is_up):
    desk.chat.pace = lambda: TurnPace(seconds=90)

    async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        desk.asked.append(info)
        if not info.function_tools:
            return say(info, "One page read.")
        if len(desk.asked) == 1:
            return look(1)
        time_is_up.set()
        await asyncio.Event().wait()  # until the time for the work is over
        raise AssertionError

    desk.chat._models = Models(Plugin(model_factory=lambda name: FunctionModel(respond, model_name=name)))
    reply = desk.ask("long")
    assert (reply.text, reply.status, reply.ending) == ("One page read.", "timeout", "time")


def test_a_hung_request_ends_the_turn_with_what_it_has(desk):
    desk.chat.pace = lambda: TurnPace(request_seconds=0.05)

    async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        await asyncio.Event().wait()
        raise AssertionError

    desk.chat._models = Models(Plugin(model_factory=lambda name: FunctionModel(respond, model_name=name)))
    reply = desk.ask("long")
    assert (reply.status, reply.ending) == ("failed", "provider")
    assert "The AI did not answer within" in reply.text
    assert "Nothing was done yet." in reply.text
    assert desk.chat.turn_state(desk.session, "long").status == "completed"


def test_the_token_cap_stays_and_ends_the_turn_without_another_request(desk):
    from pydantic_ai.usage import RequestUsage

    def respond(messages, info):
        response = look(len(desk.asked))
        response.usage = RequestUsage(input_tokens=333_334)  # the cap that guards money: a million, and no setting
        return response

    desk.respond = respond
    reply = desk.ask("long")
    assert (reply.status, reply.ending) == ("budget", "tokens")
    assert "the most one answer may use of a paid model" in reply.text
    assert len(desk.asked) == 3


def test_many_calls_in_few_requests_end_at_the_limit_for_calls(desk):
    desk.chat.pace = lambda: TurnPace(requests=5)

    def respond(messages, info):
        if not info.function_tools:
            return say(info, "Many pages read.")
        return ModelResponse(parts=[ToolCallPart(LOOK, {"page": len(desk.asked) * 10 + n}) for n in range(7)])

    desk.respond = respond
    reply = desk.ask("long")
    assert (reply.text, reply.status, reply.ending) == ("Many pages read.", "budget", "calls")
    assert reply.steps == 14  # of 20: the third seven would have been too many


def test_the_same_call_again_and_again_ends_the_work(desk):
    desk.respond = lambda _messages, info: look(1) if info.function_tools else say(info, "I went in circles.")
    reply = desk.ask("long")
    assert (reply.text, reply.ending) == ("I went in circles.", "loop")
    assert len(desk.asked) == SAME_CALL + 1
    assert len(desk.events("interactive.tool")) == (SAME_CALL - 1) * 2  # the last of them never ran


def test_a_different_call_in_between_is_no_loop(desk):
    pages = [1, 1, 1, 1, 2] * 4
    desk.respond = lambda _messages, info: (
        look(pages[len(desk.asked) - 1]) if len(desk.asked) <= len(pages) else say(info, "Done.")
    )
    assert desk.ask("long").ending is None


def test_two_calls_in_every_step_fit_into_a_long_turn(desk):
    def respond(messages, info):
        count = len(desk.asked)
        if count > 30:
            return say(info, "Done.")
        return ModelResponse(parts=[ToolCallPart(LOOK, {"page": count * 10 + n}) for n in range(2)])

    desk.respond = respond
    assert desk.ask("long").ending is None


def test_a_provider_that_fails_midway_leaves_what_was_done(desk):
    def respond(messages, info):
        if len(desk.asked) < 3:
            return look(len(desk.asked))
        raise ModelHTTPError(503, "fast", {"error": "a stranger's words"})

    desk.respond = respond
    reply = desk.ask("long")
    assert (reply.status, reply.ending) == ("failed", "provider")
    assert "- desk look (2 times)" in reply.text
    assert "stranger" not in reply.text
    desk.respond = lambda _messages, info: say(info, "Going on.")
    assert desk.ask("next", "Go on").text == "Going on."


NOTHING_YET = "Nothing was done yet."


@pytest.mark.parametrize(
    ("status", "said"), [(401, "check the plugin's sign-in"), (503, "The provider is busy or rate-limited (503)")]
)
def test_a_first_request_that_fails_is_an_answer_and_the_conversation_is_free(desk, status, said):
    def respond(messages, info):
        raise ModelHTTPError(status, "fast", {"error": "a stranger's words"})

    desk.respond = respond
    reply = desk.ask("long")
    assert (reply.status, reply.ending, reply.steps) == ("failed", "provider", 0)
    assert said in reply.text
    assert NOTHING_YET in reply.text
    assert "stranger" not in reply.text
    assert desk.chat.turn_state(desk.session, "long").status == "completed"
    desk.respond = lambda _messages, info: say(info, "Going on.")
    assert desk.ask("next", "Go on").text == "Going on."


LIMIT = {"api_error_status": 429, "api_error": "usage_limit_reached"}


@pytest.mark.parametrize(
    ("failed", "said"),
    [({}, "finished: Claude Code reported an error."), (LIMIT, "your Claude subscription reached its usage limit")],
)
def test_a_first_request_that_fails_on_claude_code_is_an_answer_too(desk, tmp_path, failed, said):
    claude = FakeClaude(lambda _payload: ("error", {"says": "a stranger's words", **failed}))
    claude.attach(desk, tmp_path)
    reply = desk.ask("long")
    assert (reply.status, reply.ending) == ("failed", "provider")
    assert said in reply.text
    assert NOTHING_YET in reply.text
    assert "stranger" not in reply.text
    assert "uncertain" not in reply.text
    assert len(claude.asked) == 1
    claude.respond = lambda _payload: finish("Going on.")
    assert desk.ask("next", "Go on").text == "Going on."


def test_a_change_of_access_before_any_step_is_an_answer(desk):
    async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        desk.asked.append(info)
        models.version = "2.0.0"  # the plugin was updated before the turn did anything
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"nonsense": True})])

    models = desk.chat._models = Models(Plugin(model_factory=lambda name: FunctionModel(respond, model_name=name)))
    reply = desk.ask("long")
    assert reply.ending == "provider"
    assert "changed during this turn" in reply.text
    assert NOTHING_YET in reply.text
    assert len(desk.asked) == 1


def test_a_change_of_access_midway_still_ends_without_an_answer(desk):
    def respond(messages, info):
        desk.chat._models.version = "2.0.0"  # the plugin was updated while the turn runs
        return look(1)

    desk.respond = respond
    with pytest.raises(HeinzelError, match="changed during this turn"):
        desk.ask("long")
    assert desk.chat.turn_state(desk.session, "long").status == "unresolved"


@pytest.mark.parametrize("changed", [{"chat_requests": 12}, {"chat_minutes": 20}, {"chat_history_kb": 60}])
def test_a_chat_setting_changed_while_claude_code_works_waits_for_the_next_message(desk, tmp_path, changed):
    now = {}

    class Config(FixtureConfig):
        def settings(self, cls, section):
            found = super().settings(cls, section)
            return found.model_copy(update=now) if cls is HeinzelSettings else found

    def respond(_payload):
        if len(claude.asked) == 2:
            now.update(changed)  # the person opens Settings while the answer is written
        return (LOOK, {"page": len(claude.asked)}) if len(claude.asked) < 4 else finish("Read.")

    claude = FakeClaude(respond)
    claude.attach(desk, tmp_path)
    desk.chat._load = lambda: Config(fake_claude(tmp_path))
    reply = desk.ask("long")
    assert (reply.text, reply.ending) == ("Read.", None)
    now["subscription_budget_mode"] = "usd-cap"  # this one is about the access
    with pytest.raises(HeinzelError, match="USD caps"):
        desk.ask("next")


# --- what is sent ---


@pytest.mark.parametrize("size", [15_000])
def test_older_results_are_shortened_in_rare_steps_and_the_beginning_stays_the_same_in_between(desk):
    desk.respond = lambda _messages, info: look(len(desk.asked)) if len(desk.asked) <= 30 else say(info, "Read.")
    desk.ask("long")
    sent = [results(messages) for messages in desk.sent]
    assert all(weight(messages) <= WORK_ANYWHERE for messages in desk.sent)
    changed = [later[: len(earlier)] != earlier for earlier, later in pairwise(sent)]
    assert 2 <= sum(changed) <= 5  # a few large steps, never a little with every request
    last = sent[-1]
    assert last[0].startswith(
        f'[Shortened here to save room: {LOOK} {{"page":1}} worked, its answer had 15002 characters. '
        'You have read it already. It began:]\n"page 1 xxx'
    )
    assert last[-1].startswith('"page 30 ')
    kept = [event.data for event in desk.events("interactive.checkpoint")]
    body = desk.crud.repository.body(
        desk.session, kept[-1]["body_id"], expected_hash=kept[-1]["body_hash"], control=True
    )
    assert "Shortened here" not in json.dumps(body)  # the turn's own record keeps every result whole


def many_looks(desk) -> str:
    """What the last request of a turn of 26 holds for its first call, whose result was large."""
    desk.respond = lambda _messages, info: look(len(desk.asked)) if len(desk.asked) <= 25 else say(info, "Done.")
    assert desk.ask("long").text == "Done."
    return results(desk.sent[-1])[0]


@pytest.mark.parametrize("size", [9000])
def test_a_shortened_look_up_was_read_and_is_not_offered_again(desk, monkeypatch):
    from heinzel.services.session import _chat_policy

    real = _chat_policy.ChatTool.call
    letter = "Not run: a line in a letter ".ljust(9000, "x")  # what a page says is no word of hz
    monkeypatch.setattr(
        _chat_policy.ChatTool,
        "call",
        lambda tool, arguments: letter if arguments["page"] == 1 else real(tool, arguments),
    )
    first = many_looks(desk)
    line, beginning = first.split("\n")
    assert line.startswith("[Shortened here to save room: ")
    assert line.endswith("worked, its answer had 9000 characters. You have read it already. It began:]")
    assert beginning == f"{letter[:BEGINNING]}…"


@pytest.mark.usefixtures("changes")
@pytest.mark.parametrize("size", [9000])
def test_a_shortened_change_is_never_offered_again(desk):
    first = many_looks(desk)
    assert first.startswith("[Shortened here to save room: ")
    assert "worked, its answer had 9002 characters. It is done; do not call it again. It began:]\n" in first


@pytest.mark.usefixtures("changes")
@pytest.mark.parametrize("size", [9000])
def test_a_change_that_failed_is_shortened_without_an_invitation(desk, monkeypatch):
    from heinzel.services.session import _chat_policy

    monkeypatch.setattr(_chat_policy.ChatTool, "call", lambda _tool, _arguments: "Error: " + "x" * 9000)
    first = many_looks(desk)
    assert "failed, its answer had 9007 characters. It began:]\nError: xxx" in first


@pytest.mark.usefixtures("changes")
@pytest.mark.parametrize("size", [9000])
def test_a_proposal_keeps_its_own_words(desk, monkeypatch):
    from heinzel.services.session import _chat_policy

    said = (
        f"Not run: `hz desk look {'x' * 500}` changes things, so it waits for the person's confirmation in the chat "
        "(action 7). Tell them briefly what it will do and why, then stop; don't call it again."
    )
    real = _chat_policy.ChatTool.call
    monkeypatch.setattr(
        _chat_policy.ChatTool,
        "call",
        lambda tool, arguments: said if arguments["page"] == 1 else real(tool, arguments),
    )
    assert many_looks(desk) == said


PROPOSED = "Not run: it waits for the person"


@pytest.mark.parametrize(
    ("tool", "arguments", "answer", "did"),
    [
        ("mcp__hz__desk_look", {}, PROPOSED, "read"),  # a page may say so too
        ("mcp__hz__desk_burn", {}, "Burnt.", "change"),
        ("mcp__hz__desk_burn", {}, PROPOSED, "proposal"),
        ("mcp__hz__desk_burn", {}, f"Error: {PROPOSED}", "proposal"),  # it names the command to run oneself
        ("mcp__external__schema", {}, "{}", "read"),
        ("mcp__external__call", {}, "Output of the MCP server letters.", "read"),  # it runs only what reads
        ("mcp__external__call", {}, PROPOSED, "proposal"),
        ("use_tool", {"name": "agent:current"}, "{}", "read"),
        ("use_tool", {"name": "agent:propose"}, "{}", "proposal"),
        ("use_tool", {"name": "made:up"}, "Tool unavailable", "proposal"),
    ],
)
def test_what_a_call_did_is_told_by_its_operation(desk, tool, arguments, answer, did):
    toolbox = turn_toolbox(desk.chat._tools_kernel, desk.session, desk.crud.repository.principal_id, attended=True)
    assert what_it_did(toolbox, tool, arguments, answer) == did


@pytest.mark.parametrize("size", [9000])
def test_a_request_refused_for_its_size_is_shortened_and_sent_once_more(desk):
    refused: list[int] = []

    def respond(messages, info):
        if weight(messages) > 30_000:
            refused.append(weight(messages))
            raise ModelHTTPError(400, "fast", {"error": {"message": "prompt is too long: 300000 tokens"}})
        page = len(desk.asked) - len(refused)
        return look(page) if page <= 8 else say(info, "Read.")

    desk.respond = respond
    reply = desk.ask("long")
    assert (reply.text, reply.ending) == ("Read.", None)
    assert 1 <= len(refused) <= 3


@pytest.mark.parametrize("size", [9000])
def test_a_request_that_stays_too_large_ends_the_turn_after_one_more_try(desk):
    def respond(messages, info):
        if len(desk.asked) < 4:
            return look(len(desk.asked))
        raise ModelHTTPError(413, "fast", {"error": {"message": "request too large"}})

    desk.respond = respond
    reply = desk.ask("long")
    assert (reply.status, reply.ending) == ("failed", "provider")
    assert len(desk.asked) == 5


# --- settings ---


def test_the_pace_follows_the_settings_of_the_person():
    assert chat_pace(HeinzelSettings()) == TurnPace(requests=40, seconds=600, history_bytes=48_000)
    chosen = chat_pace(HeinzelSettings(chat_requests=12, chat_minutes=2, chat_history_kb=12))
    assert (chosen.requests, chosen.seconds, chosen.history_bytes, chosen.calls) == (12, 120, 12_000, 48)
    assert {"chat_requests", "chat_minutes", "chat_history_kb"} <= HeinzelSettings.ignored_in_project
    assert chat_pace(object()) == TurnPace()  # settings an older hz loaded before it was updated in place


def test_a_schedule_keeps_its_own_limit_whatever_a_chat_turn_may():
    [limit] = [item.le for item in ScheduleBinding.model_fields["timeout_seconds"].metadata if hasattr(item, "le")]
    assert limit == 120
