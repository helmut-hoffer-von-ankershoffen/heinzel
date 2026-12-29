"""Offline executable fixtures only; fake admission is not real CLI conformance evidence."""

import asyncio
import inspect
import json
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import BaseModel
from pydantic_ai import Agent, Tool
from pydantic_ai.exceptions import OutputRetriesExceeded
from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    RetryInfo,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.tools import ToolDefinition
from pydantic_ai.usage import RequestUsage, UsageLimits

from heinzel import HeinzelError
from heinzel.kernel import ProcessOutcome
from heinzel.modules.heinzel import _claude_beside
from heinzel.modules.heinzel._claude_subscription_model import (
    CONTRACT_OPTIONS,
    SubscriptionAdmission,
    SubscriptionDeniedError,
    _run_cancelable,
)
from heinzel.modules.heinzel._claude_subscription_model import ClaudeSubscriptionModel as _ClaudeSubscriptionModel
from heinzel.modules.heinzel._engine import LONGEST_ANSWER, build_agent
from heinzel.services.core._claude_wire import answering
from heinzel.testing import scaled
from tests._fake_claude import request_of


class FixtureSlots:
    def reserve(self, *args):
        pass


def fixture_model(*args, **kwargs):
    return _ClaudeSubscriptionModel(*args, slots=FixtureSlots(), turn_id="fixture", **kwargs)


pytestmark = pytest.mark.unit
HELP = " ".join(CONTRACT_OPTIONS)


class FixtureVerifier:
    def __init__(self, allow=True):
        self.allow = allow
        self.seen = []

    def verify(self, executable, digest, version, flags, policy):
        self.seen.append((executable, digest, version, flags, policy))
        return self.allow


def fake_cli(tmp_path: Path, version="2.1.312", extra="", help=HELP) -> Path:  # noqa: A002
    executable = tmp_path / "fake-claude"
    executable.write_text(
        f"""#!{sys.executable}
import json, sys
if sys.argv[1:] == ["--version"]:
    print({version!r} + " (Claude Code)")
    raise SystemExit(0)
if sys.argv[1:] == ["--help"]:
    print({help!r})
    raise SystemExit(0)
assert "--safe-mode" in sys.argv and "--restricted" in sys.argv
assert "--strict-mcp-config" in sys.argv and "--no-session-persistence" in sys.argv
assert sys.argv[sys.argv.index("--tools") + 1] == ""
assert sys.argv[sys.argv.index("--allowed-tools") + 1] == ""
assert sys.argv[sys.argv.index("--setting-sources") + 1] == ""
assert "--json-schema" in sys.argv
{extra}
{inspect.getsource(request_of)}
request = request_of(sys.argv[1:], sys.stdin.read())
assert "StructuredOutput is the only tool you have" in request["system"]
assert "private question" not in " ".join(sys.argv)
if len(request["messages"]) == 1:
    wire = {{"kind":"tool", "name":"use_tool", "arguments":{{"name":"fixture:read", "arguments":{{}}}}, "text":None}}
else:
    wire = {{"kind":"text", "name":None, "arguments":None, "text":"A local response"}}
print(json.dumps({{"type":"result", "subtype":"success", "is_error":False, "structured_output":wire,
                  "permission_denials":[], "total_cost_usd":999}}))
""",
        encoding="utf-8",
    )
    executable.chmod(0o700)
    return executable


def admission(**changes):
    return replace(
        SubscriptionAdmission(
            owner="u-" + "a" * 32,
            session="hz-01ARZ3NDEKTSV4RRFFQ69G5FAV",
            revision=1,
            max_requests=2,
            timeout_seconds=5,
            max_output_bytes=16_384,
        ),
        **changes,
    )


def parameters():
    return ModelRequestParameters(function_tools=[ToolDefinition(name="use_tool")], allow_text_output=True)


def test_fake_executable_roundtrip_preserves_unknown_subscription_cost_and_host_tool_boundary(tmp_path):
    verifier = FixtureVerifier()
    policy = admission()
    model = fixture_model(fake_cli(tmp_path), policy, verifier, lambda: policy)
    first = [ModelRequest(parts=[UserPromptPart(content="private question")])]
    response = asyncio.run(model.request(first, None, parameters()))
    assert len(response.parts) == 1
    assert isinstance(response.parts[0], ToolCallPart)
    assert response.parts[0].tool_name == "use_tool"
    assert response.usage.cost is None
    assert response.usage.unmeasured_requests == 1
    followup = [*first, response, ModelRequest(parts=[ToolReturnPart(tool_name="use_tool", content="host result")])]
    final = asyncio.run(model.request(followup, None, parameters()))
    assert isinstance(final.parts[0], TextPart)
    assert final.parts[0].content == "A local response"
    assert final.usage.cost is None
    assert all("private question" not in str(entry[3]) for entry in verifier.seen)
    with pytest.raises(HeinzelError, match="safely admitted"):
        asyncio.run(model.request(first, None, parameters()))


def test_pydantic_agent_roundtrip_dispatches_only_host_tool(tmp_path):
    policy = admission()
    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy)
    agent = Agent(model)
    calls = []

    @agent.tool_plain
    def use_tool(name: str, arguments: dict[str, object]) -> str:
        calls.append((name, arguments))
        return "host read result"

    result = asyncio.run(agent.run("hello"))
    assert result.output == "A local response"
    assert calls == [("fixture:read", {})]
    assert result.usage.cost is None


def test_unsupported_caps_and_model_settings_fail_closed_before_process(tmp_path):
    executable = fake_cli(tmp_path)
    for policy in (admission(dollar_cap=1.0), admission(total_token_cap=1000)):
        with pytest.raises(HeinzelError, match="cannot be enforced"):
            fixture_model(executable, policy, FixtureVerifier(), lambda policy=policy: policy)
    policy = admission()
    verifier = FixtureVerifier()
    model = fixture_model(executable, policy, verifier, lambda: policy)
    with pytest.raises(HeinzelError, match="safely admitted"):
        asyncio.run(
            model.request([ModelRequest(parts=[UserPromptPart(content="private")])], {"max_tokens": 20}, parameters())
        )
    assert verifier.seen == []


def test_untrusted_or_stale_admission_and_version_refuse_before_prompt(tmp_path):
    sentinel = tmp_path / "ran"
    executable = fake_cli(tmp_path, version="unknown", extra=f"open({str(sentinel)!r}, 'w').write('ran')")
    policy = admission()
    message = [ModelRequest(parts=[UserPromptPart(content="secret")])]
    for verifier, current, reason in [
        (FixtureVerifier(allow=False), lambda: policy, "access-changed"),
        (FixtureVerifier(), lambda: replace(policy, revision=2), "access-changed"),
        (FixtureVerifier(), lambda: policy, "version-unsupported"),
    ]:
        model = fixture_model(executable, policy, verifier, current)
        with pytest.raises(SubscriptionDeniedError) as error:
            asyncio.run(model.request(message, None, parameters()))
        assert error.value.reason == reason
        assert not sentinel.exists()


