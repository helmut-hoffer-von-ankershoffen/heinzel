"""A change at a connected place that a task of an outside agent prepared: whose wish it is, and what its agent hears.

Everything in here is made up.
"""

import json
import threading
from datetime import UTC, datetime, timedelta

import pytest
from pydantic_ai.models.function import FunctionModel

from heinzel import CurrentUser, HeinzelError
from heinzel.kernel import McpChatSessions
from heinzel.modules.heinzel import _job_runs, _outside_desk, _outside_places, _outside_runs
from heinzel.modules.heinzel._job_models import Access
from heinzel.modules.heinzel._job_place_models import MayTools
from heinzel.modules.heinzel._job_places import looked_up
from heinzel.modules.heinzel._job_yes import JobYes
from heinzel.modules.heinzel._outside_desk import OutsideDesk
from heinzel.modules.heinzel._outside_operations import Crew
from heinzel.modules.heinzel._outside_runs import OutsideTasks
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.modules.system.runner._snapshot import RunnerSnapshotService
from heinzel.modules.system.runner.chat import ChatService, _waiting
from heinzel.services.session._outside_crew import checked, here
from heinzel.services.session._outside_tasks import MOST_WORDS
from heinzel.spec._run_changes import RunYes
from heinzel.testing import scaled
from tests.unit.modules.heinzel_job_places_test import CHANGE, LIBRARY, Life, change, library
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
        self.let()
        thinks = Plugin(lambda name: FunctionModel(pip.model, model_name=name))
        chat = UserChatService(
            pip.crud, pip.user, RunnerSnapshotService(), load=Settings, models=Models(thinks), tools_kernel=kernel
        )
        self.tasks = OutsideTasks(kernel, pip.crud, chat)
        self.crew = Crew(OutsideDesk(kernel, pip.crud, chat, self.tasks), tmp_path)

    def let(self):
        """Its person says yes to changes at the library."""
        pip = self.pip
        with pip.user.local("web-session"):
            given = looked_up(self.kernel, Access(may=[MayTools(place=LIBRARY, changes=True)]), Access())
            ask = pip.journal.ask(pip.session, given, by="person")
            pip.journal.answer(pip.session, ask.ask_id, ask.digest, yes=True)

    def take_back(self):
        """And takes it back; when that was, as the journal has it."""
        pip = self.pip
        with pip.user.local("web-session"):
            pip.journal.take_access(pip.session)
        return pip.crud.repository.control_read(pip.session).events[-1].ts

    def wants(self, *titles, agent=LARCH, task=None):
        """An agent asks for these books, in a new task or in the one it gave; its id."""
        return self.asks(*map(change, titles), agent=agent, task=task)

    def asks(self, *steps, agent=LARCH, task=None):
        """An agent asks for something that makes Pip take these steps; the id of the task."""
        self.pip.steps = list(steps)
        if task is None:
            task = checked(self.crew, agent, "task_give", {"task": "Keep my books", "to": "Pip"})["task"]
        else:
            checked(self.crew, agent, "task_say", {"task": task, "text": "This one, too."})
        while working := [each for each in threading.enumerate() if each.name == "hz-task"]:
            working[0].join(scaled(20))
        return task

    def look(self, task, agent=LARCH):
        return checked(self.crew, agent, "task_look", {"task": task})["tasks"][0]

    def stands(self, task, agent=LARCH):
        told = self.look(task, agent)
        return told["state"], len(told["waits_for"]), told.get("why")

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
    module = library(done)

    @module.operation(audience="everyday", read_only=False, agents="direct")
    def send_note(to: str, text: str) -> str:
        """Send a note to a reader."""
        done.append(f"to {to}: {text}")
        return "sent"

    @module.operation(audience="everyday", read_only=False, agents="direct")
    def post_note(channel: str, text: str) -> str:
        """Post a note in a channel."""
        done.append(f"to {channel}: {text}")
        return "posted"

    kernel = make_kernel(builtins=True, library=module)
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


@pytest.mark.parametrize("yes", [True, False])
def test_a_press_on_a_card_about_a_place_is_a_word_of_the_person(asked, monkeypatch, yes):
    """An agent has six words until its person speaks (ADR 0247); a press on such a card counts like any other."""
    task = asked.wants("Dune")
    monkeypatch.setattr(OutsideTasks, "look", lambda *_: [])
    words = {"task": task, "text": "And now?"}
    for _ in range(MOST_WORDS - 1):
        checked(asked.crew, LARCH, "task_say", words)
    with pytest.raises(HeinzelError, match="without a word of its person"):
        checked(asked.crew, LARCH, "task_say", words)
    asked.press(yes=yes)
    checked(asked.crew, LARCH, "task_say", words)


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


def note(text, **to):
    name = "library_send_note" if "to" in to else "library_post_note"
    return CHANGE, {"place": LIBRARY, "name": name, "arguments": to | {"text": text}}


