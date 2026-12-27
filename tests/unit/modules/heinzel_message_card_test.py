"""An asked Heinzel says only what is so: a change that waits on a card is never told as done (ADR 0217).

Everything in here is made up.
"""

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from heinzel.modules.heinzel._message_models import MAX_TEXT
from heinzel.modules.heinzel._message_turn import WakeTools
from tests.unit.modules.heinzel_message_test import EARLY, Crew, Heard, asks, crew, job  # noqa: F401
from tests.unit.modules.user_chat_plugin_test import Plugin, Settings, service

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
DONE = "Done: my box search now looks for 40."
WAITS = "Not changed yet: it waits for a yes on the card in the chat with Karl."
CHANGE = ("job_change", {"task": "Look for 40 boxes."})


@pytest.fixture
def boxes(crew):  # noqa: F811
    """Karl looks for boxes, and an AI may ask for several tools in one step."""
    crew.make("Karl", job("Boxes", "Look for 30 boxes."))
    one = crew.model

    def several(messages, info):
        done = (
            crew.minds["Karl"](Heard(messages, info)) if "You are Karl." in str(messages[0].parts[-1].content) else ""
        )
        if not isinstance(done, list):
            return one(messages, info)
        crew.heard.append(("Karl", Heard(messages, info)))
        return ModelResponse(parts=[ToolCallPart(tool, arguments) for tool, arguments in done])

    crew.chat = service(
        crew.crud, crew.user, Plugin(lambda name: FunctionModel(several, model_name=name)), Settings(), []
    )
    crew.chat._playbook_kernel = crew.kernel
    crew.wakes._chat = crew.chat
    return crew


def answer(heard: Heard, text: str) -> tuple[str, dict]:
    return "message_send", {"text": text, "answers": heard.asked()[-1]["id"]}


def asked(crew: Crew, *, outside: bool) -> list[str]:  # noqa: F811
    """Karl was asked for 40 boxes, after a page was read or not: what it then wrote to Helmi."""
    crew.write("Helmi", "Karl", "We need 40 boxes, not 30.", own_word=True, outside=outside, waits=True)
    crew.wakes.look([crew.ids["Karl"]])
    crew.settle()
    return [each.text for each in crew.all() if each.by.name == "Karl"]


@pytest.mark.parametrize("change_first", [True, False])
def test_an_answer_beside_a_change_goes_out_only_when_it_is_known_what_became_of_it(boxes, change_first):
    """The critic's case: “done” was sent in the same step in which the change became a card."""

    def karl(heard: Heard):
        if heard.request == 0:
            both = [CHANGE, answer(heard, DONE)]
            return both if change_first else both[::-1]
        if heard.request == 1:
            assert any("Not sent" in each for each in heard.answers)
            return answer(heard, "It is ready for you to say yes.")
        return "Told Helmi."

    boxes.minds["Karl"] = karl
    assert asked(boxes, outside=True) == [f"It is ready for you to say yes.\n{WAITS}"]
    assert len(boxes.journal.standing(boxes.ids["Karl"]).asks) == 1


@pytest.mark.parametrize("named", [True, False])
def test_an_answer_sent_before_the_change_became_a_card_is_followed_by_that_it_waits(boxes, named):
    """“Done” went out in an earlier step than the change: whoever asked has to hear what is so."""

    def karl(heard: Heard):
        if heard.request == 0:
            return answer(heard, DONE) if named else ("message_send", {"text": DONE, "to": ["Helmi"]})
        return CHANGE if heard.request == 1 else "Told Helmi."

    boxes.minds["Karl"] = karl
    assert asked(boxes, outside=True) == [DONE, WAITS]
    assert len(boxes.journal.standing(boxes.ids["Karl"]).asks) == 1


def test_an_answer_behind_a_change_that_counts_goes_out_at_once(boxes):
    boxes.minds["Karl"] = lambda heard: [CHANGE, answer(heard, DONE)] if heard.request == 0 else "Told Helmi."
    assert asked(boxes, outside=False) == [DONE]
    assert boxes.journal.standing(boxes.ids["Karl"]).jobs[0].job.task == "Look for 40 boxes."


def test_an_answer_beside_a_change_that_was_refused_is_not_sent(boxes):
    def karl(heard: Heard):
        if heard.request == 0:
            return [("job_change", {"job_id": "job-shoes", "task": "Look for 40."}), answer(heard, DONE)]
        return answer(heard, "I have no such job.") if heard.request == 1 else "Told Helmi."

    boxes.minds["Karl"] = karl
    assert asked(boxes, outside=False) == ["I have no such job."]


@pytest.mark.parametrize(
    "change",
    [
        CHANGE,
        ("job_change", {"at": ["05:45"]}),
        ("role_change", {"role": "Looks for 40 boxes."}),
        ("wake_me", {"do": "add", "what": "Boxes", "prompt": "Look for 40 boxes.", "at": ["05:45"]}),
    ],
)
def test_what_waits_on_a_card_is_said_with_the_answer_whatever_the_answer_says(boxes, change):
    def karl(heard: Heard):
        return change if heard.request == 0 else answer(heard, DONE) if heard.request == 1 else "Told Helmi."

    boxes.minds["Karl"] = karl
    assert asked(boxes, outside=True) == [f"{DONE}\n{WAITS}"]


def test_a_long_answer_still_says_that_it_waits(boxes):
    def karl(heard: Heard):
        return CHANGE if heard.request == 0 else answer(heard, "x" * MAX_TEXT) if heard.request == 1 else "Told Helmi."

    boxes.minds["Karl"] = karl
    [text] = asked(boxes, outside=True)
    assert text.endswith(f"\n{WAITS}")
    assert len(text) <= MAX_TEXT


def test_an_answer_hz_sends_for_it_says_that_it_waits_too(boxes):
    boxes.minds["Karl"] = lambda heard: CHANGE if heard.request == 0 else DONE
    boxes.write("Helmi", "Karl", "We need 40 boxes, not 30.", own_word=False, waits=True)
    boxes.wakes.look([boxes.ids["Karl"]])
    boxes.settle()
    assert [each.text for each in boxes.all() if each.by.name == "Karl"] == [f"{DONE}\n{WAITS}"]


def test_the_one_who_asked_hears_that_it_waits(boxes, monkeypatch):
    """What reaches the model of the chat, and what the person reads there."""
    monkeypatch.setattr("heinzel.modules.heinzel._message_tools.TalkTools._outside", lambda _: True)
    boxes.minds["Karl"] = lambda heard: (
        CHANGE if heard.request == 0 else answer(heard, DONE) if heard.request == 1 else "Told Helmi."
    )
    boxes.minds["Helmi"] = asks("Karl", "We need 40 boxes, not 30.")
    said = boxes.says("Tell the box one we need 40, not 30.")
    assert WAITS in said
    assert "What waits for a yes is not done" in said


def test_it_hears_that_only_the_call_puts_a_card_there(boxes):
    """Haiku wrote that the change waits for a yes and had not made it: there was nothing to press."""
    boxes.minds["Karl"] = lambda heard: answer(heard, "It waits.") if heard.request == 0 else "Told Helmi."
    asked(boxes, outside=True)
    prompt = next(heard.prompt for name, heard in boxes.heard if name == "Karl")
    assert "Call the tool for it first, before you answer: only that puts the card there" in prompt


def test_a_change_that_no_step_counted_holds_no_answer_back(boxes):
    tools = WakeTools(boxes.crud, boxes.ids["Karl"], boxes.kernel, turn="turn-1", news=[], clean=True)
    tools.dispatch("job_change", {"at": ["05:45"]})
    assert tools._not_now(None) == ""