def test_closed_result_rejects_what_names_no_tool_or_has_extra_fields(tmp_path):
    policy = admission()
    executable = fake_cli(tmp_path)
    for wire in (
        {"kind": "tool", "name": "rm -rf ~", "arguments": {"command": "ignored"}, "text": None},
        {"kind": "tool", "name": "", "arguments": {}, "text": None},
        {"kind": "tool", "name": "", "arguments": None, "text": None},
        {"kind": "tool", "name": "fixture:read", "arguments": {}, "text": '{"page": 1}'},
        {"kind": "text", "name": None, "arguments": None, "text": "ok", "unexpected": "x"},
    ):

        def fake(command, *, _wire=wire, **_kwargs):
            from heinzel.modules.system.runner._process import Outcome

            if command[-1] == "--version":
                return Outcome(0, "2.1.312 (Claude Code)\n", "")
            if command[-1] == "--help":
                return Outcome(0, " ".join(CONTRACT_OPTIONS), "")
            return Outcome(
                0,
                json.dumps({"type": "result", "subtype": "success", "is_error": False, "structured_output": _wire}),
                "",
            )

        model = fixture_model(executable, policy, FixtureVerifier(), lambda: policy, execute=fake)
        with pytest.raises(HeinzelError, match="cannot verify"):
            asyncio.run(model.request([ModelRequest(parts=[UserPromptPart(content="private")])], None, parameters()))


def _answering(wire, sent=None, *, beside=(), alone=()):
    """A CLI that answers `wire`; in the same breath it took the answers in `beside`.

    In each message of `alone` before that, the model called tools by itself, and Claude Code said there are none.
    """
    asked = [{"type": "tool_use", "id": n, "name": "StructuredOutput", "input": each} for n, each in enumerate(beside)]
    taken = [{"type": "tool_result", "tool_use_id": n} for n in range(len(beside))]
    before = [{"type": kind, "message": {"content": parts}} for kind, parts in (("assistant", asked), ("user", taken))]
    tried = []
    for turn, calls in enumerate(alone):
        numbers = [f"m{turn}-{n}" for n in range(len(calls))]
        parts = [
            {"type": "tool_use", "id": n, "name": c[0], "input": c[1]} for n, c in zip(numbers, calls, strict=True)
        ]
        told = [{"type": "tool_result", "tool_use_id": n, "is_error": True, "content": "No such tool"} for n in numbers]
        tried += [{"type": "assistant", "message": {"id": f"m{turn}", "content": [part]}} for part in parts]
        tried += [{"type": "user", "message": {"content": told}}]
    result = {"type": "result", "subtype": "success", "is_error": False, "structured_output": wire}
    printed = "\n".join(json.dumps(line) for line in [*tried, *(before if beside else []), result])

    def fake(command, *, input=None, **_kwargs):  # noqa: A002 - the runner's keyword
        from heinzel.modules.system.runner._process import Outcome

        if command[-1] == "--version":
            return Outcome(0, "2.1.312 (Claude Code)\n", "")
        if command[-1] == "--help":
            return Outcome(0, " ".join(CONTRACT_OPTIONS), "")
        if sent is not None:
            sent.append(request_of(command, input))
        return Outcome(0, printed, "")

    return fake


CLOCK = {"name": "Tom", "title": "The time", "task": "Say what time it is.", "every_minutes": 60}


@pytest.mark.parametrize("name", ["heinzel:propose", "Bash"])  # one the host may know, one it never does
def test_a_tool_the_model_names_itself_is_that_same_call_of_use_tool(tmp_path, name):
    policy = admission()
    wire = {"kind": "tool", "name": name, "arguments": CLOCK, "text": None}
    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=_answering(wire))
    prompt = [ModelRequest(parts=[UserPromptPart(content="private")])]
    [part] = asyncio.run(model.request(prompt, None, parameters())).parts
    assert (part.tool_name, part.args) == ("use_tool", {"name": name, "arguments": CLOCK})


PAPERS = "mcp__PubMed__search_articles"
SLEEP = {"query": "sleep and memory"}


@pytest.mark.parametrize(
    ("offered", "asked", "goes_to"),
    [
        ([PAPERS], {"name": PAPERS, "arguments": SLEEP}, (PAPERS, SLEEP)),
        ([PAPERS], {"name": PAPERS}, (PAPERS, {})),
        (["file_make"], {"name": "mcp__hz__file_make", "arguments": SLEEP}, ("file_make", SLEEP)),
        # What this request does not list stays a call of `use_tool`, and the host refuses it: nobody offered it.
        ([], {"name": PAPERS, "arguments": SLEEP}, ("use_tool", {"name": PAPERS, "arguments": SLEEP})),
        ([PAPERS], {"name": "Bash", "arguments": SLEEP}, ("use_tool", {"name": "Bash", "arguments": SLEEP})),
        ([PAPERS], {"name": PAPERS, "arguments": "x"}, ("use_tool", {"name": PAPERS, "arguments": "x"})),
        ([PAPERS], {"name": "use_tool", "arguments": SLEEP}, ("use_tool", {"name": "use_tool", "arguments": SLEEP})),
    ],
)
def test_a_listed_tool_that_the_model_calls_through_use_tool_is_called_itself(tmp_path, offered, asked, goes_to):
    policy = admission()
    wire = {"kind": "tool", "name": "use_tool", "arguments": asked, "text": None}
    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=_answering(wire))
    tools = [ToolDefinition(name=name) for name in ["use_tool", *offered]]
    may = ModelRequestParameters(function_tools=tools, allow_text_output=True)
    [part] = asyncio.run(model.request([ModelRequest(parts=[UserPromptPart(content="private")])], None, may)).parts
    assert (part.tool_name, part.args) == goes_to


CANT = {"kind": "text", "name": None, "arguments": None, "text": "There is no such tool."}
PAPER = "mcp__PubMed__get_article"
ONE, TWO = (PAPERS, SLEEP), (PAPER, {"id": "1"})


@pytest.mark.parametrize(
    ("wire", "alone", "said"),
    [
        (CANT, [[("PubMed.search_articles", SLEEP)]], {"tried": ["PubMed.search_articles"]}),
        (CANT, [[ONE, TWO], [ONE]], {"tried": [PAPERS, PAPER]}),
        ({"kind": "tool", "name": PAPER, "arguments": TWO[1], "text": None}, [[ONE]], None),  # it found the way
        (CANT, [[("Bash", {"command": "ls"})]], None),
        (CANT, [[("mcp__weather__now", {})]], None),
        (CANT, [], None),
    ],
)
def test_an_answer_says_which_listed_tools_its_model_called_in_vain(tmp_path, wire, alone, said):
    policy = admission()
    fake = _answering(wire, beside=[wire], alone=alone)
    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=fake)
    listed = [ToolDefinition(name=name) for name in (PAPERS, PAPER)]
    may = ModelRequestParameters(function_tools=listed, allow_text_output=True)
    response = asyncio.run(model.request([ModelRequest(parts=[UserPromptPart(content="private")])], None, may))
    assert response.provider_details == said


def _turn_with_a_tool(tmp_path, steps, limits=None):
    """The report of a turn that has the tool `add`, what it called, and how often Claude Code was asked.

    Each of `steps` is what Claude Code answers and what its model called by itself before that.
    """
    policy, asked, done = admission(max_requests=6, max_output_bytes=128 * 1024), [], []

    def fake(command, **more):
        wire, alone = steps[min(len(asked), len(steps) - 1)]
        return _answering(wire, asked, beside=[wire], alone=alone)(command, **more)

    def add(one: int) -> str:
        done.append(one)
        return str(one)

    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=fake)
    agent = build_agent(model, "Be brief.", tools=[Tool(add)])
    return asyncio.run(agent.run("private", deps=None, usage_limits=limits)).output.report, done, len(asked)


ALONE = [[("add", {"one": 1})]]
ADDS = {"kind": "tool", "name": "add", "arguments": {"one": 1}, "text": None}


