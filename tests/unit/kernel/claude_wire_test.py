"""How a conversation reaches Claude Code: the unchanging part in front, one block a message, and what it used."""

import json

import pytest

from heinzel.services.core._claude_code import COMMAND_FLAGS
from heinzel.services.core._claude_wire import (
    MAX_ARGUMENT,
    ClaudeUse,
    answering,
    answers,
    delivering,
    results,
    sent,
    use_of,
)
from tests._fake_claude import request_of

pytestmark = pytest.mark.unit

RESULT = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "total_cost_usd": 0.0036,
    "usage": {
        "input_tokens": 2,
        "cache_creation_input_tokens": 372,
        "cache_read_input_tokens": 7200,
        "output_tokens": 136,
    },
    "modelUsage": {"small-helper": {"outputTokens": 3}, "claude-sonnet-5-5": {"outputTokens": 133}},
}


def _blocks(stdin):
    [line] = stdin.splitlines()
    return [block["text"] for block in json.loads(line)["message"]["content"]]


def test_the_unchanging_part_is_an_option_and_the_conversation_is_not():
    options, stdin = sent("Who you are", ["one\u2028two", "three"])
    assert options == ["--system-prompt", "Who you are"]
    assert _blocks(stdin) == ["one\u2028two", "three"]


def test_a_longer_conversation_starts_with_the_very_same_bytes():
    """Only then does the model's cache hold what was sent before."""
    short, long = (sent("Who you are", blocks)[1] for blocks in (["one"], ["one", "two"]))
    assert long.startswith(short.removesuffix("]}}\n"))


def test_what_is_too_long_for_a_command_line_goes_first_in_the_conversation():
    system = "ü" * (MAX_ARGUMENT // 2 + 1)
    options, stdin = sent(system, ["one"])
    assert len(options[1]) < 200
    assert _blocks(stdin) == [system, "one"]


@pytest.mark.parametrize("allow_text", [True, False])
def test_the_model_hears_whether_a_plain_text_will_do(allow_text):
    assert ('text="your response"' in answering(allow_text=allow_text)) is allow_text


def test_the_one_output_of_a_turn_is_delivered_as_a_plain_text():
    words = answering(allow_text=False, deliver=delivering("final_result", "report"))
    assert 'StructuredOutput(kind="text", text="the report")' in words
    assert "listed outputs" not in words


def test_the_answers_may_not_leave_out_what_was_lost_on_the_way():
    """The CLI passes arguments it cannot read as null where null is allowed, and hz would then lose the answer."""
    schema = json.loads(COMMAND_FLAGS[COMMAND_FLAGS.index("--json-schema") + 1])
    assert {name: field["type"] for name, field in schema["properties"].items()} == {
        "kind": "string",
        "name": "string",
        "arguments": "object",
        "text": "string",
    }
    assert schema["required"] == ["kind"]  # for one more, the model would write a long answer a second time


def test_every_answer_that_was_taken_is_found_and_no_refused_one():
    def asks(tool, number, **given):
        return {"type": "tool_use", "id": number, "name": tool, "input": given}

    def says(number, **more):
        return {"type": "tool_result", "tool_use_id": number, "content": "", **more}

    lines = [
        {"type": "assistant", "message": {"content": [asks("StructuredOutput", "1", kind="?"), asks("hz.look", "2")]}},
        {"type": "user", "message": {"content": [says("1", is_error=True), says("2", is_error=True)]}},
        {"type": "assistant", "message": {"content": [asks("StructuredOutput", n, name=n) for n in "345"]}},
        {"type": "user", "message": {"content": [says("3"), says("4")]}},
        {"type": "user", "message": {"content": "words"}},
        {"type": "user", "message": None},
        RESULT,
    ]
    assert answers("\n".join(["no json", *map(json.dumps, lines)])) == [{"name": "3"}, {"name": "4"}]


def test_the_result_is_found_among_the_other_lines():
    lines = [json.dumps({"type": "system"}), "no json", json.dumps(["result"]), json.dumps(RESULT), ""]
    assert results("\n".join(lines)) == [RESULT]


def test_what_a_request_used_is_read_from_its_result():
    use = use_of(json.dumps(RESULT))
    assert use == ClaudeUse("claude-sonnet-5-5", 2, 7200, 372, 136, 0.0036)
    assert use.all_input == 7574


@pytest.mark.parametrize(
    "result",
    [
        {},
        {"type": "result"},
        {"type": "result", "usage": "much", "total_cost_usd": "a lot", "modelUsage": []},
        {"type": "result", "usage": {"input_tokens": -1, "output_tokens": True}, "total_cost_usd": float("nan")},
    ],
)
def test_numbers_that_are_none_are_not_guessed(result):
    assert use_of(json.dumps(result)) is None


def test_the_shared_fake_reads_a_request_back():
    system = "The listed actions; ? marks:\n- look(page: integer): Look.\n\nThe listed outputs:\n- done(report: string)"
    options, stdin = sent(system, ['{"message":"Hi"}'])
    request = request_of(options, stdin)
    assert (request["tools"], request["outputs"]) == (["look"], ["done"])
    assert request["messages"] == [[{"message": "Hi"}]]
