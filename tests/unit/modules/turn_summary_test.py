"""What no longer fits into a turn is summed up once and kept; the saved conversation is never touched (ADR 0122)."""

import asyncio
import json
import re
import threading
from types import SimpleNamespace

import pytest
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import UserPromptPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import RequestUsage

from heinzel.modules.heinzel import _turn_summary
from heinzel.modules.heinzel._runs_on import BEGINS
from heinzel.modules.heinzel._turn_history import SUMMARY, Older, Summary, kept_summary
from heinzel.modules.heinzel._turn_pace import TurnPace
from heinzel.modules.heinzel._turn_stop import TurnWork
from heinzel.testing._timing import scaled
from tests.unit.modules.long_turn_test import FakeClaude, desk, finish, look, say, size  # noqa: F401 - fixtures
from tests.unit.modules.turn_stop_test import run  # noqa: F401 - a fixture
from tests.unit.modules.user_chat_plugin_test import Models, Plugin

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ROOM = 6100
"""For about four messages and answers, each with the lines about its language and its AI, once how it looks."""
NOTES = "Mira wants the gate green. Emil paints it on Friday."


def summing(info) -> bool:
    """Whether this request asks for the notes, not for an answer to the person."""
    return "You keep the notes" in (info.instructions or "")


def read(messages) -> dict | list:
    """The JSON the model was given; of a conversation what stands behind hz's word about its times."""
    given = next(str(p.content) for m in messages for p in m.parts if isinstance(p, UserPromptPart)).split("\n")
    return json.loads(given[0]) if len(given) == 1 else [json.loads(line) for line in given[1:]]


@pytest.fixture
def talk(desk):  # noqa: F811
    """A conversation in which every message and every answer has 400 characters, and room for about four of each."""
    desk.chat.pace = lambda: TurnPace(history_bytes=ROOM)
    desk.summaries = []

    def respond(messages, info):
        if summing(info):
            desk.summaries.append(read(messages))
            return say(info, NOTES)
        return say(info, f"answer {len(desk.asked)} ".ljust(400, "a"))

    desk.respond = respond
    desk.turn = lambda number: desk.ask(f"turn-{number}", f"message {number} ".ljust(400, "m"))
    desk.told = lambda: read(desk.sent[-1])
    return desk


def test_a_summary_is_written_once_and_kept_until_much_has_been_added(talk):
    due = []
    for number in range(9):
        before = len(talk.summaries)
        assert talk.turn(number).ending is None
        due.extend([number] if len(talk.summaries) > before else [])
        told = talk.told()
        at = max(at for at, entry in enumerate(told) if entry["role"] == "user")
        older, new, itself, its_language = told[:at], told[at], told[-2], told[-1]
        assert new["text"].startswith(f"message {number} ")
        assert BEGINS in itself["text"]
        assert "language" in its_language["text"]
        assert len(json.dumps(older)) <= ROOM
    assert due == [5, 8]
    assert len(talk.asked) == 9 + len(due)
    notes, *newest = [entry for entry in talk.told() if entry["role"] != "system"]  # hz says the time there
    assert notes["role"] == "summary_of_older_messages"  # data in the conversation, not a word of hz
    assert notes["text"] == NOTES
    assert [entry["text"].split()[:2] for entry in newest if entry["role"] == "user"][-1] == ["message", "8"]
    # Nothing falls between the notes and the messages that go word for word.
    assert notes["messages"] + len(newest) - 1 == 2 * 8


def test_the_model_takes_the_turn_itself_after_its_summary(talk, monkeypatch):
    reopened = []
    monkeypatch.setattr(_turn_summary, "reopen", reopened.append)  # Claude Code refuses it after a request cut short
    for number in range(6):
        talk.turn(number)
    assert len(reopened) == len(talk.summaries) == 1


