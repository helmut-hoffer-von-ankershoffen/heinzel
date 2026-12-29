"""An answer of a turn nobody watches, longer than its history: what may repeat the person's data is untold (ADR 0193).

It has no Always here, so it can't read; the turns are paced like a person's own, as in the connected chat.
"""

import pytest

from heinzel.modules.heinzel._data_journal import ANSWERED, note_read, turns_that_read
from heinzel.modules.heinzel._runs_on import BEGINS
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_history import SUMMARY, newest_that_fit
from tests.unit.modules.long_turn_test import desk, size  # noqa: F401 - fixtures
from tests.unit.modules.turn_summary_test import NOTES, ROOM, talk  # noqa: F401 - a fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def summaries(talk) -> list[str]:  # noqa: F811
    return [event.turn for event in talk.events(SUMMARY)]


def reads(talk, number: int) -> str:  # noqa: F811
    turn = interactive_turn_id(f"turn-{number}")
    note_read(talk.crud.repository, talk.session, turn, "documents")
    return turn


def test_no_summary_is_told_or_made_that_may_repeat_what_was_read(talk):  # noqa: F811
    for number in range(6):
        talk.turn(number)
    assert talk.told()[0]["text"] == NOTES
    made = summaries(talk)
    turn = reads(talk, 5)
    for number in range(6, 10):
        talk.turn(number)
        told = talk.told()
        assert told[0] == {"role": "system", "text": "Some earlier conversation is omitted from this turn."}
        left_out = [at for at, entry in enumerate(told) if "Your answer here is left out" in entry["text"]]
        assert left_out or number > 6
        for at in left_out:  # the person's words stay where they stood
            words, _look, itself, language = told[
                at - 4 : at
            ]  # and behind them hz's own lines: its look, its AI, the language
            assert (words["role"], itself["role"], language["role"]) == ("user", "system", "system")
            assert BEGINS in itself["text"]
            assert words["text"].startswith("message 5 ")
            assert language["text"].startswith("Write your answer in the language of this message")
    assert summaries(talk) == made
    marked = turns_that_read(talk.crud.repository.control_read(talk.session).events)
    assert marked == {turn}  # it told them nothing, so they pass nothing on


def test_the_turns_it_names_are_those_it_tells(talk):  # noqa: F811
    for number in range(3):
        talk.turn(number)
    turns = [interactive_turn_id(f"turn-{number}") for number in range(3)]
    events = talk.crud.repository.control_read(talk.session).events
    earlier = [event for event in events if event.kind in {"message.accepted", "message.replied"}]
    told = newest_that_fit(talk.crud, talk.session, events, earlier, ROOM, untold=frozenset(turns[1:2]))
    assert told.turns == {turns[0], turns[2]}
    assert [entry["role"] for entry in told.entries] == ["user", "assistant", "user", "system", "user", "assistant"]


def test_an_always_brings_the_summary_back_and_the_mark_with_it(talk):  # noqa: F811
    for number in range(6):
        talk.turn(number)
    turn = reads(talk, 0)  # long out of the history, but the summary may repeat it
    with talk.crud.repository.control_writer(talk.session) as writer:
        writer.append(ANSWERED, key="data-x", turn="t", data={"kind": "documents", "answer": "always"})
    talk.turn(6)
    assert talk.told()[0]["text"] == NOTES
    marked = turns_that_read(talk.crud.repository.control_read(talk.session).events)
    assert marked == {turn, interactive_turn_id("turn-6")}
