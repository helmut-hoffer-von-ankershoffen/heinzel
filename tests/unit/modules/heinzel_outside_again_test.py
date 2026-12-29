"""A text that a task writes again, a record that can't be read, and what else moves the cards of outside agents.

Everything in here is made up.
"""

from unittest.mock import Mock

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _heinzel_delete, _outside_room
from heinzel.modules.heinzel._heinzel_delete import HeinzelDeletion
from heinzel.modules.heinzel._outside_runs import OutsideTasks
from heinzel.modules.system.runner.chat import _waiting
from heinzel.services.core._notifications import HeinzelNoticeRemoval
from heinzel.services.session._chat_services import PersonalChatRemoval
from heinzel.services.session._outside_crew import checked, here
from heinzel.services.session._outside_names import as_now, without_quotation_marks
from heinzel.services.session._outside_tasks import MOST_WORDS
from tests.unit.modules.heinzel_outside_places_test import BIRCH, LARCH, asked, note  # noqa: F401 - the fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

FIRST, SECOND, THIRD = (note(f"Dune is ready{end}", to="Ida") for end in (".", " now.", ", and Emma, too."))
GONE, WAITS = ("declined", _waiting.REPLACED), ("pending", "")


def cards(asked):  # noqa: F811
    return [(card.status, card.result) for card in asked.cards]


def stop(asked, task, agent=LARCH):  # noqa: F811
    return checked(asked.crew, agent, "task_stop", {"task": task})


# A text that a task writes again ------------------------------------------------------------------------------------


def test_a_text_its_task_writes_again_takes_the_place_of_the_older_one(asked):  # noqa: F811
    task = asked.asks(FIRST)
    asked.asks(SECOND, task=task)
    assert cards(asked) == [GONE, WAITS]
    assert _waiting.REPLACES in asked.cards[1].more
    assert asked.stands(task) == ("needs-the-person", 1, None)
    with pytest.raises(HeinzelError, match="A newer one took its place"):
        asked.press("a1")
    asked.press("a2")
    assert asked.done == ["to Ida: Dune is ready now."]
    assert asked.look(task)["state"] == "done"


def test_two_texts_of_one_run_wait_side_by_side(asked):  # noqa: F811
    asked.asks(FIRST, SECOND)
    assert cards(asked) == [WAITS, WAITS]


def test_a_text_to_somebody_else_takes_no_place(asked):  # noqa: F811
    task = asked.asks(FIRST)
    asked.asks(note("Dune is ready now.", to="Nele"), task=task)
    assert cards(asked) == [WAITS, WAITS]


def test_the_first_text_once_more_is_the_one_that_waits(asked):  # noqa: F811
    task = asked.asks(FIRST)
    asked.asks(SECOND, task=task)
    asked.asks(FIRST, task=task)
    assert cards(asked) == [GONE, GONE, WAITS]
    assert asked.stands(task) == ("needs-the-person", 1, None)


@pytest.mark.parametrize("limit", ["MOST", "MOST_OF_ONE"])
def test_a_text_written_again_has_room_at_the_limit(asked, monkeypatch, limit):  # noqa: F811
    monkeypatch.setattr(_outside_room, limit, 2)
    asked.wants("Emma")
    task = asked.asks(FIRST)
    for again in (SECOND, THIRD):
        asked.asks(again, task=task)
        assert asked.stands(task) == ("needs-the-person", 1, None)
    assert cards(asked) == [WAITS, GONE, GONE, WAITS]
    other = asked.asks(FIRST)
    assert asked.look(other)["state"] == "declined"  # another task has no room for that


@pytest.mark.parametrize("writes_again", ["the first", "the second"])
def test_a_text_another_task_waits_for_as_well_stays_for_that_one(asked, writes_again):  # noqa: F811
    first, second = asked.asks(FIRST), asked.asks(FIRST, agent=BIRCH)
    mine, theirs = ((first, LARCH), (second, BIRCH))[:: 1 if writes_again == "the first" else -1]
    asked.asks(SECOND, task=mine[0], agent=mine[1])
    assert cards(asked) == [GONE, WAITS, WAITS]
    assert asked.stands(*theirs) == ("needs-the-person", 1, None)
    assert asked.cards[1].note == f"“{theirs[1].name}”, a program outside, asked for this."
    stop(asked, *theirs)
    assert [status for status, _ in cards(asked)] == ["declined", "declined", "pending"]
    assert asked.stands(*mine) == ("needs-the-person", 1, None)
    asked.press("a3")
    assert asked.look(*mine)["state"] == "done"


@pytest.mark.parametrize("yes", [True, False])
def test_what_became_of_a_text_a_task_has_replaced_says_nothing_about_it(asked, yes):  # noqa: F811
    first, second = asked.asks(FIRST), asked.asks(FIRST, agent=BIRCH)
    asked.asks(SECOND, task=second, agent=BIRCH)
    asked.press("a2", yes=yes)
    assert asked.look(first)["state"] == ("done" if yes else "declined")
    assert asked.stands(second, BIRCH) == ("needs-the-person", 1, None)
    asked.press("a3")
    assert asked.look(second, BIRCH)["state"] == "done"


