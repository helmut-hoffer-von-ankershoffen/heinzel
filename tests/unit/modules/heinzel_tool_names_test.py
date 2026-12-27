"""What hz writes to a model names each tool as the model is offered it: no other name leads to a call (ADR 0162)."""

import json
import re

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart

from heinzel.modules.heinzel._meant_tool import offered_as
from tests.unit.modules.heinzel_job_review_test import THINK, did, pip, turn  # noqa: F401
from tests.unit.modules.heinzel_message_test import Heard, crew  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

LONG = re.compile(r"mcp__hz__[\w*]+")


@pytest.fixture
def sent(pip) -> list[tuple[set[str], str]]:  # noqa: F811
    """Each request of a model by the key: the names it is offered, and every word of hz's that goes with them."""
    requests, answer = [], pip.model

    def model(messages, info):
        words = [info.instructions or "", *(str(part.content) for part in messages[0].parts)]
        for tool in [*info.function_tools, *info.output_tools]:
            words += [tool.description or "", json.dumps(tool.parameters_json_schema)]
        requests.append(({tool.name for tool in info.function_tools}, "\n".join(words)))
        return answer(messages, info)

    pip.model = model
    return requests


def wrongly_named(requests: list[tuple[set[str], str]]) -> set[str]:
    return {name for offered, words in requests for name in LONG.findall(words) if name not in offered}


def test_a_chat_hears_every_tool_by_the_name_it_calls_it_with(pip, sent):  # noqa: F811
    turn(pip, "day")
    [(offered, words)] = sent
    assert {"heinzel_change", "mcp__hz__life_day"} <= offered  # tools of both kinds: with that beginning and without
    assert "Call each tool by exactly the name it has in your list" in words
    assert wrongly_named(sent) == set()


@pytest.mark.parametrize("reads", [(), ("calendar",)])
def test_a_run_does_too(pip, sent, reads):  # noqa: F811
    pip.run(THINK, *reads)
    assert sent
    assert wrongly_named(sent) == set()


def test_a_call_with_that_beginning_reaches_the_tool_that_was_meant(pip, sent):  # noqa: F811
    pip.run(THINK)
    pip.said.clear(), sent.clear()
    turn(pip, "later", ("mcp__hz__heinzel_change", {"title": "Think twice"}))
    assert "Unknown tool name" not in "".join(pip.said)
    assert [each.job.title for each in pip.journal.standing(pip.session).jobs] == ["Think twice"]
    assert len(sent) == 2  # the call, and the answer after it


def test_its_lists_may_come_as_text_and_its_words_stay_words(crew):  # noqa: F811
    crew.make("Nele")
    crew.minds = {"Helmi": lambda _: "Done.", "Nele": lambda _: "I heard it."}
    calls = [ToolCallPart("mcp__hz__message_send", {"to": '["Nele"]', "text": '["milk", "bread"]'})]
    answer = crew.model

    def model(messages, info):
        if not calls:
            return answer(messages, info)
        crew.heard.append(("Helmi", Heard(messages, info)))
        return ModelResponse(parts=[calls.pop()])

    crew.model = model
    crew.says("Tell Nele what to buy.")
    message = crew.all()[0]
    assert ([each.name for each in message.to], message.text) == (["Nele"], '["milk", "bread"]')


def test_a_tool_nobody_offered_stays_unknown(pip):  # noqa: F811
    turn(pip, "later", ("mcp__hz__job_tell", {}))
    assert "Unknown tool name: 'mcp__hz__job_tell'" in pip.said[1]


@pytest.mark.parametrize(
    ("name", "listed", "meant"),
    [
        ("mcp__hz__wake_me", {"wake_me"}, "wake_me"),
        ("mcp__hz__wake_me", {"wake_me", "mcp__hz__wake_me"}, "mcp__hz__wake_me"),
        ("mcp__hz__wake_me", {"todo"}, "mcp__hz__wake_me"),
        ("mcp__mail__wake_me", {"wake_me"}, "mcp__mail__wake_me"),
        ("wake_me", {"mcp__hz__wake_me"}, "wake_me"),
    ],
)
def test_only_hz_s_own_beginning_is_taken_off_and_only_for_what_is_listed(name, listed, meant):
    assert offered_as(name, listed) == meant
