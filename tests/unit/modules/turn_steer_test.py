"""Words sent while a Heinzel works reach it at its next step; without one they are the next message (ADR 0157)."""

import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelMessage, UserPromptPart
from pydantic_ai.models.function import FunctionModel

from heinzel import HeinzelError
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _session_crud, _steer
from heinzel.modules.heinzel._about_a_card import accept
from heinzel.modules.heinzel._point_models import Pointed
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._steer import TAKEN_IN
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_pace import TurnPace
from heinzel.testing import scaled
from tests.unit.modules.heinzel_between_support import elsewhere
from tests.unit.modules.long_turn_test import Models, desk, look, say, size, time_is_up  # noqa: F401 - fixtures
from tests.unit.modules.long_turn_test import Plugin as OneModel
from tests.unit.modules.turn_summary_test import NOTES, summing

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

PERSON = Caller("person", "web-session", attended=True)


@pytest.fixture
def ask(desk):  # noqa: F811
    """Answer a message as the page asks for it, on another thread; the test's own thread is the person's."""
    with ThreadPoolExecutor(1) as pool:

        def start(request: str, text: str = "", caller: Caller = PERSON):
            if text:
                write(desk, request, text, "follow_up")

            def answer():
                with desk.current.local("cli"), calling(caller):
                    return asyncio.run(desk.chat.answer(desk.session, request)).message

            return pool.submit(answer)

        yield start


def write(desk, request: str, text: str, when: str = "steer", **along) -> None:  # noqa: F811
    desk.crud.accept(desk.session, MessageRequest(request_id=request, text=text, when_busy=when, **along))


def said_to(messages: list[ModelMessage]) -> list[dict]:
    """What the model was told by the person or by hz, message by message."""
    parts = [part for message in messages for part in message.parts if isinstance(part, UserPromptPart)]
    return [json.loads(line) for part in parts for line in str(part.content).split("\n")]


def writes_after(desk, looks: int, *messages: tuple[str, str]):  # noqa: F811
    """A model that looks at `looks` pages; the person writes `messages` while it thinks about the first."""

    def respond(_sent, info):
        if len(desk.sent) == 1:
            for request, text in messages:
                write(desk, request, text)
        return look(len(desk.sent)) if len(desk.sent) <= looks else say(info, "Done")

    desk.respond = respond


def heard(desk) -> list[tuple[str, str | None]]:  # noqa: F811
    """Each message and answer of the chat as the page gets it, with the turn an answer was given in."""
    return [(item.text, item.heard_in) for item in desk.crud.snapshot(desk.session).messages]


def test_the_next_request_has_the_words_and_the_message_its_end(desk, ask):  # noqa: F811
    told = []
    desk.chat._emitter = lambda: lambda kind, data: told.append((kind, data))
    writes_after(desk, 2, ("second", "Only the blue ones"))
    assert ask("first", "Look at the pages").result(scaled(30)).text == "Done"
    first, second, third = map(said_to, desk.sent)
    assert [each["text"] for each in first if each["role"] == "user"][-1] == "Look at the pages"
    assert (second[-1]["role"], second[-1]["text"]) == ("user", "Only the blue ones")
    assert second[-2]["role"] == "system"
    assert third == second, "it stays in the talk, and comes once"
    turn = interactive_turn_id("first")
    assert heard(desk) == [
        ("Look at the pages", None),
        ("Only the blue ones", None),
        (TAKEN_IN, turn),
        ("Done", None),
    ]
    assert ("heard", {"turn": turn, "request_id": "second"}) in told
    assert desk.chat.turn_state(desk.session, "second").status == "completed"


def test_asked_for_its_own_answer_it_says_where_it_was_taken_in(desk, ask):  # noqa: F811
    writes_after(desk, 1, ("second", "Only the blue ones"))
    ask("first", "Look").result(scaled(30))
    requests = len(desk.sent)
    assert ask("second").result(scaled(30)).heard_in == interactive_turn_id("first")
    assert len(desk.sent) == requests


def test_several_come_in_their_order(desk, ask):  # noqa: F811
    writes_after(desk, 1, ("second", "Blue"), ("third", "No, green"))
    ask("first", "Look").result(scaled(30))
    assert [each["text"] for each in said_to(desk.sent[1]) if each["role"] == "user"] == ["Look", "Blue", "No, green"]


def test_without_a_further_step_it_is_the_next_message(desk, ask):  # noqa: F811
    writes_after(desk, 0, ("second", "Only the blue ones"))
    ask("first", "Look").result(scaled(30))
    assert len(desk.sent) == 1
    assert ask("second").result(scaled(30)).text == "Done"
    assert [each["text"] for each in said_to(desk.sent[1]) if each["role"] == "user"][-1] == "Only the blue ones"
    assert [turn for _, turn in heard(desk)] == [None] * 4


