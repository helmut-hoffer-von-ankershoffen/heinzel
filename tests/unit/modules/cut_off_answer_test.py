"""hz ends in the middle of an answer: the next message of the person is answered all the same (ADR 0157)."""

import asyncio
import json
from datetime import timedelta

import pytest
from pydantic_ai.messages import ModelMessage, UserPromptPart

from heinzel import HeinzelError
from heinzel.modules.heinzel import _behind_a_run
from heinzel.modules.heinzel._newer_message import set_aside
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from tests.unit.modules.long_turn_test import Desk, desk, say, size  # noqa: F401 - the fixtures of one Heinzel

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.fixture
def cut_off(desk: Desk) -> Desk:  # noqa: F811 - the fixture above
    """hz was ended after the answer to "Send the invoice" had asked for a mail to go out."""
    desk.respond = lambda _messages, info: say(info, "Here it is.")
    accept(desk, "invoice", "Send the invoice")
    turn = interactive_turn_id("invoice")
    with desk.crud.repository.control_writer(desk.session) as writer:
        writer.append("interactive.started", key=turn, turn=turn, data={"message_id": "invoice"})
        writer.append("interactive.tool", key=f"{turn}-1", turn=turn, data={"tool": "mail:send", "status": "requested"})
    return desk


def accept(desk: Desk, request: str, text: str) -> None:  # noqa: F811 - the person's Heinzel, not the fixture
    desk.crud.accept(desk.session, MessageRequest(request_id=request, text=text))


def conversation(messages: list[ModelMessage]) -> list[dict[str, str]]:
    """What the AI was told: the conversation so far and the message it answers."""
    said = next(part.content for part in messages[0].parts if isinstance(part, UserPromptPart))
    return [json.loads(line) for line in str(said).split("\n")]


def test_the_next_message_is_answered_and_the_cut_off_one_counts_as_left(cut_off):
    assert cut_off.chat.turn_state(cut_off.session, "invoice").status == "unresolved"
    assert cut_off.ask("weather", "Will it rain?").text == "Here it is."

    assert cut_off.chat.turn_state(cut_off.session, "invoice").status == "abandoned"
    after = cut_off.crud.snapshot(cut_off.session)
    assert (after.queue_head, after.set_aside) == (None, ["invoice"])
    # The same record as "Leave it" writes, which every installed version reads, and which message went past it.
    [left] = cut_off.events("interactive.abandoned")
    assert left.data == {
        "message_id": "invoice",
        "owner": cut_off.crud.repository.principal_id,
        "origin": "cli",
        "acknowledged": True,
        "newer_message": "weather",
    }


def test_nothing_of_the_cut_off_one_is_done_again_and_the_ai_hears_that_nobody_knows(cut_off):
    cut_off.ask("weather", "Will it rain?")
    assert len(cut_off.asked) == 1, "only the new message went to the AI"
    [sent] = cut_off.sent
    _times, asked, note, *_rest, newest, _its_look, _what_it_runs_on, language = conversation(sent)
    assert (asked["role"], asked["text"]) == ("user", "Send the invoice")
    assert note["role"] == "system"
    for word in ("got no answer", "uncertain outcome", "not retried", "mail:send", "unless the person asks"):
        assert word in note["text"]
    assert (newest["role"], newest["text"]) == ("user", "Will it rain?")
    assert (language["role"], "English" in language["text"]) == ("system", True)  # hz's line beside it (ADR 0203)
    # It is not launched later either: its own request stays refused.
    with pytest.raises(HeinzelError, match="set aside"):
        asyncio.run(cut_off.chat.answer(cut_off.session, "invoice"))