def test_a_model_that_took_a_tool_for_missing_is_asked_once_more(tmp_path):
    steps = [(CANT, ALONE), (ADDS, []), ({**CANT, "text": "It is 1."}, [])]
    assert _turn_with_a_tool(tmp_path, steps) == ("It is 1.", [1], 3)


def test_a_model_that_decides_against_a_tool_is_not_overruled_nor_asked_again(tmp_path):
    asks = {**CANT, "text": "Shall I add it?"}
    assert _turn_with_a_tool(tmp_path, [(CANT, ALONE), (asks, [])]) == ("Shall I add it?", [], 2)
    assert _turn_with_a_tool(tmp_path, [(CANT, ALONE), (asks, ALONE)]) == ("Shall I add it?", [], 2)


@pytest.mark.parametrize(("most", "requests"), [(1, 1), (2, 2)])
def test_the_last_request_of_a_turn_is_not_spent_on_asking_again(tmp_path, most, requests):
    steps = [(CANT, ALONE), ({**CANT, "text": "I could not look."}, [])]
    said, _, asked = _turn_with_a_tool(tmp_path, steps, UsageLimits(request_limit=most))
    assert (said, asked) == ((CANT if most == 1 else steps[1][0])["text"], requests)


def _turn(tmp_path, wires):
    """What a turn answers when Claude Code gives these answers, and the last thing it hears before each next one."""
    policy, sent = admission(max_requests=6, max_output_bytes=128 * 1024), []

    def fake(command, **more):
        return _answering(wires[min(len(sent), len(wires) - 1)], sent)(command, **more)

    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=fake)
    try:
        said = asyncio.run(build_agent(model, "Be brief.").run("private", deps=None)).output.report
    except OutputRetriesExceeded:
        said = None
    last = [request["messages"][-1][0] for request in sent[1:]]
    return said, [part.get("result", part.get("message")) for part in last]


def _report(text):
    return {"kind": "tool", "name": "final_result", "arguments": {"report": text}, "text": None}


@pytest.mark.parametrize("text", [None, "", " \n\t"])
def test_an_answer_without_words_goes_back_to_the_model(tmp_path, text):
    wordless = {"kind": "text", "name": None, "arguments": None, "text": text}
    said, heard = _turn(tmp_path, [wordless, _report("Done")])
    assert said == "Done"
    assert [[each["loc"] for each in errors] for errors in heard] == [[["report"]]]


def test_an_answer_in_words_takes_one_request(tmp_path):
    words = {"kind": "text", "name": None, "arguments": None, "text": "It is 13:00."}
    assert _turn(tmp_path, [words]) == ("It is 13:00.", [])


def test_an_answer_in_the_json_of_the_output_is_read_as_that(tmp_path):
    written = {"kind": "text", "name": None, "arguments": None, "text": '{"report": "It is 13:00."}'}
    assert _turn(tmp_path, [written]) == ("It is 13:00.", [])


@pytest.mark.parametrize(
    "text", ['{"beds": 3}\nThat is how the file looks.', '{"beds": 3}', '{"beds": {"one": "blue"}, "more": 1}']
)
def test_an_answer_that_begins_with_a_json_example_is_an_answer_in_words(tmp_path, text):
    assert _turn(tmp_path, [{"kind": "text", "name": None, "arguments": None, "text": text}]) == (text, [])


@pytest.mark.parametrize("letters", [2001, 8001, LONGEST_ANSWER])
def test_a_long_answer_in_words_takes_one_request_and_is_read_whole(tmp_path, letters):
    """The person has read these very words while they were written."""
    text = "The gate is green. " * 5000
    policy = admission(max_requests=6, max_output_bytes=128 * 1024)
    wire = {"kind": "text", "name": None, "arguments": None, "text": text[:letters]}
    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=_answering(wire))
    said = asyncio.run(build_agent(model, "Be brief.").run("private", deps=None)).output
    assert said.report == text[:letters]


def test_an_answer_too_long_for_any_field_goes_back_to_the_model(tmp_path):
    long = {"kind": "text", "name": None, "arguments": None, "text": "x" * (LONGEST_ANSWER + 1)}
    said, heard = _turn(tmp_path, [long, _report("Shorter")])
    assert (said, len(heard)) == ("Shorter", 1)


def test_a_report_without_words_goes_back_to_the_model(tmp_path):
    said, heard = _turn(tmp_path, [_report(" \n"), _report("Done")])
    assert said == "Done"
    assert len(heard) == 1
    assert "Your report has no words" in heard[0]


@pytest.mark.parametrize("wire", [{"kind": "text", "name": None, "arguments": None, "text": " "}, _report(" ")])
def test_no_answer_without_words_reaches_a_person(tmp_path, wire):
    said, heard = _turn(tmp_path, [wire])
    assert said is None
    assert len(heard) == 2


def test_a_slip_of_the_model_does_not_end_the_turn(tmp_path):
    policy = admission(max_requests=5)
    sent = []
    wires = [
        {"kind": "tool", "name": "clock_now", "arguments": {}, "text": None},  # no such tool, and no `use_tool`
        {"kind": "tool", "name": "add", "arguments": None, "text": None},  # as a real one did with a long list
        {"kind": "tool", "name": "add", "arguments": {"one": "x"}, "text": None},
        {"kind": "tool", "name": "add", "arguments": {"one": 1, "two": 2}, "text": None},
        {"kind": "text", "name": None, "arguments": None, "text": "3"},
    ]

    def fake(command, **more):
        return _answering(wires[len(sent)], sent)(command, **more)

    agent = Agent(fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=fake), retries=3)
    agent.tool_plain(add)
    assert asyncio.run(agent.run("private")).output == "3"
    heard = [part.get("result", part.get("message")) for request in sent[1:] for part in request["messages"][-1][:1]]
    assert "Unknown tool name: 'clock_now'. Available tools: 'add'" in heard[0]
    assert [each["loc"] for each in heard[1]] == [each["loc"] for each in heard[2]] == [["one"], ["two"]]
    assert heard[3] == "3"


def test_an_answer_in_words_is_the_output_when_a_text_is_all_it_needs(tmp_path):
    policy = admission()
    wire = {"kind": "text", "name": None, "arguments": None, "text": "It is 13:00."}
    report = {"type": "string", "maxLength": 20}

    def parts(*required, limit=20):
        fields = {"report": report | {"maxLength": limit}, "steps": {"type": "array"}}
        schema = {"type": "object", "properties": fields, "required": list(required)}
        output = ToolDefinition(name="final_result", kind="output", parameters_json_schema=schema)
        asks = ModelRequestParameters(output_tools=[output], allow_text_output=False)
        model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=_answering(wire))
        prompt = [ModelRequest(parts=[UserPromptPart(content="private")])]
        return asyncio.run(model.request(prompt, None, asks)).parts

    [part] = parts("report")
    assert (part.tool_name, part.args) == ("final_result", {"report": "It is 13:00."})
    wire["text"] = '{"report": "**Today**\\n- By 20:00"}'  # the output's arguments, written out
    [part] = parts("report")
    assert (part.tool_name, part.args) == ("final_result", {"report": "**Today**\n- By 20:00"})
    wire["text"] = '{"weather": "mild and dry"}'  # a sentence in a wrapping of its own: the engine asks once more
    assert [part.content for part in parts("report")] == [wire["text"]]
    wire["text"] = '{"weather": "mild"}'  # that can be what the person wanted to see
    assert parts("report")[0].args == {"report": wire["text"]}
    wire["text"] = "It is 13:00."
    for other in (parts("report", limit=3), parts("steps"), parts("report", "steps"), parts()):
        assert [part.content for part in other] == ["It is 13:00."]  # the engine asks for its output tool then


