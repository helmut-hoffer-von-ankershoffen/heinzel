"""Who hears the profile of the person: every turn that works for them, none whose answer is published (ADR 0218)."""

import asyncio
import json

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel

from heinzel import CurrentUser
from heinzel.modules.heinzel._engine import TurnLimits
from heinzel.modules.heinzel._interactive_turn import InteractiveTurn
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._person_profile import BEGINS, person_profile, profile_line, write_profile
from heinzel.modules.heinzel._session_models import MessageRequest
from tests.unit.modules import (
    heinzel_job_cases_test,
    heinzel_message_test,
    heinzel_note_tools_test,
    heinzel_own_schedule_test,
    long_turn_test,
)

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

TEXT = "Short answers. No exclamation marks."
NEWER = "Short answers. Rhymes are welcome."
HELPER = "mcp__hz__helper"
chats = heinzel_note_tools_test.chats
crew = heinzel_message_test.crew
house = heinzel_own_schedule_test.house
berlin = heinzel_own_schedule_test.berlin
pip = heinzel_job_cases_test.pip


@pytest.fixture
def desk(make_kernel):
    yield from long_turn_test.desk_on(make_kernel(builtins=True))


def save(kernel, text=TEXT):
    """Write the profile, and what a turn hears of it."""
    write_profile(NoteBook(kernel), NoteBy(), text, person_profile(kernel).version)
    line = profile_line(kernel)
    assert line is not None
    assert text in line
    return line


def test_every_answer_in_a_chat_hears_it_the_same_until_it_changes(chats):
    line = json.dumps(save(chats.kernel), ensure_ascii=False)
    helmi, sunday = chats.new("Helmi"), chats.new("Sunday")
    heard = []
    for session in (helmi, helmi, sunday):
        chats.say(session, "Hello")
        heard.append(chats.heard[0])
    assert [each.count(line) for each in heard] == [1, 1, 1]
    newer = json.dumps(save(chats.kernel, NEWER), ensure_ascii=False)
    chats.say(helmi, "Hello")
    assert newer in chats.heard[0]
    assert TEXT not in chats.heard[0]


def test_a_run_of_a_job_hears_it(pip):
    line = save(pip.kernel)
    pip.run(HeinzelJob(job_id="hour", title="The time", task="Say the time.", when=JobWhen(times=["08:00"])))
    assert pip.said[0].count(line) == 1


def test_a_heinzel_that_wakes_itself_hears_it(house):
    line = save(house.kernel)
    house.says(heinzel_own_schedule_test.WASHING)
    house.wait(minutes=60)
    house.tick()
    assert house.prompts[-1].count(line) == 1


def test_a_heinzel_that_a_message_woke_hears_it(crew):
    line = save(crew.kernel)
    session = crew.make("Nele")
    crew.minds = {"Nele": lambda _: "I read it."}
    crew.write("Helmi", "Nele", "How are you?", own_word=True)
    crew.wakes.look([session])
    crew.settle()
    [prompt] = [heard.prompt for name, heard in crew.heard if name == "Nele" and heard.request == 0]
    assert prompt.count(line) == 1


def test_a_helper_hears_it(desk):
    line = save(desk.chat._tools_kernel)
    helped = []

    def respond(messages, info):
        if (info.instructions or "").startswith("You are a helper of a Heinzel"):
            helped.append(info.instructions)
            return long_turn_test.say(info, "found")
        if not any(isinstance(part, ToolReturnPart) for part in messages[-1].parts):
            return ModelResponse(parts=[ToolCallPart(HELPER, {"task": "alpha"})])
        return long_turn_test.say(info, "done")

    desk.respond = respond
    desk.ask("one")
    assert [each.count(line) for each in helped] == [1]


@pytest.mark.parametrize("published", [True, False])
def test_a_turn_whose_answer_is_published_hears_nothing_of_it(chats, published):
    line = save(chats.kernel)
    session, heard = chats.new("Helmi"), []

    def model(messages, info):
        heard.append(str(messages) + str(info.instructions))
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"report": "A draft."})])

    chats.crud.accept(session, MessageRequest(request_id="request", text="Write a draft"))
    asyncio.run(
        InteractiveTurn(chats.crud).run(
            session,
            "request",
            FunctionModel(model),
            limits=TurnLimits(),
            user_proposal_policy=None if published else lambda: True,
            playbook_kernel=chats.kernel,
        )
    )
    assert heard
    assert (BEGINS in heard[0]) is not published
    assert (TEXT in heard[0]) is not published
    assert line


def test_nobody_hears_it_while_the_switch_is_off(chats, monkeypatch):
    save(chats.kernel)
    monkeypatch.setenv("HZ_HEINZEL_PROFILE", "false")
    with chats.kernel.resolve(CurrentUser).local("cli"):
        chats.say(chats.new("Helmi"), "Hello")
    assert BEGINS not in chats.heard[0]