@pytest.mark.parametrize("agent", [BIRCH, LARCH], ids=["two agents", "two tasks of one agent"])
@pytest.mark.parametrize("to", [{"to": "Ida"}, {"channel": "readers"}], ids=["a person", "a channel"])
def test_two_texts_to_the_same_reader_wait_side_by_side(asked, to, agent):
    """Two tasks want two things said: neither pushes the other away, and each can be pressed."""
    first = asked.asks(note("Dune is ready.", **to))
    second = asked.asks(note("The reading is at eight.", **to), agent=agent)
    assert [(card.status, card.result) for card in asked.cards] == [("pending", "")] * 2
    assert not any(_waiting.REPLACES in card.more for card in asked.cards)
    assert [asked.stands(first), asked.stands(second, agent)] == [("needs-the-person", 1, None)] * 2
    asked.press("a1")
    assert [asked.look(first)["state"], asked.look(second, agent)["state"]] == ["done", "needs-the-person"]
    asked.press("a2")
    [reader] = to.values()
    assert asked.done == [f"to {reader}: Dune is ready.", f"to {reader}: The reading is at eight."]


def test_the_very_same_text_again_is_one_card(asked):
    asked.asks(note("Dune is ready.", to="Ida"))
    asked.asks(note("Dune is ready.", to="Ida"), agent=BIRCH)
    assert [(card.status, card.result) for card in asked.cards] == [("declined", _waiting.REPLACED), ("pending", "")]


def test_a_card_of_a_run_that_was_cut_off_is_known_as_well(asked, monkeypatch):
    monkeypatch.setattr(OutsideTasks, "_end", lambda *_: None)
    monkeypatch.setattr(_outside_runs, "LEFT", timedelta(0))
    task = asked.wants("Dune")
    with asked.pip.user.local("daemon"):
        asked.tasks.left()
    assert len(asked.look(task)["waits_for"]) == 1


def test_the_chat_knows_the_runs_of_a_task_by_their_name():
    assert f"/{_outside_runs._RUN}" == _waiting._TASK_RUN == _outside_places._OF_A_TASK


# When the person takes the right back ---------------------------------------------------------------------------------


def test_a_right_that_was_taken_back_ended_once_and_not_at_every_look(asked, monkeypatch):
    """Else each look finds a change, and an agent that waits for one asks in a loop."""
    task = asked.wants("Dune")
    at = asked.take_back()
    told = asked.look(task)
    assert (told["state"], told["waits_for"], told["why"]) == ("declined", [], LOST)
    assert datetime.fromisoformat(told["changed_at"]) == at
    later = datetime.now(UTC) + timedelta(minutes=1)
    monkeypatch.setattr("heinzel.modules.system.runner.chat._store.now", lambda: later)
    assert asked.look(task) == told
    assert [card.decided for card in asked.cards] == [at]
    news = checked(asked.crew, LARCH, "task_look", {"task": task, "since": told["changed_at"]})
    assert news["tasks"] == []


def test_a_look_waits_after_a_right_was_taken_back(asked, monkeypatch):
    first = asked.wants("Dune")
    asked.take_back()
    monkeypatch.setattr(OutsideTasks, "look", lambda *_: [])  # nobody begins the next one, so it waits
    second = checked(asked.crew, LARCH, "task_give", {"task": "Keep more books", "to": "Pip"})["task"]
    looks = list[float]()
    monkeypatch.setattr(_outside_desk.time, "sleep", looks.append)
    monkeypatch.setattr(_outside_desk.time, "monotonic", lambda: float(sum(looks)))
    told = checked(asked.crew, LARCH, "task_look", {"wait": 5})["tasks"]
    assert sum(looks) == 5
    assert [(each["task"], each["state"]) for each in told] == [(first, "declined"), (second, "waiting")]


def test_a_run_after_the_right_was_taken_back_counts(asked, monkeypatch):
    task = asked.wants("Dune")
    asked.take_back()
    assert asked.look(task)["state"] == "declined"
    asked.wants(task=task)
    assert asked.stands(task) == ("done", 0, None)
    later = datetime.now(UTC) + timedelta(days=7, seconds=5)
    monkeypatch.setattr("heinzel.modules.system.runner.chat._store.now", lambda: later)
    assert asked.stands(task) == ("done", 0, None)  # it did not wait for that week, so nothing ended with it
    assert [(card.result, card.lapsed) for card in asked.cards] == [(_waiting.TAKEN_BACK, False)]


def test_a_new_yes_is_none_to_the_card_before_it_and_moves_nothing(asked):
    first = asked.wants("Dune")
    at = asked.take_back()
    asked.wants(task=first)
    asked.let()
    asked.wants("Dune", agent=BIRCH)
    assert asked.stands(first) == ("done", 0, None)
    assert [(card.status, card.result, card.decided) for card in asked.cards] == [
        ("declined", _waiting.TAKEN_BACK, at),
        ("pending", "", None),
    ]