class Report(BaseModel):
    report: str


def test_an_answer_in_words_does_not_cost_a_second_request(tmp_path):
    """An agent leaves open how it gets its output; unless the bridge says how, words are refused and asked again."""
    policy, sent, used = admission(), [], []
    result = {"type": "result", "subtype": "success", "is_error": False, "permission_denials": []}
    spent = {"usage": {"input_tokens": 2, "cache_read_input_tokens": 90, "output_tokens": 7}, "total_cost_usd": 0.01}
    wire = {"kind": "text", "name": None, "arguments": None, "text": "It is 13:00."}

    def fake(command, *, input=None, **more):  # noqa: A002 - the runner's keyword
        outcome = _answering(wire, sent)(command, input=input, **more)
        return (
            outcome
            if command[-1].startswith("--")
            else replace(outcome, stdout=json.dumps({**result, **spent, "structured_output": wire}))
        )

    cli = fake_cli(tmp_path)
    model = fixture_model(cli, policy, FixtureVerifier(), lambda: policy, execute=fake, used=used.append)
    answer = asyncio.run(Agent(model, output_type=Report).run("What time is it?"))
    assert answer.output == Report(report="It is 13:00.")
    assert len(sent) == len(used) == 1
    assert (answer.usage.input_tokens, answer.usage.cache_read_tokens, answer.usage.output_tokens) == (92, 90, 7)
    assert answer.usage.cost is None  # a subscription is not billed for it
    assert used[0].cost_usd == 0.01


def test_what_a_failed_request_used_is_heard_too(tmp_path):
    policy, used = admission(), []

    def fake(command, **more):
        outcome = _answering({"kind": "neither"})(command, **more)
        if command[-1].startswith("--"):
            return outcome
        return replace(outcome, stdout=json.dumps({**json.loads(outcome.stdout), "usage": {"output_tokens": 7}}))

    cli = fake_cli(tmp_path)
    model = fixture_model(cli, policy, FixtureVerifier(), lambda: policy, execute=fake, used=used.append)
    with pytest.raises(HeinzelError, match="cannot verify"):
        asyncio.run(model.request([ModelRequest(parts=[UserPromptPart(content="private")])], None, parameters()))
    assert [use.output_tokens for use in used] == [7]


def test_an_empty_form_is_asked_for_once_more_and_ends_no_turn(tmp_path):
    """Claude Code answers with its form empty now and then; a run of the night must not end on that."""
    policy, sent = admission(), []
    empty = {"kind": "text", "name": None, "arguments": None, "text": None}
    whole = {"kind": "tool", "name": "final_result", "arguments": {"report": "All read."}, "text": None}

    def fake(command, **more):
        return _answering([empty, whole][len(sent)], sent)(command, **more)

    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=fake)
    assert asyncio.run(build_agent(model, "Do the job").run("go")).output.report == "All read."
    [wrong] = sent[1]["messages"][-1][0]["result"]
    assert (wrong["loc"], wrong["msg"]) == (["report"], "Field required")


def test_a_sentence_beside_the_report_costs_no_report(tmp_path):
    """Seen in a real run: the whole report in its field, and one sentence more about it in the field for words."""
    policy = admission()
    wire = {
        "kind": "tool",
        "name": "final_result",
        "arguments": {"report": "**Due today**"},
        "text": "Morning brief delivered in the report field.",
    }
    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=_answering(wire))
    done = asyncio.run(build_agent(model, "Do the job").run("go"))
    assert done.output.report == "**Due today**"
    assert "delivered" not in str(done.all_messages())


def add(one: int, two: int) -> str:
    """Add two numbers."""
    return str(one + two)


def test_an_omitted_name_only_ever_means_the_single_output_tool(tmp_path):
    policy = admission()
    executable = fake_cli(tmp_path)
    wire = {"kind": "tool", "name": None, "arguments": {"report": "Done"}, "text": None}
    prompt = [ModelRequest(parts=[UserPromptPart(content="private")])]
    host = ToolDefinition(name="use_tool")
    output = ToolDefinition(name="final_result", kind="output")
    both = ModelRequestParameters(function_tools=[host], output_tools=[output], allow_text_output=False)
    model = fixture_model(executable, policy, FixtureVerifier(), lambda: policy, execute=_answering(wire))
    response = asyncio.run(model.request(prompt, None, both))
    assert [(part.tool_name, part.args) for part in response.parts] == [("final_result", {"report": "Done"})]
    for unnamed in (
        parameters(),
        ModelRequestParameters(
            function_tools=[host], output_tools=[output, ToolDefinition(name="other", kind="output")]
        ),
    ):
        refused = fixture_model(executable, policy, FixtureVerifier(), lambda: policy, execute=_answering(wire))
        request = refused.request(prompt, None, unnamed)
        with pytest.raises(HeinzelError, match="cannot verify"):
            asyncio.run(request)


def test_what_names_the_output_and_fills_it_in_delivers_it_whatever_kind_it_says(tmp_path):
    """The smallest model writes `text` there, for its answer is a text; both fields say the same thing twice."""
    policy = admission()
    prompt = [ModelRequest(parts=[UserPromptPart(content="private")])]
    asks = ModelRequestParameters(
        function_tools=[ToolDefinition(name="use_tool")],
        output_tools=[ToolDefinition(name="final_result", kind="output")],
        allow_text_output=False,
    )

    def parts(name, **more):
        wire = {"kind": "text", "name": name, "arguments": {"report": "Done"}, "text": None, **more}
        model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=_answering(wire))
        return asyncio.run(model.request(prompt, None, asks)).parts

    # There is one output, so it needs no name; a sentence beside what fills it in is for nobody.
    for name, more in (("final_result", {}), (None, {}), ("final_result", {"text": "It is delivered."})):
        assert [(part.tool_name, part.args) for part in parts(name, **more)] == [("final_result", {"report": "Done"})]
    for name in ("Bash", "use_tool"):
        with pytest.raises(HeinzelError, match="cannot verify"):  # never a call of a tool
            parts(name)


LONG = 'She said "now", and\nthen {left}.'


@pytest.mark.parametrize(
    ("wire", "delivered"),
    [
        ({"kind": "text", "text": LONG, "arguments": {"steps": []}}, {"steps": [], "report": LONG}),
        ({"kind": "tool", "name": "final_result", "text": LONG, "arguments": {"steps": []}}, "the same"),
        ({"kind": "tool", "name": "final_result", "text": LONG}, {"report": LONG}),
        ({"kind": "tool", "name": "final_result", "text": LONG, "arguments": {"report": "Other"}}, {"report": "Other"}),
        ({"kind": "tool", "name": "use_tool", "text": '{"name": "look"}', "arguments": {}}, None),
    ],
)
def test_a_report_comes_as_plain_text_and_its_other_fields_beside_it(tmp_path, wire, delivered):
    policy = admission()
    fields = {"report": {"type": "string"}, "steps": {"type": "array"}}
    schema = {"type": "object", "properties": fields, "required": ["report"]}
    asks = ModelRequestParameters(
        function_tools=[ToolDefinition(name="use_tool")],
        output_tools=[ToolDefinition(name="final_result", kind="output", parameters_json_schema=schema)],
        allow_text_output=False,
    )
    sent = []
    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=_answering(wire, sent))
    request = model.request([ModelRequest(parts=[UserPromptPart(content="private")])], None, asks)
    if delivered is None:  # an action with its arguments in the place of a sentence: hz does not guess
        with pytest.raises(HeinzelError, match="cannot verify"):
            asyncio.run(request)
    else:
        [part] = asyncio.run(request).parts
        assert part.tool_name == "final_result"
        assert part.args == ({"steps": [], "report": LONG} if delivered == "the same" else delivered)
    assert 'text="the report"' in sent[0]["system"]


