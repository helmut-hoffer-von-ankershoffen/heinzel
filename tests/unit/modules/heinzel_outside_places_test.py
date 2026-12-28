"""A change at a connected place that a task of an outside agent prepared: whose wish it is, and what its agent hears.

Everything in here is made up.
"""

import threading
from datetime import UTC, datetime, timedelta

import pytest
from pydantic_ai.models.function import FunctionModel

from heinzel import CurrentUser, HeinzelError
from heinzel.kernel import McpChatSessions
from heinzel.modules.heinzel import _job_runs, _outside_runs
from heinzel.modules.heinzel._job_models import Access
from heinzel.modules.heinzel._job_place_models import MayTools
from heinzel.modules.heinzel._job_places import looked_up
from heinzel.modules.heinzel._outside_desk import OutsideDesk
from heinzel.modules.heinzel._outside_operations import Crew
from heinzel.modules.heinzel._outside_runs import OutsideTasks
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.modules.system.runner._snapshot import RunnerSnapshotService
from heinzel.modules.system.runner.chat import ChatService, _waiting
from heinzel.services.session._outside_crew import checked, here
from heinzel.testing import scaled
from tests.unit.modules.heinzel_job_places_test import LIBRARY, Life, change, library
from tests.unit.modules.user_chat_plugin_test import Models, Plugin, Settings

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

LARCH, BIRCH = here("Larch agent"), here("Birch agent")
LOST = "A change of this task went without a press, so it was not made"


class Shelf(list):
    """What was done at the library, which may refuse."""

    refuses = False

    def append(self, did):
        super().append(did)
        if self.refuses:
            msg = "There is no such book."
            raise HeinzelError(msg)


class Asked:
    """Pip may prepare changes at the library, and outside agents ask for some."""

    def __init__(self, kernel, tmp_path, done) -> None:
        self.kernel, self.pip, self.done = kernel, Life(kernel), done
        pip = self.pip
        with pip.user.local("web-session"):
            given = looked_up(kernel, Access(may=[MayTools(place=LIBRARY, changes=True)]), Access())
            ask = pip.journal.ask(pip.session, given, by="person")
            pip.journal.answer(pip.session, ask.ask_id, ask.digest, yes=True)
        thinks = Plugin(lambda name: FunctionModel(pip.model, model_name=name))
        chat = UserChatService(
            pip.crud, pip.user, RunnerSnapshotService(), load=Settings, models=Models(thinks), tools_kernel=kernel
        )
        self.tasks = OutsideTasks(kernel, pip.crud, chat)
        self.crew = Crew(OutsideDesk(kernel, pip.crud, chat, self.tasks), tmp_path)

    def wants(self, *titles, agent=LARCH, task=None):
        """An agent asks for these books, in a new task or in the one it gave; its id."""
        self.pip.steps = [change(title) for title in titles]
        if task is None:
            task = checked(self.crew, agent, "task_give", {"task": "Keep my books", "to": "Pip"})["task"]
        else:
            checked(self.crew, agent, "task_say", {"task": task, "text": "This one, too."})
        while working := [each for each in threading.enumerate() if each.name == "hz-task"]:
            working[0].join(scaled(20))
        return task

    def look(self, task, agent=LARCH):
        return checked(self.crew, agent, "task_look", {"task": task})["tasks"][0]

    @property
    def cards(self):
        [chat] = self.kernel.resolve(McpChatSessions).heinzel_actions_chats(self.pip.session)
        return chat.actions

    def press(self, card="a1", *, yes=True):
        [chat] = self.kernel.resolve(McpChatSessions).heinzel_actions_chats(self.pip.session)
        chats = self.kernel.resolve(ChatService)
        (chats.confirm if yes else chats.decline)(chat.id, card)

    def waiting(self):
        return [(each.arguments["title"], each.status) for each in self.cards]