def test_the_next_summary_reads_the_last_one_and_only_what_came_after_it(talk):
    for number in range(12):
        talk.turn(number)
    first, second, *_ = talk.summaries
    assert "summary_so_far" not in first
    assert second["summary_so_far"] == NOTES
    covered = [entry["text"] for notes in (first, second) for entry in notes["messages"]]
    assert len(covered) == len(set(covered))
    assert [text.split()[1] for text in covered if text.startswith("message")] == [
        str(number) for number in range(len(covered) // 2)
    ]


def test_the_saved_conversation_stays_whole(talk):
    for number in range(8):
        talk.turn(number)
    assert talk.summaries
    kept = talk.crud.snapshot(talk.session).messages
    assert [message.text.split()[:2] for message in kept if message.role == "user"] == [
        ["message", str(number)] for number in range(8)
    ]
    assert not any(NOTES in message.text for message in kept)


def test_a_failed_summary_leaves_the_newest_part_alone_and_is_not_asked_for_every_time(talk, monkeypatch):
    monkeypatch.setattr(_turn_summary, "AGAIN_AFTER", 2)
    answer = talk.respond
    tried = []

    def respond(messages, info):
        if summing(info):
            tried.append(len(talk.asked))
            raise ModelHTTPError(503, "scripted")
        return answer(messages, info)

    talk.respond = respond
    for number in range(6):
        assert talk.turn(number).status == "completed"
    told = talk.told()
    assert told[0] == {"role": "system", "text": "Some earlier conversation is omitted from this turn."}
    newest = [entry for entry in told if entry["role"] == "user"][-1]  # behind it stand how it looks and its language
    assert newest["text"].startswith("message 5")
    assert len(tried) == 1
    for number in range(6, 8):
        talk.turn(number)
    assert len(tried) == 2
    talk.respond = answer
    for number in range(8, 10):
        talk.turn(number)
    assert talk.told()[0]["text"] == NOTES  # it comes back by itself


def test_a_stop_ends_the_summary_too_and_does_not_count_as_a_failure(talk, run):  # noqa: F811
    for number in range(5):
        talk.turn(number)
    assert not talk.summaries  # it still fits
    models, asked = talk.chat._models, threading.Event()

    async def hangs(_messages, info):
        assert summing(info)
        asked.set()
        await asyncio.Event().wait()

    talk.chat._models = Models(Plugin(model_factory=lambda name: FunctionModel(hangs, model_name=name)))
    reply = run("now", "m" * 1500)
    if not asked.wait(scaled(5)):
        pytest.fail(f"no summary was asked for: {reply.result(scaled(1))}")
    talk.chat.stop(talk.session, "now")
    message = reply.result(scaled(5))
    assert (message.ending, message.steps) == ("stopped", 0)
    assert talk.events(SUMMARY) == []
    talk.chat._models = models
    assert talk.turn(6).status == "completed"
    assert len(talk.summaries) == 1


def test_the_summary_is_told_as_a_step_but_never_shown_as_an_answer(talk):
    heard = []
    talk.chat._emitter = lambda: lambda kind, data: heard.append((kind, dict(data)))
    for number in range(6):
        talk.turn(number)
    assert talk.summaries
    steps = [data["title"] for kind, data in heard if kind == "step"]
    assert steps[:2] == ["Sum up the older conversation", ""]
    assert not any(NOTES in str(data) for _kind, data in heard)


def test_a_summary_that_is_gone_is_written_anew(talk, monkeypatch):
    for number in range(6):
        talk.turn(number)
    read_body = talk.crud.read_body

    def gone(session, event):
        if event.kind == SUMMARY:
            raise FileNotFoundError
        return read_body(session, event)

    monkeypatch.setattr(type(talk.crud), "read_body", lambda _self, session, event: gone(session, event))
    assert kept_summary(talk.crud, talk.session, talk.crud.repository.control_read(talk.session).events) is None
    before = len(talk.summaries)
    assert talk.turn(6).status == "completed"
    assert len(talk.summaries) == before + 1
    assert "summary_so_far" not in talk.summaries[-1]


def test_it_works_on_claude_code(desk, tmp_path):  # noqa: F811
    def respond(payload):
        if "You keep the notes" in payload["system"]:
            return finish(NOTES)
        return finish("answer ".ljust(400, "a"))

    claude = FakeClaude(respond)
    claude.attach(desk, tmp_path)
    desk.chat.pace = lambda: TurnPace(history_bytes=ROOM, requests=1)
    for number in range(6):
        assert desk.ask(f"turn-{number}", "message ".ljust(400, "m")).status == "completed"
    assert any("You keep the notes" in payload["system"] for payload in claude.asked)
    assert NOTES in json.dumps(claude.asked[-1]["messages"])


def test_a_provider_that_fails_right_after_a_summary_ends_with_an_answer(talk):
    for number in range(5):
        talk.turn(number)
    answer = talk.respond

    def respond(messages, info):
        if summing(info):
            return answer(messages, info)
        raise ModelHTTPError(503, "scripted")

    talk.respond = respond
    reply = talk.turn(5)
    assert len(talk.summaries) == 1
    assert (reply.status, reply.ending, reply.steps) == ("failed", "provider", 0)
    assert "The provider is busy or rate-limited (503)" in reply.text
    talk.respond = answer
    assert talk.turn(6).status == "completed"
    assert len(talk.summaries) == 1  # it was kept


def test_a_summary_takes_its_tokens_off_the_turns_cap(talk):
    answer = talk.respond

    def respond(messages, info):
        response = answer(messages, info)
        if summing(info):
            response.usage = RequestUsage(input_tokens=600_000)
        elif talk.summaries:
            response = look(len(talk.asked))
            response.usage = RequestUsage(input_tokens=250_000)
        return response

    talk.respond = respond
    for number in range(5):
        talk.turn(number)
    reply = talk.turn(5)
    assert len(talk.summaries) == 1
    assert reply.ending == "tokens"
    assert reply.steps == 1  # the second request reached the million: 600,000 and twice 250,000


def test_a_summary_takes_its_time_off_the_work(talk, monkeypatch):
    for number in range(5):
        talk.turn(number)
    given = []
    finish = TurnWork.finish

    async def spy(self, task, seconds, *waits):
        given.append(seconds)
        await finish(self, task, seconds, *waits)

    monkeypatch.setattr(TurnWork, "finish", spy)
    clock = iter([100.0, 145.0])  # the summary takes 45 seconds
    monkeypatch.setattr(_turn_summary, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    talk.turn(5)
    assert len(talk.summaries) == 1
    assert given == [600 - 60 - 45]


RUSSIAN = "Мира ждёт ответа от Эмиля до пятницы, план ещё не готов. "


def test_a_summary_in_another_script_is_asked_for_as_long_as_it_can_be_kept(talk):
    asked = []

    def respond(messages, info):
        if summing(info):
            [most] = re.findall(r"most (\d+) characters", info.instructions)
            asked.append((int(most), info.instructions))
            return say(info, (RUSSIAN * 200)[: int(most)])
        return say(info, RUSSIAN * 3)

    talk.respond = respond
    for number in range(5):
        talk.ask(f"turn-{number}", f"{number}: {RUSSIAN}")
    [(most, instructions)] = asked
    assert 150 <= most <= ROOM // 4 // 5  # nearly every letter takes six bytes of the thousand
    assert "what is still open; what was promised" in instructions
    assert "in the person's own words: no cause, diagnosis or feeling they did not name" in instructions
    notes = talk.told()[0]
    assert notes["text"] == (RUSSIAN * 200)[:most].strip()  # whole, to its last word
    assert "some_messages_missing" not in notes


def test_a_summary_that_was_cut_says_so_from_then_on():
    summary = Summary.within(1000, RUSSIAN * 50, Older([], through=9, messages=4, incomplete=False))
    assert summary.text.endswith("…")
    assert summary.entry()["some_messages_missing"] is True
    whole = Summary.within(1000, RUSSIAN, Older([], through=9, messages=4, incomplete=False))
    assert whole.text == RUSSIAN
    assert "some_messages_missing" not in whole.entry()


@pytest.mark.parametrize("letter", ["a", "ü", "漢"])
def test_a_summary_never_takes_more_than_its_share(letter):
    older = Older([], through=9, messages=4, incomplete=True)
    summary = Summary.within(1000, letter * 5000, older)
    assert len(json.dumps(summary.text)) <= 1000
    assert summary.text.endswith("…")
    assert summary.entry()["some_messages_missing"] is True