def test_what_the_model_asks_for_at_once_is_done_at_once_and_its_report_waits_for_it(tmp_path):
    policy = admission()
    look, week = ({"kind": "tool", "name": name, "arguments": {}} for name in ("hz.org_agenda", "hz.org_calendar"))
    early = {"kind": "tool", "name": "final_result", "arguments": {"report": "Without having looked"}}
    asks = ModelRequestParameters(
        function_tools=[ToolDefinition(name="mcp__hz__org_agenda"), ToolDefinition(name="mcp__hz__org_calendar")],
        output_tools=[ToolDefinition(name="final_result", kind="output")],
        allow_text_output=False,
    )

    def called(*beside):
        fake = _answering(beside[-1], beside=beside)
        model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=fake)
        prompt = [ModelRequest(parts=[UserPromptPart(content="private")])]
        return [part.tool_name for part in asyncio.run(model.request(prompt, None, asks)).parts]

    assert called(week, look) == ["mcp__hz__org_calendar", "mcp__hz__org_agenda"]
    assert called(look, look) == ["mcp__hz__org_agenda"]
    assert called(look, early) == ["mcp__hz__org_agenda"]
    assert called(early, early) == ["final_result"]


@pytest.mark.parametrize(
    ("arguments", "text", "said"),
    [
        ({"days": 2}, " First the agenda. ", ["First the agenda."]),
        ({}, "First the agenda.", ["First the agenda."]),
        ({"days": 2}, '{"days": 2}', []),
        ({"days": 2}, "  ", []),
    ],
)
def test_a_sentence_beside_an_action_goes_in_front_of_it(tmp_path, arguments, text, said):
    """The person reads it while the action runs; what is JSON is no sentence."""
    policy = admission()
    wire = {"kind": "tool", "name": "hz.org_agenda", "arguments": arguments, "text": text}
    asks = ModelRequestParameters(
        function_tools=[ToolDefinition(name="mcp__hz__org_agenda")],
        output_tools=[ToolDefinition(name="final_result", kind="output")],
        allow_text_output=False,
    )
    sent = []
    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=_answering(wire, sent))
    prompt = [ModelRequest(parts=[UserPromptPart(content="private")])]
    *words, call = asyncio.run(model.request(prompt, None, asks)).parts
    assert [part.content for part in words] == said
    assert (call.tool_name, call.args) == ("mcp__hz__org_agenda", arguments)
    assert "goes beside it, into text" in sent[0]["system"], "it hears where the sentence goes"


def test_a_sentence_beside_one_of_several_actions_loses_neither(tmp_path):
    policy = admission()
    first = {"kind": "tool", "name": "hz.org_agenda", "arguments": {"days": 2}, "text": "First the agenda."}
    second = {"kind": "tool", "name": "hz.org_calendar", "arguments": {}}
    asks = ModelRequestParameters(
        function_tools=[ToolDefinition(name="mcp__hz__org_agenda"), ToolDefinition(name="mcp__hz__org_calendar")],
        output_tools=[ToolDefinition(name="final_result", kind="output")],
        allow_text_output=False,
    )
    fake = _answering(second, beside=[first, second])
    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=fake)
    prompt = [ModelRequest(parts=[UserPromptPart(content="private")])]
    said, *parts = asyncio.run(model.request(prompt, None, asks)).parts
    assert said.content == "First the agenda."
    assert [(part.tool_name, part.args) for part in parts] == [
        ("mcp__hz__org_agenda", {"days": 2}),
        ("mcp__hz__org_calendar", {}),
    ]


def test_a_request_that_is_stopped_twice_is_counted_once():
    """The second stop comes while the process ends."""
    heard, begun, stops = [], threading.Event(), threading.Event()

    def execute(_command, *, cancel, **_more):
        begun.set()
        cancel.wait(scaled(5))
        stops.wait(scaled(5))
        return ProcessOutcome(None, "printed", "")

    async def main() -> None:
        task = asyncio.create_task(_run_cancelable(execute, ["claude"], cut=heard.append))
        await asyncio.to_thread(begun.wait, scaled(5))
        task.cancel()
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        stops.set()

    asyncio.run(main())
    assert len(heard) == 1


@pytest.mark.parametrize(
    ("text", "report"),
    [
        ('```json\n{"report": "Two things need you."}\n```', "Two things need you."),
        ('```  \n\n \n{"report": "Two things need you."}\n\n```\n', "Two things need you."),
        ('{"report": "Two things need you.", "title": "Your day"}', "Two things need you."),
        ('{"report": "She said "now" and left."}', None),
        ('{"answer": "Two things need you."}', None),
        ("```json\n{'report': 'Two things'}\n```", "the same"),  # no JSON, so perhaps what the person wanted to see
        ('```json\n{"port": 80}\n```', "the same"),
        ("{left} is what I would write.", "the same"),
    ],
)
def test_a_report_written_as_json_is_taken_out_or_asked_for_once_more(tmp_path, text, report):
    """The person reads it on Today and in a notification, and never its wrapping."""
    policy, sent = admission(), []
    replies = iter([{"kind": "text", "text": text}, {"kind": "text", "text": "Two things need you."}])

    def fake(command, *, input=None, **more):  # noqa: A002 - the runner's keyword
        if command[-1].startswith("--"):
            return _answering({})(command, input=input, **more)
        return _answering(next(replies), sent)(command, input=input, **more)

    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=fake)
    answer = asyncio.run(Agent(model, output_type=Report).run("What needs me?"))
    assert answer.output.report == (text if report == "the same" else report or "Two things need you.")
    assert len(sent) == (2 if report is None else 1)


def test_an_answer_of_blank_lines_is_read_at_once():
    """Looking for the end of a code fence took the longer, the more blank lines stood in it: each was tried anew."""
    before = time.process_time()
    assert _claude_beside.written_out("```json\n" + "\n" * 120_000 + "no end") is None
    assert time.process_time() - before < 1


@pytest.mark.parametrize(
    ("lines", "alias", "seconds", "use", "cost"),
    [
        # Two messages, one of them in two lines, and half a line at the end.
        (
            [
                {"id": "a", "model": "claude-haiku-5-5", "usage": {"input_tokens": 3, "output_tokens": 5}},
                {"id": "a", "model": "claude-haiku-5-5", "usage": {"input_tokens": 3, "output_tokens": 900}},
                {"id": "b", "model": "claude-haiku-5-5", "usage": {"cache_read_input_tokens": 9000}},
            ],
            "haiku",
            2,
            (3, 9000, 0, 900),
            "claude-haiku-5-5",
        ),
        # Nothing arrived: the most it can have been.
        ([], "sonnet", 60, (0, 0, 10_000, 6000), "claude-sonnet-5-5"),
        ([], None, 60, (0, 0, 10_000, 6000), "claude-opus-5-5"),
        ([{"id": "a", "model": "claude-of-tomorrow", "usage": {"input_tokens": 9}}], "haiku", 0, (9, 0, 0, 0), "haiku"),
    ],
)
def test_a_request_that_was_cut_off_counts_as_the_most_it_can_have_used(lines, alias, seconds, use, cost):
    from heinzel.modules.heinzel._cut_off import used

    printed = "\n".join(json.dumps({"type": "assistant", "message": line}) for line in lines) + '\n{"type": "assis'
    found = used(printed, 30_000, seconds, alias, stopped=True)
    assert (found.input_tokens, found.cache_read_tokens, found.cache_write_tokens, found.output_tokens) == use
    known = cost if "-" in cost else f"claude-{cost}-5-5"
    kept = {"cache_write_tokens": use[2], "cache_write_1h_tokens": use[2]}
    spent = RequestUsage(input_tokens=sum(use[:3]), cache_read_tokens=use[1], output_tokens=use[3], **kept)
    answer = ModelResponse(parts=[], usage=spent, model_name=known, provider_name="anthropic")
    assert found.cost_usd == pytest.approx(float(answer.cost().total_price), abs=1e-6)
    assert found.cost_usd > 0


