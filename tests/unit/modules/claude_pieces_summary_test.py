"""What hz asks Claude Code in private is not read along: only the answers of a turn are.

In a long conversation a turn first asks the AI to sum up what no longer fits (`_turn_summary`), on the same model that
then answers the person.
"""

import asyncio
import json
import threading

import pytest

from heinzel.modules.heinzel import _claude_pieces
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._turn_pace import TurnPace
from heinzel.modules.system.runner._process import Outcome
from heinzel.testing._timing import scaled
from tests._fake_claude import request_of
from tests.unit.modules.claude_pieces_test import HELP, written
from tests.unit.modules.long_turn_test import FakeClaude, desk, finish, size  # noqa: F401 - fixtures

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ROOM = 4800
NOTES = "Mira wants the gate green. Emil paints it on Friday."


class StreamingClaude(FakeClaude):
    """The Claude Code of the other tests, which also prints its events when it is asked to."""

    hang_on_notes = False
    on_notes = None

    def __call__(self, command, **options):
        if command[1:] == ["--help"]:
            return Outcome(0, HELP, "")
        on_line = options.get("on_line")
        payload = request_of(command, options["input"]) if options.get("input") else {}
        if self.hang_on_notes and "You keep the notes" in payload.get("system", ""):
            wire = {"kind": "tool", "name": "final_result", "arguments": {"report": "Done", "summary": NOTES}}
            for line in written(wire)[:-2] if on_line else ():
                on_line(line)
            self.asked.append(payload)
            self.on_notes.set()
            options["cancel"].wait(scaled(5))
            return Outcome(None, "", "")
        answer = super().__call__(command, **options)
        if on_line is None:
            return answer
        wire = json.loads(answer.stdout)["structured_output"]
        lines = [*written(wire), answer.stdout + "\n"]
        for line in lines:
            on_line(line)
        return Outcome(0, "".join(lines), "")


@pytest.fixture
def claude(desk, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(_claude_pieces, "_known", {})

    def respond(payload):
        return finish(NOTES if "You keep the notes" in payload["system"] else "answer ".ljust(400, "a"))

    made = StreamingClaude(respond)
    made.attach(desk, tmp_path)
    desk.chat.pace = lambda: TurnPace(history_bytes=ROOM)
    return made


def ask(desk, number, heard):  # noqa: F811
    """One message of a person who watches, as the web head sends it."""
    request = f"turn-{number}"
    desk.crud.accept(desk.session, MessageRequest(request_id=request, text=f"message {number} ".ljust(400, "m")))
    desk.chat._emitter = lambda: lambda kind, data: heard.append((kind, dict(data)))
    pace = desk.chat.pace()
    return asyncio.run(
        desk.chat.dispatch(
            desk.session,
            request,
            lambda: desk.chat._owner(desk.session, request),
            pace.requests,
            pace.seconds,
            user_proposals=True,
            attended=True,
            pace=pace,
            reads_data=True,
        )
    ).message


def shown(heard):
    """Everything that ever stood on the screen as the answer."""
    screen, stood = "", []
    for kind, data in heard:
        if kind == "text":
            screen = str(data["text"]) if data.get("replace") else screen + str(data["text"])
            stood.append(screen)
    return stood


def test_the_private_notes_of_a_long_conversation_are_never_shown_as_an_answer(desk, claude):  # noqa: F811
    heard = []
    for number in range(6):
        ask(desk, number, heard)
    assert any("You keep the notes" in payload["system"] for payload in claude.asked), "no summary was asked for"
    assert not [text for text in shown(heard) if text and NOTES.startswith(text)]
    assert any(text.startswith("answer ") for text in shown(heard))  # the answers are


def test_notes_cut_off_by_a_stop_never_become_the_reply(desk, claude):  # noqa: F811
    for number in range(4):  # what each of them takes fits; the fifth no longer finds room for all
        ask(desk, number, [])
    assert not any("You keep the notes" in payload["system"] for payload in claude.asked)
    claude.hang_on_notes, claude.on_notes = True, threading.Event()

    def stop():
        assert claude.on_notes.wait(scaled(10))
        with desk.current.local("cli"):
            desk.chat.stop(desk.session, "turn-4")

    presses = threading.Thread(target=stop)
    presses.start()
    reply = ask(desk, 4, [])
    presses.join()
    assert reply.ending == "stopped"
    assert not NOTES.startswith(reply.text[:20]), f"the reply kept in the conversation: {reply.text!r}"