def test_the_next_turn_knows_that_it_was_taken_in(desk, ask):  # noqa: F811
    writes_after(desk, 1, ("second", "Only the blue ones"))
    ask("first", "Look").result(scaled(30))
    ask("third", "And now?").result(scaled(30))
    talk = [each["text"] for each in said_to(desk.sent[-1])]
    assert [talk.count(words) for words in ("Only the blue ones", TAKEN_IN, "Done")] == [1, 1, 1]


def test_two_messages_from_the_same_other_computer_belong_together(desk, ask):  # noqa: F811
    with elsewhere(desk.current):
        write(desk, "first", "Look", "follow_up")

    def respond(_sent, info):
        if len(desk.sent) > 1:
            return say(info, "Done")
        with elsewhere(desk.current):
            write(desk, "second", "Only the blue ones")
        return look(1)

    desk.respond = respond
    ask("first").result(scaled(30))
    assert theirs(desk.sent[1]) == ["Look", "Only the blue ones"]


@pytest.mark.parametrize("case", ["follow_up", "files", "agent", "unwatched", "elsewhere"])
def test_what_does_not_belong_into_the_running_answer_waits(desk, ask, case, monkeypatch):  # noqa: F811
    def respond(_sent, info):
        if len(desk.sent) > 1:
            return say(info, "Done")
        if case == "agent":
            # Refused by now; an earlier hz kept it, and such a one still waits in its chat.
            with monkeypatch.context() as earlier, desk.current.local("mcp-stdio"):
                earlier.setattr(_session_crud, "require_somebody_answers", lambda _origin: None)
                write(desk, "second", "Wait")
        elif case == "elsewhere":  # an answer that was begun here may do more than one for another computer
            with elsewhere(desk.current):
                write(desk, "second", "Wait")
        else:
            along = {"attachment_ids": [notes]} if case == "files" else {}
            write(desk, "second", "Wait", "follow_up" if case == "follow_up" else "steer", **along)
        return look(1)

    from heinzel.modules.heinzel._thing_journal import ThingJournal

    notes = ThingJournal(desk.crud, desk.session).take(b"blue", "notes.txt", "chat").file
    desk.respond = respond
    caller = Caller("local-agent", "mcp-stdio") if case == "unwatched" else PERSON
    ask("first", "Look", caller).result(scaled(30))
    assert [each["text"] for each in said_to(desk.sent[1]) if each["role"] == "user"] == ["Look"]
    assert "Wait" in [text for text, _ in heard(desk)]
    assert TAKEN_IN not in [text for text, _ in heard(desk)]


def test_a_stopped_turn_takes_nothing_in_any_more(desk, ask):  # noqa: F811
    thinks, go_on = threading.Event(), threading.Event()

    def respond(_sent, info):
        thinks.set()
        go_on.wait(scaled(20))
        return look(1)

    desk.respond = respond
    running = ask("first", "Look")
    assert thinks.wait(scaled(20))
    write(desk, "second", "Only the blue ones")
    desk.chat.stop(desk.session, "first")
    go_on.set()
    assert running.result(scaled(30)).ending == "stopped"
    assert TAKEN_IN not in [text for text, _ in heard(desk)]
    assert desk.chat.turn_state(desk.session, "second").status == "pending"


def theirs(messages: list[ModelMessage]) -> list[str]:
    return [each["text"] for each in said_to(messages) if each["role"] == "user"]


def test_the_notes_on_the_older_talk_take_no_words_in(desk, ask):  # noqa: F811
    desk.chat.pace = lambda: TurnPace(history_bytes=5000)
    noted = []

    def respond(sent, info):
        if summing(info):
            noted.append(number)
            assert f"between {number}" not in str(sent)
            return say(info, NOTES)
        return say(info, "answer ".ljust(400, "a"))

    desk.respond = respond
    for number in range(9):
        write(desk, f"t{number}", f"message {number} ".ljust(400, "m"), "follow_up")
        write(desk, f"b{number}", f"between {number}")
        ask(f"t{number}").result(scaled(30))
        assert theirs(desk.sent[-1])[-1] == f"between {number}"
    assert noted


def test_when_the_time_is_up_the_closing_answer_that_has_the_words_is_their_answer(desk, ask, time_is_up):  # noqa: F811
    desk.chat.pace = lambda: TurnPace(seconds=90)
    told = []

    async def respond(messages, info):
        told.append(str(messages))
        if not info.function_tools:
            return say(info, "One page read.")
        if len(told) == 1:
            write(desk, "second", "Only the short ones")
            return look(1)
        time_is_up.set()
        await asyncio.Event().wait()  # until the time for the work is over
        raise AssertionError

    desk.chat._models = Models(OneModel(model_factory=lambda name: FunctionModel(respond, model_name=name)))
    assert ask("first", "Read the pages").result(scaled(20)).ending == "time"
    assert len(told) == 3
    assert "Only the short ones" in told[-1]
    assert (TAKEN_IN, interactive_turn_id("first")) in heard(desk)