def test_the_price_of_a_request_that_was_cut_off_is_the_one_claude_code_names():
    """A real request: Claude Code said $0.00098967 for it."""
    from heinzel.modules.heinzel._cut_off import used

    use = {"input_tokens": 2, "cache_read_input_tokens": 2967, "cache_creation_input_tokens": 529}
    message = {"id": "a", "model": "claude-haiku-5-5", "usage": use | {"output_tokens": 1708}}
    found = used(json.dumps({"message": message}), 30_000, 1, "haiku", stopped=True)
    assert found.cost_usd == pytest.approx(0.00098967, abs=1e-6)


def test_the_wire_never_shows_a_name_the_cli_would_take_for_a_tool_of_its_own(tmp_path):
    policy = admission()
    sent = []
    wire = {"kind": "tool", "name": "hz.org_calendar", "arguments": {"offset": 0}, "text": None}
    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=_answering(wire, sent))
    prompt = [
        ModelRequest(parts=[UserPromptPart(content="mcp__hz__x stands in my file")], instructions="Use mcp__hz__*."),
        ModelResponse(parts=[ToolCallPart("use_tool", {"name": "mcp__hz__org_agenda", "arguments": {}}, "1")]),
        ModelRequest(parts=[ToolReturnPart("use_tool", "mcp__hz__x is in the file", "1")]),
        ModelResponse(parts=[ToolCallPart("mcp__hz__org_agenda", {"name": "mcp__a__b"}, "2")]),
        ModelRequest(
            parts=[
                ToolReturnPart(
                    "wish", "There is mcp__hz__wish", "2", outcome="retried", retry=RetryInfo(cause="model_retry")
                )
            ]
        ),
    ]

    def answered(tools):
        asks = ModelRequestParameters(function_tools=[ToolDefinition(name=name) for name in tools])
        return asyncio.run(model.request(prompt, None, asks)).parts[0]

    direct = answered(["mcp__hz__org_calendar"])
    assert (direct.tool_name, direct.args) == ("mcp__hz__org_calendar", {"offset": 0})
    through = answered(["use_tool"])
    assert (through.tool_name, through.args) == (
        "use_tool",
        {"name": "mcp__hz__org_calendar", "arguments": {"offset": 0}},
    )
    said = [part for message in sent[0]["messages"] for part in message]
    assert "mcp__" not in sent[0]["system"]
    assert "- hz.org_calendar(" in sent[0]["system"]
    # The person's words, what a tool gave back and what a tool of others was given stay as they are.
    assert said == [
        {"message": "mcp__hz__x stands in my file"},
        {"call": "use_tool", "arguments": {"name": "hz.org_agenda", "arguments": {}}},
        {"result": "mcp__hz__x is in the file", "of": "use_tool"},
        {"call": "hz.org_agenda", "arguments": {"name": "mcp__a__b"}},
        {"result": "There is hz.wish", "of": "wish"},
    ]


def test_history_does_not_repeat_the_instructions_of_every_request(tmp_path):
    policy = admission()
    sent = []
    wire = {"kind": "text", "name": None, "arguments": None, "text": "ok"}
    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=_answering(wire, sent))
    history = [
        ModelRequest(parts=[UserPromptPart(content="first")], instructions="Long instructions"),
        ModelResponse(parts=[TextPart(content="reply")]),
        ModelRequest(parts=[UserPromptPart(content="second")], instructions="Long instructions"),
    ]
    asyncio.run(model.request(history, None, parameters()))
    assert sent[0]["system"].count("Long instructions") == 1
    assert sent[0]["messages"] == [[{"message": "first"}], [{"you": "reply"}], [{"message": "second"}]]


def test_permission_denial_cannot_be_reported_as_success(tmp_path):
    from heinzel.modules.system.runner._process import Outcome

    policy = admission()

    def fake(command, **_kwargs):
        if command[-1] == "--version":
            return Outcome(0, "2.1.312 (Claude Code)\n", "")
        if command[-1] == "--help":
            return Outcome(0, " ".join(CONTRACT_OPTIONS), "")
        return Outcome(
            0,
            json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": False,
                    "permission_denials": [{"tool_name": "Bash"}],
                    "structured_output": {"kind": "text", "name": None, "arguments": None, "text": "ok"},
                }
            ),
            "",
        )

    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=fake)
    with pytest.raises(HeinzelError, match="cannot verify"):
        asyncio.run(model.request([ModelRequest(parts=[UserPromptPart(content="private")])], None, parameters()))


def test_policy_revoked_during_slot_reservation_prevents_model_launch(tmp_path):
    from heinzel.modules.system.runner._process import Outcome

    policy = admission()
    current = [policy]
    launches = []

    class RevokingSlots:
        def reserve(self, *_args):
            current[0] = replace(policy, revision=2)

    def fake(command, **_kwargs):
        launches.append(command)
        if command[-1] == "--help":
            return Outcome(0, " ".join(CONTRACT_OPTIONS), "")
        return Outcome(0, "2.1.312 (Claude Code)\n", "")

    model = _ClaudeSubscriptionModel(
        fake_cli(tmp_path),
        policy,
        FixtureVerifier(),
        lambda: current[0],
        slots=RevokingSlots(),
        turn_id="fixture",
        execute=fake,
    )
    with pytest.raises(HeinzelError, match="AI access changed"):
        asyncio.run(model.request([ModelRequest(parts=[UserPromptPart(content="private")])], None, parameters()))
    assert [command[-1] for command in launches] == ["--version", "--help"]


def test_cli_reported_error_is_redacted_and_cannot_be_replayed(tmp_path):
    from heinzel.modules.system.runner._process import Outcome

    policy = admission()
    calls = []

    def fake(command, **_kwargs):
        if command[-1] == "--version":
            return Outcome(0, "2.1.312 (Claude Code)\n", "")
        if command[-1] == "--help":
            return Outcome(0, " ".join(CONTRACT_OPTIONS), "")
        calls.append(1)
        return Outcome(
            1,
            json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": True,
                    "permission_denials": [],
                    "result": "private provider details",
                }
            ),
            "",
        )

    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=fake)
    messages = [ModelRequest(parts=[UserPromptPart(content="private prompt")])]
    with pytest.raises(HeinzelError, match="reported an error") as error:
        asyncio.run(model.request(messages, None, parameters()))
    assert "private" not in str(error.value)
    with pytest.raises(HeinzelError, match="safely admitted"):
        asyncio.run(model.request(messages, None, parameters()))
    assert calls == [1]


