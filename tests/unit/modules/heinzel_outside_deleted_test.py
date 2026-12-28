"""What outside agents gave a Heinzel ends when its person deletes that Heinzel for good (ADR 0148, ADR 0247)."""

from datetime import timedelta
from unittest.mock import Mock

import pytest

from heinzel.modules.heinzel import _heinzel_delete, _outside_runs
from heinzel.modules.heinzel._data_journal import note_read
from heinzel.modules.heinzel._heinzel_delete import HeinzelDeletion
from heinzel.modules.heinzel._outside_agents import OutsideAgents
from heinzel.services.core._notifications import HeinzelNoticeRemoval
from heinzel.services.session._chat_services import PersonalChatRemoval
from heinzel.services.session._outside_crew import here
from tests.unit.modules.heinzel_outside_test import outside  # noqa: F401 - a fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

CLAUDE = here("Claude on larch", "claude-code")
GONE = "This Heinzel is not there any more"


@pytest.fixture
def delete(outside, monkeypatch):  # noqa: F811
    """Delete one for good; what goes with a chat beside its record has tests of its own."""
    monkeypatch.setattr(_heinzel_delete._chat_parts, "PARTS", ())

    def go(name: str) -> None:
        chats, notices = Mock(spec=PersonalChatRemoval), Mock(spec=HeinzelNoticeRemoval)
        chats.damaged.return_value = []
        with outside.at_home():
            assert HeinzelDeletion(outside.crew.crud, chats, notices).delete(outside.crew.ids[name]).deleted_at

    return go


def test_its_open_tasks_are_stopped_and_hold_up_nobody_elses(outside, delete, monkeypatch):  # noqa: F811
    with monkeypatch.context() as closed:
        closed.setattr(outside.tasks, "look", lambda _: [])
        cut_off, waits, others = (
            outside("task_give", task=task, to=to)["task"]
            for task, to in (("Count", "Birch"), ("Count again", "Birch"), ("Count the songs", "Larch"))
        )
        with outside.crew.user.local("daemon"):
            outside.tasks.journal.begin(cut_off, "run-out-gone", 1)
    delete("Birch")
    monkeypatch.setattr(_outside_runs, "LEFT", timedelta(0))
    assert outside.left() == {"began": 1}
    told = {each["task"]: each for each in outside("task_look")["tasks"]}
    assert told[others]["state"] == "done"
    assert [(told[each]["state"], told[each]["why"]) for each in (cut_off, waits)] == [("stopped", GONE)] * 2


def test_an_agent_that_looks_first_hears_it_too(outside, delete, monkeypatch):  # noqa: F811
    monkeypatch.setattr(outside.tasks, "look", lambda _: [])
    outside("task_give", task="Count", to="Birch")
    delete("Birch")
    [task] = outside("task_look")["tasks"]
    assert (task["state"], task["why"]) == ("stopped", GONE)
    assert outside("crew_find")["you"]["open"] == 0


def test_a_task_that_asks_the_agent_something_ends_too(outside, delete):  # noqa: F811
    outside.crew.minds["Birch"] = lambda _: "There are two.\n\nQuestion: Which one?"
    key = outside.done(task="How old is the tree?", to="Birch")["task"]
    delete("Birch")
    outside.left()
    with outside.crew.user.local("daemon"):
        assert outside.tasks.journal.all()[key].state == "stopped", "nobody has to look first"
    [task] = outside("task_look")["tasks"]
    assert (task["state"], task["why"]) == ("stopped", GONE)
    assert "question" not in task
    assert "result" not in task
    assert outside("crew_find")["you"]["open"] == 0


def test_a_finished_task_says_why_it_has_no_result(outside, delete):  # noqa: F811
    assert "result" in outside.done(task="How old is the tree?", to="Birch")
    delete("Birch")
    [task] = outside("task_look")["tasks"]
    assert (task["state"], task["why"]) == ("done", GONE)
    assert "result" not in task


def test_a_task_that_comes_to_its_turn_after_that_is_not_begun(outside, delete, monkeypatch):  # noqa: F811
    with monkeypatch.context() as closed:
        closed.setattr(outside.tasks, "look", lambda _: [])
        key = outside("task_give", task="Count", to="Birch")["task"]
    delete("Birch")
    with outside.crew.user.local("daemon"):
        for thread in outside.tasks.look([outside.crew.ids["Birch"]]):
            thread.join()
        assert outside.tasks.journal.all()[key].state == "stopped"
    assert outside.crew.heard == []


def test_nothing_more_of_its_answers_goes_out(outside, delete):  # noqa: F811
    """Also not what hz had kept back, when its person allows this agent more later."""
    repository = outside.crew.crud.repository

    def reads(name):
        def mind(_heard):
            session = outside.crew.ids[name]
            events = repository.control_read(session).events
            turn = next(each.turn for each in reversed(events) if each.kind == "interactive.started")
            note_read(repository, session, turn, "mail")
            return f"Ida writes to {name} that the choir meets on Friday."

        return mind

    outside.crew.minds |= {name: reads(name) for name in ("Birch", "Larch")}
    for name in ("Birch", "Larch"):
        assert "result" not in outside.done(CLAUDE, task="When does the choir meet?", to=name)
    delete("Birch")
    with outside.at_home():
        OutsideAgents(outside.tasks.journal).decide(CLAUDE, ["mail"], yes=True)
    told = {each["to"]: each for each in outside("task_look", CLAUDE)["tasks"]}
    assert "Friday" in told["Larch"]["result"]["text"]
    assert "Friday" not in str(told["Birch"])