def test_a_text_that_was_sent_before_it_was_written_again_still_counts(asked):  # noqa: F811
    task = asked.asks(FIRST)
    asked.press("a1")
    asked.asks(SECOND, task=task)
    assert cards(asked)[1] == WAITS
    asked.press("a2")
    assert asked.done == ["to Ida: Dune is ready.", "to Ida: Dune is ready now."]
    assert asked.look(task)["state"] == "done"


def test_no_place_is_free_when_the_older_text_stays_for_another_task(asked, monkeypatch):  # noqa: F811
    asked.asks(FIRST)
    second = asked.asks(FIRST, agent=BIRCH)
    monkeypatch.setattr(_outside_room, "MOST", 1)
    asked.asks(SECOND, task=second, agent=BIRCH)
    assert cards(asked) == [GONE, WAITS]


# Who asked ----------------------------------------------------------------------------------------------------------


def test_a_card_names_an_agent_that_still_waits_for_it(asked):  # noqa: F811
    asked.wants("Dune")
    second = asked.wants("Dune", agent=BIRCH)
    assert asked.cards[1].note.startswith("“Birch agent”")
    stop(asked, second, BIRCH)
    assert asked.cards[1].note == "“Larch agent”, a program outside, asked for this."


# A record that can't be read ----------------------------------------------------------------------------------------


def test_nothing_is_pressed_while_nobody_can_say_whether_its_task_was_stopped(asked):  # noqa: F811
    stop(asked, asked.wants("Dune"))
    task = asked.asks(FIRST)
    asked.asks(SECOND, task=task)
    path = next(each for each in asked.tasks.journal.files() if each.exists())
    whole = path.read_bytes()
    path.write_bytes(b"no record\n" + whole)
    for card in ("a1", "a2", "a3"):
        with pytest.raises(HeinzelError, match="can't read the record of the tasks"):
            asked.press(card)
    assert asked.done == []
    path.write_bytes(whole)
    assert [status for status, _ in cards(asked)] == ["declined", "declined", "pending"]
    asked.press("a3")
    assert asked.done == ["to Ida: Dune is ready now."]


# What a task says of itself -----------------------------------------------------------------------------------------


def test_a_question_stays_one_when_a_change_had_no_room(asked, monkeypatch):  # noqa: F811
    monkeypatch.setattr(_outside_room, "MOST", 1)
    asked.wants("Dune")
    asked.pip.report = "There are two.\n\nQuestion: Which one?"
    task = asked.wants("Emma", agent=BIRCH)
    with asked.pip.user.local("daemon"):
        assert asked.tasks.journal.all()[task].state == "asks-you"
    state, _, why = asked.stands(task, BIRCH)
    assert state == "asks-you"
    assert why.startswith("A change of this task could not be suggested")
    asked.pip.said.clear()
    asked.wants(task=task, agent=BIRCH)
    assert f"hz says: {why}." in asked.pip.said[0]


@pytest.mark.parametrize("yes", [True, False])
def test_a_press_on_a_card_at_a_place_opens_six_more_words(asked, monkeypatch, yes):  # noqa: F811
    task = asked.wants("Dune")
    monkeypatch.setattr(OutsideTasks, "look", lambda *_: [])

    def says(number):
        checked(asked.crew, LARCH, "task_say", {"task": task, "text": f"And number {number}?"})

    for number in range(MOST_WORDS - 1):
        says(number)
    with pytest.raises(HeinzelError, match="You have said 6 things"):
        says("last")
    asked.press(yes=yes)
    says("last")


def test_a_change_of_a_heinzel_that_was_deleted_is_not_told_as_done(asked, monkeypatch):  # noqa: F811
    task = asked.wants("Dune")
    monkeypatch.setattr(_heinzel_delete._chat_parts, "PARTS", ())
    chats, notices = Mock(spec=PersonalChatRemoval), Mock(spec=HeinzelNoticeRemoval)
    chats.damaged.return_value = []
    [chat] = asked.kernel.settings.state_dir.glob("chat/*/session.json")
    with asked.pip.user.local("daemon"):
        assert HeinzelDeletion(asked.pip.crud, chats, notices).delete(asked.pip.session).deleted_at
    chat.unlink()  # its chats go with it
    assert asked.stands(task) == ("failed", 0, "This Heinzel is not there any more")
    assert stop(asked, task)["state"] == "failed"


# A name -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["\u02bc'Larch", "'\u05f3Larch", "Larch\u05f3'\u02bc", "\u02bc '\u05f3' Larch", "O'Larch"]
)
def test_a_name_that_was_cleaned_stays_as_it_is(name):
    agent = here(name)
    assert without_quotation_marks(agent.name) == agent.name
    assert as_now(agent.key, agent.name) == (agent.key, agent.name)