@pytest.fixture
def asked(make_kernel, tmp_path, monkeypatch):
    monkeypatch.setattr(_job_runs, "WAIT", 0.02)
    done = Shelf()
    kernel = make_kernel(builtins=True, library=library(done))
    with kernel.resolve(CurrentUser).local("cli"):
        yield Asked(kernel, tmp_path, done)


def test_the_card_names_the_agent_and_the_agent_hears_that_it_waits(asked):
    task = asked.wants("Dune")
    [card] = asked.cards
    assert card.note == "“Larch agent”, a program outside, asked for this."
    assert "One of its jobs" not in card.more
    assert card.more.endswith("It prepared this while nobody watched.")
    told = asked.look(task)
    assert told["state"] == "needs-the-person"
    assert len(told["waits_for"]) == 1
    assert [each["what"] for each in told["did"]] == ["Suggested a change to its person"]
    assert "Dune" not in str(told)
    assert asked.done == []


@pytest.mark.parametrize(("yes", "state", "said"), [(True, "done", "said yes"), (False, "declined", "said no")])
def test_the_agent_and_the_next_run_hear_of_the_press(asked, yes, state, said):
    task = asked.wants("Dune")
    asked.press(yes=yes)
    assert asked.done == (["renew Dune"] if yes else [])
    told = asked.look(task)
    assert (told["state"], told["waits_for"]) == (state, [])
    assert f"Its person {said} to a change" in told["why"]
    asked.pip.said.clear()
    asked.wants(task=task)
    assert f"your person {said} to a change that you suggested earlier" in asked.pip.said[0]
    assert "why" not in asked.look(task)


def test_a_change_that_failed_after_the_press_is_not_called_done(asked):
    task = asked.wants("Dune")
    asked.done.refuses = True
    asked.press()
    told = asked.look(task)
    assert told["state"] == "failed"
    assert told["why"].endswith("A change of this task was pressed, and it failed")


def test_a_card_nobody_pressed_for_a_week_is_not_told_as_done(asked, monkeypatch):
    task = asked.wants("Dune")
    later = datetime.now(UTC) + timedelta(days=7, seconds=5)
    monkeypatch.setattr("heinzel.modules.system.runner.chat._store.now", lambda: later)
    told = asked.look(task)
    assert (told["state"], told["waits_for"], told["why"]) == ("declined", [], LOST)
    asked.pip.said.clear()
    asked.wants(task=task)
    assert f"hz says: {LOST}." in asked.pip.said[0]


def test_what_one_task_asks_for_never_takes_the_place_of_another_wish(asked):
    first, second = asked.wants("Dune"), asked.wants("Emma", agent=BIRCH)
    asked.wants("Momo", task=first)
    assert asked.waiting() == [("Dune", "pending"), ("Emma", "pending"), ("Momo", "pending")]
    assert [each.note.partition("”")[0] for each in asked.cards] == ["“Larch agent", "“Birch agent", "“Larch agent"]
    assert [len(asked.look(*each)["waits_for"]) for each in ((first, LARCH), (second, BIRCH))] == [2, 1]


def test_the_very_same_change_again_is_one_card(asked):
    task = asked.wants("Dune")
    asked.wants("Dune", task=task)
    assert asked.waiting() == [("Dune", "declined"), ("Dune", "pending")]
    told = asked.look(task)
    assert (told["state"], len(told["waits_for"]), "why" in told) == ("needs-the-person", 1, False)


def test_a_card_of_a_run_that_was_cut_off_is_known_as_well(asked, monkeypatch):
    monkeypatch.setattr(OutsideTasks, "_end", lambda *_: None)
    monkeypatch.setattr(_outside_runs, "LEFT", timedelta(0))
    task = asked.wants("Dune")
    with asked.pip.user.local("daemon"):
        asked.tasks.left()
    assert len(asked.look(task)["waits_for"]) == 1


def test_the_chat_knows_the_runs_of_a_task_by_their_name():
    assert f"/{_outside_runs._RUN}" == _waiting._TASK_RUN