@pytest.mark.parametrize(
    ("status", "code", "is_limit"),
    [
        (429, "usage_limit_reached", True),
        ("429", "usage_limit_reached", True),
        (429, "other", False),
        ("429.0", "usage_limit_reached", False),
        (True, "usage_limit_reached", False),
    ],
    ids=["integer", "string", "other-code", "other-status", "boolean"],
)
def test_usage_limit_classification_is_exact_and_redacted(tmp_path, status, code, is_limit):
    from heinzel.modules.heinzel._claude_subscription_model import SubscriptionUsageLimitError
    from heinzel.modules.system.runner._process import Outcome

    policy = admission()

    def fake(command, **_kwargs):
        if command[-1] == "--version":
            return Outcome(0, "2.1.312 (Claude Code)\n", "")
        if command[-1] == "--help":
            return Outcome(0, " ".join(CONTRACT_OPTIONS), "")
        return Outcome(
            1,
            json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": True,
                    "api_error_status": status,
                    "api_error": code,
                    "result": "private details",
                }
            ),
            "",
        )

    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=fake)
    with pytest.raises(HeinzelError) as error:
        asyncio.run(model.request([ModelRequest(parts=[UserPromptPart(content="private")])], None, parameters()))
    assert isinstance(error.value, SubscriptionUsageLimitError) is is_limit
    assert "private" not in str(error.value)
    if is_limit:
        assert "provider settings" in str(error.value)
        assert "will not retry automatically" in str(error.value)


def test_modern_retry_feedback_and_retried_tool_return_are_transported(tmp_path):
    from pydantic_ai.messages import RetryFeedbackPart, RetryInfo

    from heinzel.kernel import ProcessOutcome

    captured = []

    def fake(command, **kwargs):
        if command[-1] == "--version":
            return ProcessOutcome(0, "2.1.312 (Claude Code)\n", "")
        if command[-1] == "--help":
            return ProcessOutcome(0, " ".join(CONTRACT_OPTIONS), "")
        captured.append(request_of(command, kwargs["input"]))
        return ProcessOutcome(
            0,
            json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": False,
                    "structured_output": {"kind": "text", "name": None, "arguments": None, "text": "fixed"},
                }
            ),
            "",
        )

    policy = admission()
    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=fake)
    parts = [
        UserPromptPart(content="question"),
        ToolReturnPart(
            tool_name="use_tool", content="retry tool", outcome="retried", retry=RetryInfo(cause="model_retry")
        ),
        RetryFeedbackPart(content="retry output", retry=RetryInfo(cause="model_retry")),
    ]
    response = asyncio.run(model.request([ModelRequest(parts=parts)], None, parameters()))
    assert response.parts[0].content == "fixed"
    assert captured[0]["messages"] == [
        [
            {"message": "question"},
            {"result": "retry tool", "of": "use_tool", "takes": "- use_tool()"},  # what it takes, once more in full
            {"message": "retry output"},
        ]
    ]


REAL_2_1_321_OPTIONS = (Path(__file__).parents[2] / "fixtures/claude_code/2.1.321-options.txt").read_text(
    encoding="utf-8"
)


def _message():
    return [ModelRequest(parts=[UserPromptPart(content="private prompt")])]


@pytest.mark.parametrize("version", ["2.1.311", "2.1.321", "2.2.0", "3.0.0"])
def test_a_release_with_required_options_is_admitted(tmp_path, version):
    policy = admission()
    verifier = FixtureVerifier()
    executable = fake_cli(tmp_path, version=version, help=REAL_2_1_321_OPTIONS)
    model = fixture_model(executable, policy, verifier, lambda: policy)
    response = asyncio.run(model.request(_message(), None, parameters()))
    assert isinstance(response.parts[0], ToolCallPart)
    assert [seen[2] for seen in verifier.seen] == ["Claude Code option contract", version]


@pytest.mark.parametrize("version", ["2.1.321-beta", "2.1.0321", "Claude Code"])
def test_an_unrecognizable_release_is_refused_before_the_prompt(tmp_path, version):
    sentinel = tmp_path / "ran"
    executable = fake_cli(tmp_path, version=version, extra=f"open({str(sentinel)!r}, 'w').write('ran')")
    policy = admission()
    model = fixture_model(executable, policy, FixtureVerifier(), lambda: policy)
    with pytest.raises(SubscriptionDeniedError) as error:
        asyncio.run(model.request(_message(), None, parameters()))
    assert error.value.reason == "version-unsupported"
    assert "recognizable version" in str(error.value)
    assert not sentinel.exists()


def test_the_option_contract_is_proven_once_per_digest_and_again_after_an_update(tmp_path):
    from heinzel.modules.system.runner._process import Outcome

    executable = fake_cli(tmp_path)
    helps = []

    def fake(command, **_kwargs):
        if command[-1] == "--version":
            return Outcome(0, "2.1.312 (Claude Code)\n", "")
        if command[-1] == "--help":
            helps.append(1)
            return Outcome(0, " ".join(CONTRACT_OPTIONS), "")
        wire = {"kind": "text", "name": None, "arguments": None, "text": "fine"}
        return Outcome(
            0, json.dumps({"type": "result", "subtype": "success", "is_error": False, "structured_output": wire}), ""
        )

    def ask():
        policy = admission()
        asyncio.run(
            fixture_model(executable, policy, FixtureVerifier(), lambda: policy, execute=fake).request(
                _message(), None, parameters()
            )
        )

    ask()
    ask()
    assert len(helps) == 1
    executable.write_text(executable.read_text(encoding="utf-8") + "\n# updated\n", encoding="utf-8")
    ask()
    assert len(helps) == 2


def _result(**fields):
    return json.dumps({"type": "result", "subtype": "success", "is_error": False, **fields})


@pytest.mark.parametrize(
    ("reason", "version", "helped", "answer", "words"),
    [
        ("contract-unproven", "2.1.321", "-p --output-format --json-schema", None, "safety option"),
        ("timeout", "2.1.312", None, (None, "", ""), "did not answer in time"),
        ("process-failed", "2.1.312", None, (1, "private crash", "private"), "stopped without an answer"),
        ("output-invalid", "2.1.312", None, (0, "private text", ""), "cannot verify"),
        ("output-invalid", "2.1.312", None, (0, _result(structured_output={"kind": "x"}), ""), "cannot verify"),
        ("cli-error", "2.1.312", None, (1, _result(is_error=True, result="private body"), ""), "reported an error"),
    ],
    ids=["contract", "timeout", "process", "not-json", "schema", "cli-error"],
)
def test_every_refusal_keeps_a_typed_reason_and_plain_words_but_never_the_body(  # noqa: PLR0913, PLR0917 - one parametrized case
    tmp_path, caplog, reason, version, helped, answer, words
):
    from heinzel.modules.system.runner._process import Outcome

    def fake(command, **_kwargs):
        if command[-1] == "--version":
            return Outcome(0, f"{version} (Claude Code)\n", "")
        if command[-1] == "--help":
            return Outcome(0, helped or " ".join(CONTRACT_OPTIONS), "")
        return Outcome(*answer)

    policy = admission()
    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=fake)
    with caplog.at_level("WARNING"), pytest.raises(SubscriptionDeniedError) as error:
        asyncio.run(model.request(_message(), None, parameters()))
    assert error.value.reason == reason
    assert words in str(error.value)
    assert "private" not in str(error.value)
    assert "private" not in caplog.text
    assert [
        (r.event, r.reason) for r in caplog.records if getattr(r, "event", None) == "chat.subscription.refused"
    ] == [("chat.subscription.refused", reason)]


