"""An answer with words in it reaches the person, also when its model ticks “nothing to do” beside it (ADR 0239)."""

import json

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart

from heinzel.modules.heinzel._deed_check import WordsAreAnAnswer, checks_of
from heinzel.modules.heinzel._job_turn import JobTurn
from tests.unit.modules.heinzel_message_test import Crew, Heard, crew  # noqa: F401 - the fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

SOFA = "Verkaufen lohnt sich nur, wenn es noch gut erhalten ist."


def answers(crew: Crew, *payloads: dict | str) -> list[str]:  # noqa: F811
    """Let Helmi end its turn with these, one for each request; what it heard before each of them."""
    heard: list[str] = []

    def model(messages, info):
        heard.append(str(messages[-1].parts[-1].content))
        crew.heard.append(("Helmi", Heard(messages, info)))
        payload = payloads[min(len(heard), len(payloads)) - 1]
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, payload)])

    crew.model = model
    return heard


@pytest.mark.parametrize(
    "beside",
    [
        {},
        {"reason": None, "draft": None, "amendment": None, "question": None, "summary": None, "lessons": []},
        {"summary": "Selling or giving away"},
    ],
)
@pytest.mark.parametrize("as_text", [False, True])
def test_in_a_chat_an_answer_with_words_is_taken_at_once(crew: Crew, beside, as_text):  # noqa: F811
    payload = {"report": SOFA, "nothing_to_do": True} | beside
    heard = answers(crew, json.dumps(payload) if as_text else payload)
    crew.says("Soll ich das Sofa verkaufen?")
    assert len(heard) == 1
    assert crew.chat_of("Helmi")[-1][1] == SOFA


@pytest.mark.parametrize("reason", [None, "It only asks"])
def test_a_question_beside_the_tick_reaches_the_person_too(crew: Crew, reason):  # noqa: F811
    asked = "How old is the sofa?"
    heard = answers(crew, {"report": SOFA, "nothing_to_do": True, "question": asked, "reason": reason})
    crew.says("Shall I sell the sofa?")
    assert len(heard) == 1
    assert asked in crew.chat_of("Helmi")[-1][1]


@pytest.mark.parametrize(
    "beside",
    [
        {"draft": {"text": "x", "output": "x", "contract_version": 1, "done_when": []}},
        {"amendment": {"text": "Another contract", "reason": "It fits better"}},
        {"amendment": {"text": "Another contract", "reason": "It fits better"}, "reason": "Unchanged"},
        {"report": "  "},
    ],
)
def test_work_beside_the_tick_and_an_empty_answer_are_still_refused(crew: Crew, beside):  # noqa: F811
    heard = answers(crew, {"report": SOFA, "nothing_to_do": True} | beside, {"report": "Sell it."})
    crew.says("Shall I sell the sofa?")
    assert len(heard) == 2
    assert crew.chat_of("Helmi")[-1][1] == "Sell it."


def test_a_run_keeps_the_rule_that_silence_needs_a_reason():
    checks = checks_of(None, JobTurn("Morning brief, 7:00", None, frozenset()))
    assert not any(isinstance(each, WordsAreAnAnswer) for each in checks)