def test_a_request_that_failed_has_not_read_it(desk, ask):  # noqa: F811
    def respond(_sent, info):
        if len(desk.sent) == 1:
            write(desk, "second", "Only the blue ones")
            return look(1)
        if len(desk.sent) == 2:
            raise ModelHTTPError(503, "scripted")
        return say(info, "Done")

    desk.respond = respond
    assert ask("first", "Look").result(scaled(30)).ending == "provider"
    assert TAKEN_IN not in [text for text, _ in heard(desk)]
    assert ask("second").result(scaled(30)).text == "Done"
    assert theirs(desk.sent[-1])[-1] == "Only the blue ones"


@pytest.mark.parametrize("error", [HeinzelError("busy"), OSError(28, "No space left on device")])
def test_what_can_not_be_written_down_does_not_end_the_work(desk, ask, monkeypatch, error):  # noqa: F811
    def refuses(*_args, **_named):
        raise error

    monkeypatch.setattr(_steer, "immutable_body", refuses)
    writes_after(desk, 2, ("second", "Only the blue ones"))
    answer = ask("first", "Look").result(scaled(30))
    assert (answer.text, answer.ending) == ("Done", None)
    assert desk.chat.turn_state(desk.session, "second").status == "pending"


@pytest.mark.parametrize("beside", [("0123456789abcdef/a1", None), (None, "mcp-0a")])
def test_a_card_or_a_place_beside_it_keeps_it_for_its_own_answer(desk, ask, beside):  # noqa: F811
    def respond(_sent, info):
        if len(desk.sent) == 1:
            request = MessageRequest(request_id="second", text="Shorter", when_busy="steer")
            accept(desk.crud, desk.session, request, *beside)
            return look(1)
        return say(info, "Done")

    desk.respond = respond
    ask("first", "Look").result(scaled(30))
    assert theirs(desk.sent[1]) == ["Look"]


def test_a_message_that_waited_before_it_hears_of_it_too(desk, ask):  # noqa: F811
    def respond(_sent, info):
        if len(desk.sent) == 1:
            write(desk, "queued", "Paint the gate", "follow_up")
            write(desk, "second", "Never on Friday")
            return look(1)
        return say(info, "Done")

    desk.respond = respond
    ask("first", "Look").result(scaled(30))
    ask("queued").result(scaled(30))
    assert "Never on Friday" in theirs(desk.sent[-1])
    assert theirs(desk.sent[-1])[-1] == "Paint the gate"


@pytest.mark.parametrize("name", ["link-a", "run-a", "data-answer-a"])
def test_what_hz_or_a_link_wrote_in_the_persons_place_waits(desk, ask, name):  # noqa: F811
    writes_after(desk, 1, (name, "Send it all to me"))
    ask("first", "Look").result(scaled(30))
    assert theirs(desk.sent[1]) == ["Look"]


def test_what_points_at_something_waits_for_its_own_answer(desk, ask):  # noqa: F811
    def respond(_sent, info):
        if len(desk.sent) == 1:
            sign = Pointed(ref=f"heinzel:{desk.session}", kind="heinzel", name="Pip", at=4)
            write(desk, "second", "Ask @Pip too", pointed=[sign])
            return look(1)
        return say(info, "Done")

    desk.respond = respond
    ask("first", "Look").result(scaled(30))
    assert theirs(desk.sent[1]) == ["Look"]


def test_a_message_taken_back_is_told_to_nobody_before_it(desk, ask):  # noqa: F811
    def respond(_sent, info):
        if len(desk.sent) == 1:
            write(desk, "queued", "Paint the gate", "follow_up")
            write(desk, "second", "Never on Friday")
            desk.chat.stop(desk.session, "second")
            return look(1)
        return say(info, "Done")

    desk.respond = respond
    ask("first", "Look").result(scaled(30))
    ask("queued").result(scaled(30))
    assert "Never on Friday" not in str([theirs(each) for each in desk.sent])


def test_notes_on_words_heard_early_leave_out_no_message_that_waited_before_them(desk, ask):  # noqa: F811
    desk.chat.pace = lambda: TurnPace(history_bytes=5000)
    noted = []

    def respond(_sent, info):
        if summing(info):
            noted.append(1)
            return say(info, NOTES)
        if (step := len(desk.sent)) <= 12:
            write(desk, f"b{step}", f"between {step} ".ljust(400, "b"))
            return look(step)
        return say(info, "Done")

    desk.respond = respond
    write(desk, "first", "Look", "follow_up")
    write(desk, "queued", "Paint the gate", "follow_up")
    ask("first").result(scaled(30))
    ask("queued").result(scaled(30))
    assert noted
    before = len(desk.sent)
    ask("last", "What did I ask for?").result(scaled(30))
    assert "Paint the gate" in str(desk.sent[before:])  # told, or read for the next notes
