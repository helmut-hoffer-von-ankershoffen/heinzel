"""How a Heinzel's turns went by model, version and effort, and what its person showed of each."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._direct_tools import what_it_did
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_tracked import TurnRan, turns_of
from heinzel.modules.heinzel._turn_words import plain
from heinzel.modules.heinzel._turns_compared import NAME, TurnsTool, compare, compared
from heinzel.modules.heinzel._turns_operations import _render
from tests.unit.modules.heinzel_change_test import helga  # noqa: F401
from tests.unit.modules.heinzel_runs_on_test import mac, talk  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

BEGAN = datetime(2026, 12, 1, tzinfo=UTC)


def ran(number: int, **other) -> TurnRan:
    said = {
        "turn": f"turn-{number}",
        "kind": "chat",
        "began": BEGAN + timedelta(hours=number),
        "seconds": float(number),
        "asked_model": "sonnet",
        "model": "claude-sonnet-5-6",
        "effort": "high",
        "input_tokens": 100,
        "cached_tokens": 900,
        "output_tokens": 50,
        "ended": "done",
    }
    return TurnRan(**(said | other))


# Counted ------------------------------------------------------------------------------------------------------------


def test_turns_alike_are_counted_together_and_the_others_apart():
    turns = [ran(number) for number in range(1, 11)]
    turns += [ran(11, effort="low"), ran(12, model="claude-sonnet-5-7"), ran(13, kind="job", job="brief")]
    found = compared(turns, BEGAN, {"brief": "Morning brief"})
    assert found.turns == 13
    assert [(each.kind, each.version, each.effort, each.turns, each.enough) for each in found.groups] == [
        ("chat", "claude-sonnet-5-6", "high", 10, True),
        ("chat", "claude-sonnet-5-6", "low", 1, False),
        ("chat", "claude-sonnet-5-7", "high", 1, False),
        ("job", "claude-sonnet-5-6", "high", 1, False),
    ]
    first = found.groups[0]
    assert (first.model, first.seconds.middle, first.seconds.slow, first.seconds.turns) == ("Sonnet 5.6", 5.5, 9.0, 10)
    assert (first.input_tokens.middle, first.cached_tokens.middle) == (1000, 900)
    assert found.groups[3].job == "Morning brief"


def test_it_says_how_few_turns_there_are_and_that_jobs_differ():
    few = compared([ran(1), ran(2, effort="low")], BEGAN)
    assert any("fewer than 10 turns" in note and "better or worse" in note for note in few.notes)
    assert any(note.startswith("Jobs and questions differ") for note in few.notes)
    many = compared([ran(number) for number in range(1, 11)], BEGAN)
    assert not any("fewer than" in note for note in many.notes)
    assert compared([], BEGAN).notes == ["No turn is recorded for that."]


def test_what_an_old_turn_did_not_record_is_said_so_and_moves_no_number():
    old = TurnRan(turn="old", kind="chat", began=BEGAN, ended=None)
    alone = compared([old], BEGAN)
    [group] = alone.groups
    assert (group.model, group.version, group.effort, group.seconds) == ("not recorded", None, None, None)
    assert group.ended == {"not recorded": 1}
    assert any("Don't guess" in note for note in alone.notes)
    mixed = compared([ran(1), ran(2), ran(3, seconds=None)], BEGAN).groups[0]
    assert (mixed.turns, mixed.seconds.turns, mixed.seconds.middle) == (3, 2, 1.5)


def test_how_they_ended_and_what_failed_is_counted():
    turns = [ran(1, ended="stopped"), ran(2, calls=4, calls_failed=1), ran(3, model="claude-opus-5-6")]
    first, other = compared(turns, BEGAN).groups
    assert (first.ended, first.calls, first.calls_failed) == ({"stopped": 1, "done": 1}, 4, 1)
    assert (other.version, other.other_answered) == ("claude-opus-5-6", 1)


# The signs of the person ---------------------------------------------------------------------------------------------


def test_the_same_question_right_after_the_answer_is_a_sign_and_another_one_is_none(talk):  # noqa: F811
    talk.ask("What is a heron?")
    talk.ask("what is  a heron?")
    talk.ask("And a crane?")
    assert [each.asked_again for each in talk.turns()] == [True, False, False]


def test_a_question_written_anew_is_a_sign_until_that_is_taken_back(talk):  # noqa: F811
    """The record of going back in a talk, as the version of hz writes it that has it."""
    talk.ask("What is a heron?")
    [asked] = [event for event in talk.events if event.kind == "message.accepted"]
    with talk.crud.repository.control_writer(talk.session) as writer:
        writer.append("talk.rewound", key="rewind-1", data={"start": asked.seq})
    talk.ask("What is a grey heron?")
    assert [each.question_changed for each in talk.turns()] == [True, False]
    with talk.crud.repository.control_writer(talk.session) as writer:
        writer.append("talk.rewind-undone", key="rewind-1-undone", data={"rewind": "rewind-1"})
    assert [each.question_changed for each in talk.turns()] == [False, False]


def begins(helga, turn: str) -> None:  # noqa: F811
    with helga.user.local("cli"), helga.crud.repository.control_writer(helga.session) as writer:
        writer.append("interactive.started", key=turn, turn=turn, data={"message_id": turn})


def tracked(helga) -> list[TurnRan]:  # noqa: F811
    with helga.user.local("cli"):
        return turns_of(helga.crud, helga.session, helga.crud.repository.control_read(helga.session).events)


def test_a_change_the_person_took_back_counts_for_the_turn_that_made_it(helga):  # noqa: F811
    begins(helga, "turn-1")
    helga.says("turn-1", at=["06:30"])
    assert [each.undone for each in tracked(helga)] == [0]
    back, *_ = helga.undo(helga.changes()[0])
    assert [each.undone for each in tracked(helga)] == [1]
    helga.undo(back)
    assert [each.undone for each in tracked(helga)] == [0], "the person wanted it after all"


def test_a_no_to_its_card_counts_for_the_turn_that_left_it(helga):  # noqa: F811
    begins(helga, "turn-1")
    with helga.user.local("cli"), helga.crud.repository.control_writer(helga.session) as writer:
        writer.append("talk.asked", key="ask-1", data={})
        writer.append("heinzel.answered", key="ask-1", data={"yes": False})
    assert [each.refused_cards for each in tracked(helga)] == [1]


# For the Heinzel and for people ---------------------------------------------------------------------------------------


def test_the_heinzel_finds_its_own_turns_without_the_one_that_asks(talk):  # noqa: F811
    talk.ask("My secret word is Rumpelstiltskin")
    talk.ask()
    asks = interactive_turn_id("question-2")
    tool = TurnsTool(talk.crud, talk.session, asks)
    found = json.loads(tool.dispatch({"days": None}))
    assert found["turns"] == 1
    assert found["groups"][0]["version"] == "acme-fast-2"
    assert "Rumpelstiltskin" not in json.dumps(found)
    assert json.loads(tool.dispatch({"kind": "job"}))["turns"] == 0
    with pytest.raises(HeinzelError, match="does not fit"):
        tool.dispatch({"days": 0})


def test_every_turn_is_offered_it_and_told_when_to_use_it(talk):  # noqa: F811
    talk.ask()
    assert f"is in {NAME}: use it when you are asked how you do" in talk.sent[-1][1]
    assert what_it_did(None, NAME, {}, "{}") == "read"
    assert plain("turns:compare", done=True) == "Looked how its answers went"


def test_people_get_the_same_numbers_in_plain_words(talk):  # noqa: F811
    talk.ask()
    text = _render(compare(talk.crud, talk.session)).plain
    assert text.startswith("In the chat: acme-fast-2, high\n  1 turn, ")
    assert "Ended: done 1" in text
    assert "fewer than 10 turns" in text


def test_an_agent_gets_the_numbers_and_no_title_of_a_job(helga, monkeypatch):  # noqa: F811
    from heinzel.modules.heinzel import _turns_compared

    job = helga.job()
    monkeypatch.setattr(_turns_compared, "turns_of", lambda *_: [ran(1, kind="job", job=job.job_id)])
    assert helga("turns-compare").groups[0].job == job.title
    assert helga("turns-compare", way="mcp-stdio").groups[0].job == job.job_id
    assert helga("turns-compare", kind="chat").turns == 0