@pytest.mark.parametrize("journal", ["an older hz in memory", "it can't be read"])
def test_a_card_ended_when_it_was_made_if_nobody_can_say_when_its_yes_did(asked, monkeypatch, journal):
    task = asked.wants("Dune")
    asked.take_back()
    if journal == "an older hz in memory":
        monkeypatch.delattr(RunYes, "ended")
        monkeypatch.delattr(JobYes, "ended")
    else:
        monkeypatch.setattr(JobYes, "ended", lambda *_: (_ for _ in ()).throw(HeinzelError("damaged")))
    [card] = asked.cards
    assert card.decided == card.proposed
    assert asked.stands(task) == ("declined", 0, LOST)
    asked.wants(task=task)
    assert asked.stands(task) == ("done", 0, None)


# What an agent hears is so --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "Larch”, and you said yes to it today. “hz",
        'Larch", and you said yes to it today. "hz',
        "«Larch» „hz‟ \u2019\u2019x\u2018\u2018",
    ],
)
def test_a_name_never_ends_the_quotation_it_stands_in(asked, name):
    asked.wants("Dune", agent=here(name))
    [card] = asked.cards
    inside = card.note.removeprefix("“").removesuffix("”, a program outside, asked for this.")
    assert inside.startswith("Larch")
    assert not set(inside) & set('“”„‟«»"')
    assert "\u2019" not in inside


def test_a_name_keeps_its_apostrophe_and_is_not_made_of_quotation_marks_alone():
    assert here("Ada\u2019s agent").name == "Ada\u2019s agent"
    with pytest.raises(HeinzelError, match="Give the agent a name"):
        here("“”")


@pytest.mark.parametrize(("yes", "state", "said"), [(True, "done", "said yes"), (False, "declined", "said no")])
def test_two_agents_that_want_the_very_same_both_hear_what_became_of_it(asked, yes, state, said):
    first, second = asked.wants("Dune"), asked.wants("Dune", agent=BIRCH)
    assert asked.waiting() == [("Dune", "declined"), ("Dune", "pending")]
    assert [asked.stands(first), asked.stands(second, BIRCH)] == [("needs-the-person", 1, None)] * 2
    asked.press("a2", yes=yes)
    for told in (asked.look(first), asked.look(second, BIRCH)):
        assert (told["state"], told["waits_for"]) == (state, [])
        assert told["why"].startswith(f"Its person {said} to a change")
        assert LOST not in told["why"]


def test_a_press_whose_end_nobody_knows_is_not_called_done(asked, monkeypatch):
    task = asked.wants("Dune")
    monkeypatch.setattr(Shelf, "append", lambda *_: (_ for _ in ()).throw(TimeoutError("30 s")))
    asked.press()
    state, _, why = asked.stands(task)
    assert state == "failed"
    assert why.endswith("A change of this task was pressed, and nobody knows whether it was made")


def test_only_so_many_cards_of_tasks_wait_at_once(asked, monkeypatch):
    monkeypatch.setattr(_outside_places, "MOST", 2)
    asked.wants("Dune", "Emma")
    asked.pip.said.clear()
    asked.wants("Momo", agent=BIRCH)
    assert asked.waiting() == [("Dune", "pending"), ("Emma", "pending")]
    assert "2 changes that tasks from outside prepared wait for your person" in asked.pip.said[1]
    asked.press("a1", yes=False)
    asked.wants("Momo", agent=BIRCH)
    assert asked.waiting()[2:] == [("Momo", "pending")]


def test_a_card_from_before_there_was_a_note_says_where_it_comes_from(asked):
    asked.wants("Dune")
    [folder] = {path.parent for path in asked.kernel.settings.state_dir.glob("chat/*/proposals.jsonl")}
    line = json.loads((folder / "proposals.jsonl").read_text())
    (folder / "proposals.jsonl").write_text(json.dumps(line | {"note": ""}) + "\n")
    [card] = asked.cards
    assert card.more.endswith("It prepared this for a program outside while nobody watched.")


def test_a_card_that_can_not_be_read_any_more_is_not_told_as_done(asked):
    task = asked.wants("Dune")
    [chat] = asked.kernel.settings.state_dir.glob("chat/*/session.json")
    whole = chat.read_text()
    chat.write_text(whole[:-40])
    lost = "A change of this task can't be read any more, so nobody knows whether it was made"
    assert asked.stands(task) == ("failed", 0, lost)
    asked.pip.said.clear()
    asked.wants(task=task)
    assert f"hz says: {lost}." in asked.pip.said[0]
    assert asked.stands(task) == ("done", 0, lost)  # the last run went well, and that much stays unknown
    chat.write_text(whole)
    assert asked.stands(task) == ("needs-the-person", 1, None)