def test_what_waited_behind_the_cut_off_one_does_not_hold_the_chat_up_either(cut_off, monkeypatch):
    """Messages an earlier hz had refused, because the cut-off one stood before them."""
    accept(cut_off, "second", "Are you there?")
    accept(cut_off, "third", "Hello?")
    # As if they had been sent long ago.
    monkeypatch.setattr("heinzel.modules.heinzel._newer_message.BEGINS_WITHIN", timedelta(0))
    assert cut_off.ask("weather", "Will it rain?").text == "Here it is."
    assert cut_off.crud.snapshot(cut_off.session).set_aside == ["invoice", "second", "third"]
    told = [entry["text"] for entry in conversation(cut_off.sent[0]) if entry["role"] == "system"]
    assert sum("nothing was done for it" in text for text in told) == 2


def test_an_hz_that_ends_while_it_sets_messages_aside_does_not_hold_the_chat_up_again(cut_off, monkeypatch):
    """hz ends a second time, between two of the records: the next message sets aside what is left of them."""
    accept(cut_off, "second", "Are you there?")
    monkeypatch.setattr("heinzel.modules.heinzel._newer_message.BEGINS_WITHIN", timedelta(0))

    class Ended(BaseException):
        """The process is gone: nothing after this line runs."""

    def ends_after_one(*args, **kwargs):
        if cut_off.events("interactive.abandoned"):
            raise Ended
        set_aside(*args, **kwargs)

    with monkeypatch.context() as ending:
        ending.setattr("heinzel.modules.heinzel._newer_message.set_aside", ends_after_one)
        with pytest.raises(Ended):
            cut_off.ask("weather", "Will it rain?")
    assert len(cut_off.events("interactive.abandoned")) == 1, "hz ended between the two"
    assert cut_off.asked == []

    assert cut_off.ask("again", "Will it rain?").text == "Here it is."
    assert cut_off.crud.snapshot(cut_off.session).set_aside == ["invoice", "second", "weather"]
    assert len(cut_off.asked) == 1, "only the newest message went to the AI"


def test_a_message_whose_answer_may_begin_any_moment_is_not_passed(cut_off):
    """The newest one is not answered now, and so it decides nothing about the cut-off one either."""
    accept(cut_off, "second", "Are you there?")
    with pytest.raises(HeinzelError, match="must be inspected first"):
        cut_off.ask("weather", "Will it rain?")
    assert cut_off.events("interactive.abandoned") == []
    assert asyncio.run(cut_off.chat.answer(cut_off.session, "second")).message.text == "Here it is."
    assert cut_off.crud.snapshot(cut_off.session).set_aside == ["invoice"]


def test_an_answer_that_still_runs_is_never_passed(cut_off, monkeypatch):
    """The message waits for its end, here only for a moment, and then says so."""
    monkeypatch.setattr(_behind_a_run, "AT_MOST", 0.2)
    monkeypatch.setattr(_behind_a_run, "LETS_GO", 0.2)
    with (
        cut_off.crud.repository.main_writer(cut_off.session),
        pytest.raises(HeinzelError),
    ):
        cut_off.ask("weather", "Will it rain?")
    assert cut_off.events("interactive.abandoned") == []
    assert cut_off.chat.turn_state(cut_off.session, "invoice").status == "unresolved"


def test_only_the_persons_own_message_goes_past(cut_off):
    """A check-in or another turn that nobody asked for just now decides nothing for the person."""
    accept(cut_off, "check-in", "Anything new?")
    with pytest.raises(HeinzelError, match="must be inspected first"):
        asyncio.run(
            cut_off.chat.dispatch(
                cut_off.session, "check-in", lambda: None, 5, 30.0, user_proposals=False, reads_data=True
            )
        )
    assert cut_off.events("interactive.abandoned") == []


def test_a_message_that_was_never_begun_still_waits_for_the_person_when_nothing_was_cut_off(
    desk,  # noqa: F811
    monkeypatch,
):
    monkeypatch.setattr(_behind_a_run, "ASKS_WITHIN", timedelta(0))
    desk.respond = lambda _messages, info: say(info, "Here it is.")
    accept(desk, "first", "Good morning")
    with pytest.raises(HeinzelError, match="An earlier message has no answer yet"):
        desk.ask("weather", "Will it rain?")
    assert desk.events("interactive.abandoned") == []