def test_unavailable_changed_and_refused_requests_say_what_happened(tmp_path):
    from heinzel.modules.system.runner._process import Outcome

    policy = admission()
    missing = fixture_model(tmp_path / "gone", policy, FixtureVerifier(), lambda: policy)
    with pytest.raises(SubscriptionDeniedError) as error:
        asyncio.run(missing.request(_message(), None, parameters()))
    assert error.value.reason == "unavailable"

    executable = fake_cli(tmp_path)

    def updating(command, **_kwargs):
        if command[-1] == "--help":
            return Outcome(0, HELP, "")
        executable.write_text(executable.read_text(encoding="utf-8") + "\n# updated\n", encoding="utf-8")
        return Outcome(0, "2.1.312 (Claude Code)\n", "")

    changed = fixture_model(executable, policy, FixtureVerifier(), lambda: policy, execute=updating)
    with pytest.raises(SubscriptionDeniedError) as error:
        asyncio.run(changed.request(_message(), None, parameters()))
    assert (error.value.reason, "probably an update" in str(error.value)) == ("executable-changed", True)

    refused = fixture_model(executable, policy, FixtureVerifier(), lambda: policy)
    with pytest.raises(SubscriptionDeniedError) as error:
        asyncio.run(refused.request(_message(), {"max_tokens": 1}, parameters()))
    assert error.value.reason == "refused"


def test_the_access_check_runs_the_same_admission_as_chat(tmp_path):
    from heinzel.modules.heinzel._claude_subscription_model import COMMAND_FLAGS, check_access
    from heinzel.modules.system.runner._process import Outcome

    executable = fake_cli(tmp_path)
    seen = []

    def fake(command, *, input=None, **_kwargs):  # noqa: A002 - the runner's keyword
        seen.append(command[1:])
        if command[-1] == "--version":
            return Outcome(0, "2.1.321 (Claude Code)\n", "")
        if command[-1] == "--help":
            return Outcome(0, REAL_2_1_321_OPTIONS, "")
        assert request_of(command, input)["messages"] == [[{"message": "Reply OK"}]]
        return Outcome(
            0, _result(structured_output={"kind": "text", "name": None, "arguments": None, "text": "OK"}), ""
        )

    assert check_access(executable, fake, "Reply OK", 5) == ("2.1.321", "OK")
    assert seen[:2] == [["--version"], ["--help"]]
    assert seen == [["--version"], ["--help"], [*COMMAND_FLAGS, "--system-prompt", answering(allow_text=True)]]
    assert 'StructuredOutput(kind="text"' in seen[2][-1]
    with pytest.raises(SubscriptionDeniedError) as error:
        check_access(executable, lambda command, **_: Outcome(0, "2.2.1 (Claude Code)\n", ""), "Reply OK", 5)
    assert error.value.reason == "contract-unproven"


def test_an_option_named_only_in_another_options_description_is_not_proven():
    from heinzel.modules.heinzel._claude_subscription_model import prove_contract
    from heinzel.modules.system.runner._process import Outcome

    prove_contract(Outcome(0, REAL_2_1_321_OPTIONS, ""), "2.1.321")
    lines = REAL_2_1_321_OPTIONS.splitlines()
    for option in ("--strict-mcp-config", "--tools", "-p"):
        kept = [line for line in lines if not line.lstrip().startswith((f"{option} ", f"{option},"))]
        text = "\n".join([*kept, f"  --restricted                          Restricted mode, like {option}"])
        with pytest.raises(SubscriptionDeniedError) as error:
            prove_contract(Outcome(0, text, ""), "2.1.321")
        assert error.value.reason == "contract-unproven"
    described = "  --other   " + " ".join(CONTRACT_OPTIONS)
    with pytest.raises(SubscriptionDeniedError):
        prove_contract(Outcome(0, described, ""), "2.1.321")


def test_a_process_that_cannot_start_is_unavailable_without_errno_or_path(tmp_path):
    from heinzel.modules.heinzel._claude_subscription_model import check_access

    executable = fake_cli(tmp_path)

    def refuse(command, **_kwargs):
        raise PermissionError(13, "Permission denied", "/private/path/claude")

    with pytest.raises(SubscriptionDeniedError) as error:
        check_access(executable, refuse, "Reply OK", 5)
    assert error.value.reason == "unavailable"
    assert "private" not in str(error.value)
    assert error.value.__cause__ is None
    policy = admission()
    model = fixture_model(executable, policy, FixtureVerifier(), lambda: policy, execute=refuse)
    with pytest.raises(SubscriptionDeniedError) as error:
        asyncio.run(model.request(_message(), None, parameters()))
    assert error.value.reason == "unavailable"
    assert "private" not in str(error.value)


def test_a_cli_error_says_what_to_do():
    words = str(SubscriptionDeniedError("cli-error"))
    assert words.endswith("then send the message again if it is still needed.")


def test_requests_the_bridge_cannot_carry_are_refused_before_any_process(tmp_path):
    from pydantic_ai.messages import ImageUrl

    policy = admission()
    executable = fake_cli(tmp_path)
    twice = ModelRequestParameters(function_tools=[ToolDefinition(name="a"), ToolDefinition(name="a")])
    image = [ModelRequest(parts=[UserPromptPart(content=[ImageUrl(url="https://example.com/a.png")])])]
    huge = [ModelRequest(parts=[UserPromptPart(content="x" * (513 * 1024))])]
    for messages, params, reason in (
        (_message(), twice, "refused"),
        (image, parameters(), "refused"),
        (huge, parameters(), "too-long"),  # its own reason: the turn shortens what it sends and asks once more
    ):
        verifier = FixtureVerifier()
        model = fixture_model(executable, policy, verifier, lambda: policy)
        with pytest.raises(SubscriptionDeniedError) as error:
            asyncio.run(model.request(messages, None, params))
        assert error.value.reason == reason
        assert verifier.seen == []


def test_changes_after_admission_or_between_requests_stop_the_turn(tmp_path):
    from heinzel.modules.system.runner._process import Outcome

    executable = fake_cli(tmp_path)
    policy = admission()

    def answering(command, **_kwargs):
        if command[-1] == "--version":
            return Outcome(0, "2.1.312 (Claude Code)\n", "")
        if command[-1] == "--help":
            return Outcome(0, HELP, "")
        wire = {"kind": "text", "name": None, "arguments": None, "text": "fine"}
        return Outcome(0, _result(structured_output=wire), "")

    model = fixture_model(executable, policy, FixtureVerifier(), lambda: policy, execute=answering)
    asyncio.run(model.request(_message(), None, parameters()))
    model._blocked = False  # a second request of the same turn, after the executable was replaced
    executable.write_text(executable.read_text(encoding="utf-8") + "\n# updated\n", encoding="utf-8")
    with pytest.raises(SubscriptionDeniedError) as error:
        asyncio.run(model.request(_message(), None, parameters()))
    assert error.value.reason == "executable-changed"

    class SecondCallRefuses(FixtureVerifier):
        def verify(self, *args):
            super().verify(*args)
            return len(self.seen) < 2

    checks = iter([policy, policy, replace(policy, revision=2)])
    for verifier, current, reason in (
        (SecondCallRefuses(), lambda: policy, "access-changed"),
        (FixtureVerifier(), lambda: next(checks), "access-changed"),
    ):
        home = tmp_path / type(verifier).__name__
        home.mkdir()
        fresh = fixture_model(fake_cli(home), policy, verifier, current, execute=answering)
        with pytest.raises(SubscriptionDeniedError) as error:
            asyncio.run(fresh.request(_message(), None, parameters()))
        assert error.value.reason == reason
