"""A message is answered however long it is, and one that an older hz refused holds up no later one."""

import asyncio
import json
from datetime import timedelta

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _behind_a_run, _session_crud
from heinzel.modules.heinzel._never_answered import ANY_LENGTH, refuse_too_long
from heinzel.modules.heinzel._session_models import MessageRequest
from tests.unit.modules.long_turn_test import desk, say, size  # noqa: F401 - fixtures

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

LONG = "".join(f"Row {number} of the list, as it is.\n" for number in range(1000))[:32_000]
"""The most a message may have."""


@pytest.fixture
def chat(desk):  # noqa: F811
    desk.respond = lambda _messages, info: say(info, "Read.")
    desk.accept = lambda request, text: desk.crud.accept(desk.session, MessageRequest(request_id=request, text=text))
    desk.answer = lambda request: asyncio.run(desk.chat.answer(desk.session, request)).message.text
    return desk


@pytest.fixture
def locked(chat, monkeypatch):
    """A chat as an older hz left it: it had accepted a long message, then two more, and answered none of them."""
    chat.ask("before", "Good morning")
    with monkeypatch.context() as older:
        older.setattr(_session_crud, "marked", dict)
        for request, text in (("list", LONG), ("why", "Why no answer?"), ("hello", "Hello?")):
            chat.accept(request, text)
    return chat


@pytest.mark.parametrize("line", ["Row {} of the list, as it is.\n", "Zeile {} der Liste, wörtlich.\n", "ж {} "])
def test_a_pasted_list_is_answered_and_the_chat_goes_on(chat, line):
    """It was accepted, then refused as too large, and every message behind it waited for it for ever."""
    text = "".join(line.format(number) for number in range(6000))[:32_000]
    assert chat.ask("list", text).text == "Read."
    assert len(str(chat.sent[-1])) > len(text)  # and the whole of it was heard
    assert chat.ask("next", "And now?").text == "Read."


def test_a_chat_that_was_locked_answers_the_next_message_by_itself(locked):
    snapshot = locked.crud.snapshot(locked.session)
    assert snapshot.queue_head is None  # nothing waits, so the app lets the person write
    assert snapshot.set_aside == ["list", "why", "hello"]  # shown as not answered, with Try again
    assert locked.ask("next", "Are you there?").text == "Read."
    assert "Good morning" in str(locked.sent[-1])
    assert locked.crud.snapshot(locked.session).queue_head is None
    assert not locked.events("interactive.abandoned")  # nobody decided anything


def test_the_next_message_waits_for_none_of_them(locked, monkeypatch):
    """No window is about to ask for what an older hz refused, however short ago an answer came."""
    monkeypatch.setattr(_behind_a_run, "ASKS_WITHIN", timedelta(hours=1))
    assert locked.ask("next", "Are you there?").text == "Read."
    assert locked.ask("after", "And now?").text == "Read."


def test_each_of_them_can_still_be_answered_when_it_is_sent_again(locked):
    assert locked.answer("list") == "Read."
    snapshot = locked.crud.snapshot(locked.session)
    assert (snapshot.queue_head.id, snapshot.set_aside) == ("why", [])  # as hz does with any that waits its turn
    assert [locked.answer(request) for request in ("why", "hello")] == ["Read.", "Read."]


def test_a_message_of_this_hz_that_waits_is_no_such_message(locked, monkeypatch):
    monkeypatch.setattr(_behind_a_run, "ASKS_WITHIN", timedelta(0))
    locked.accept("long", LONG)
    locked.accept("short", "And this?")
    assert locked.crud.snapshot(locked.session).queue_head.id == "long"
    with pytest.raises(HeinzelError, match="An earlier message has no answer yet"):
        locked.answer("short")
    assert [locked.answer(request) for request in ("long", "short")] == ["Read.", "Read."]
    accepted = [event for event in locked.events("message.accepted") if ANY_LENGTH in event.data]
    assert [event.data["message_id"] for event in accepted] == ["before", "long", "short"]


def test_a_short_message_of_an_older_hz_still_waits_for_its_answer(chat, monkeypatch):
    with monkeypatch.context() as older:
        older.setattr(_session_crud, "marked", dict)
        chat.accept("one", "One")
    assert chat.crud.snapshot(chat.session).queue_head.id == "one"
    assert chat.answer("one") == "Read."


@pytest.mark.parametrize("letter", ["a", "ж"])
def test_a_turn_that_is_not_a_persons_own_keeps_its_bound(letter):
    room = 24_000 - len(json.dumps({"role": "user", "text": ""}))
    text = letter * (room // len(json.dumps(letter)[1:-1]))
    refuse_too_long({"role": "user", "text": text})
    with pytest.raises(HeinzelError, match="too large"):
        refuse_too_long({"role": "user", "text": text + letter})
