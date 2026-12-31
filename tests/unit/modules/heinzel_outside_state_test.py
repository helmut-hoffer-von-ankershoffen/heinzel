"""A task from outside holds nobody up, survives an update of hz, and lets nothing out by a side door (ADR 0247).

Everything in here is made up.
"""

import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _next_in_line, _outside_desk, _outside_runs, _taken_up
from heinzel.modules.heinzel._data_journal import note_read, turns_that_read
from heinzel.modules.heinzel._job_left import RunFile, folder_of
from heinzel.modules.heinzel._outside_agents import OutsideAgents
from heinzel.modules.heinzel._outside_ask import take_away
from heinzel.modules.heinzel._outside_runs import CUT_OFF, OutsideTasks, quoted
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.services.core import _held_work
from heinzel.testing import scaled
from tests.unit.modules.heinzel_outside_ask_test import CLAUDE
from tests.unit.modules.heinzel_outside_test import outside  # noqa: F401 - the fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

MAIL = "Ida writes that the choir meets on Friday."


def events(desk):
    with desk.at_home():
        return desk.crew.crud.repository.control_read(desk.crew.ids["Birch"]).events


def reads(desk, kind="mail"):
    turn = next(e.turn for e in reversed(events(desk)) if e.kind.endswith("started"))
    note_read(desk.crew.crud.repository, desk.crew.ids["Birch"], turn, kind)


class Slow:
    """Birch works on a task until it may go on."""

    def __init__(self, desk):
        self.began, self.go_on, self.person = threading.Event(), threading.Event(), []
        desk.crew.minds["Birch"] = desk.crew.minds["Helmi"] = self  # the talk with the person has no name

    def __call__(self, heard):
        if "outside agent" not in heard.prompt:
            self.person.append(heard.prompt)
            return "Here I am."
        self.began.set()
        self.go_on.wait(scaled(20))
        return "Forty songs."


def test_what_the_person_wrote_during_a_task_is_answered_after_it(outside, monkeypatch):  # noqa: F811
    monkeypatch.setattr(_next_in_line, "PAGE_ASKS", 0.02)
    monkeypatch.setattr(_taken_up, "PAGE_ASKS", 0.02)
    slow = Slow(outside)
    outside("task_give", task="Count the songs", to="Birch")
    assert slow.began.wait(scaled(20))
    with outside.crew.user.local("web-session"):  # from the phone, which is then put away
        outside.crew.crud.accept(outside.crew.ids["Birch"], MessageRequest(request_id="mine", text="Are you there?"))
    slow.go_on.set()
    outside.settle()
    _held_work.wait()
    assert outside.chat_of("Birch")[-1] == ("assistant", "Here I am.")
    assert len(slow.person) == 1


def test_an_update_waits_for_a_task_that_runs(outside):  # noqa: F811
    slow, held = Slow(outside), []
    before = _held_work.WORK.set((lambda: held.append("begins"), lambda: held.append("ends")))
    try:
        outside("task_give", task="Count the songs", to="Birch")
        assert slow.began.wait(scaled(20))
        assert (_held_work.running(), held) == (True, ["begins"])
    finally:
        _held_work.WORK.reset(before)
        slow.go_on.set()
        outside.settle()
    assert held == ["begins", "ends"]


def test_a_call_over_the_line_is_held_as_the_start_of_hz_said(outside, monkeypatch):  # noqa: F811
    held = []
    monkeypatch.setattr(_outside_runs, "LEFT", timedelta(0))
    monkeypatch.setattr("heinzel.modules.heinzel._outside_operations.open_line", lambda *_: None)
    startup, start = [], outside.tasks.after_the_start
    monkeypatch.setattr(outside.tasks, "after_the_start", lambda: startup.append(start()))
    work = (lambda: held.append("begins"), lambda: held.append("ends"))
    before = _held_work.WORK.set(work)
    try:
        outside.agents.share()
    finally:
        _held_work.WORK.reset(before)
    # With no grace period, a scan still in flight could also pick up the new task.
    [scan] = startup
    scan.join(scaled(20))
    assert not scan.is_alive()
    call = threading.Thread(target=outside, args=("task_give",), kwargs={"task": "Count", "to": "Birch"})
    call.start()
    call.join(scaled(20))
    assert not call.is_alive()
    outside.settle()
    assert held == ["begins", "ends"]


def test_recovery_and_a_delayed_worker_do_the_task_only_once(outside, monkeypatch):  # noqa: F811
    """The first worker has started but hasn't claimed the task when the recovery scan finds it due."""
    held, both = [], threading.Barrier(2)
    work = outside.tasks._work

    def together(heinzel, ends):
        both.wait(scaled(20))
        work(heinzel, ends)

    class Later(datetime):
        @classmethod
        def now(cls, tz=UTC):
            return datetime.now(tz) + _outside_runs.LEFT + timedelta(seconds=1)

    monkeypatch.setattr(outside.tasks, "_work", together)
    with _held_work.WORK.set((lambda: held.append("begins"), lambda: held.append("ends"))):
        task = outside("task_give", task="Count", to="Birch")["task"]
        monkeypatch.setattr(_outside_runs, "datetime", Later)
        assert outside.left() == {"began": 1}
        outside.settle()
    assert held == ["begins", "begins", "ends", "ends"]
    assert outside("task_look", task=task)["tasks"][0]["state"] == "done"
    assert [name for name, _ in outside.crew.heard] == ["Birch"]


def cut_off_in_the_middle(outside, monkeypatch):  # noqa: F811
    """A task whose run began and never ended, with the file that says who runs it; its id."""
    run = "run-out-gone"
    with monkeypatch.context() as closed:
        closed.setattr(outside.tasks, "look", lambda _: [])
        task = outside("task_give", task="Count", to="Birch")["task"]
    birch, turn = outside.crew.ids["Birch"], interactive_turn_id(run)
    with outside.crew.user.local("daemon"):
        outside.tasks.journal.begin(task, run, 1)
        outside.crew.crud.accept(birch, MessageRequest(request_id=run, text="From Ada's agent"))
        with outside.crew.crud.repository.control_writer(birch) as writer:
            writer.append("interactive.started", key=turn, turn=turn, data={"message_id": run})
    RunFile(outside.crew.kernel.settings.state_dir, birch, run).write()
    monkeypatch.setattr(_outside_runs, "LEFT", timedelta(0))
    return task


def test_a_start_ends_the_task_of_a_killed_hz_without_the_background_service(outside, monkeypatch):  # noqa: F811
    with monkeypatch.context() as killed:
        killed.setattr("heinzel.modules.heinzel._job_left.born", lambda _: "long before this process")
        task = cut_off_in_the_middle(outside, monkeypatch)
    others = folder_of(outside.crew.kernel.settings.state_dir) / "run-of-a-job.json"
    others.write_text('{"session": "s", "run": "run-of-a-job", "pid": 1, "born": "long ago"}', encoding="utf-8")
    others.chmod(0o600)
    outside.tasks.after_the_start().join(scaled(20))
    [now] = outside("task_look", task=task)["tasks"]
    assert (now["state"], now["why"]) == ("failed", CUT_OFF)
    assert list(others.parent.glob("*.json")) == [others], "a job's own run is told by the background service"


def test_an_update_in_place_ends_the_task_it_cut_off(outside, monkeypatch):  # noqa: F811
    # The new hz has the number and the birth of the old one, which left this file: it looks like a run of its own.
    task = cut_off_in_the_middle(outside, monkeypatch)
    state = outside.crew.kernel.settings.state_dir
    outside.left()
    assert outside("task_look", task=task)["tasks"][0]["state"] == "working", "nobody else can tell"
    outside.tasks.after_the_start().join(scaled(20))
    [now] = outside("task_look", task=task)["tasks"]
    assert (now["state"], now["why"]) == ("failed", CUT_OFF)
    assert not list(folder_of(state).glob("*"))


def test_a_start_leaves_alone_what_runs_in_this_process(outside, monkeypatch):  # noqa: F811
    slow = Slow(outside)
    task = outside("task_give", task="Count the songs", to="Birch")["task"]
    assert slow.began.wait(scaled(20))
    monkeypatch.setattr(_outside_runs, "LEFT", timedelta(0))
    outside.tasks.after_the_start().join(scaled(20))
    assert outside("task_look", task=task)["tasks"][0]["state"] == "working"
    slow.go_on.set()
    outside.settle()
    assert outside("task_look", task=task)["tasks"][0]["state"] == "done"


def test_without_the_background_service_a_start_begins_what_waits_and_else_the_task_says_so(outside, monkeypatch):  # noqa: F811
    with monkeypatch.context() as closed:
        closed.setattr(OutsideTasks, "look", lambda *_: [])
        closed.setattr(_outside_desk, "_LONG", timedelta(0))
        closed.setattr(_outside_desk, "service_runs", lambda _: False)
        given = outside("task_give", task="Count", to="Birch")
        assert "background service does not run" in outside("task_look", task=given["task"])["tasks"][0]["why"]
    monkeypatch.setattr(_outside_runs, "LEFT", timedelta(0))
    outside.tasks.after_the_start().join(scaled(20))
    outside.settle()
    assert outside("task_look", task=given["task"])["tasks"][0]["state"] == "done"


@pytest.mark.parametrize("how", ["switch", "away"])
def test_a_look_that_waits_hears_nothing_more_once_the_agent_is_out(outside, monkeypatch, how):  # noqa: F811
    slow, got = Slow(outside), []
    task = outside("task_give", task="Count the songs", to="Birch")["task"]
    assert slow.began.wait(scaled(20))

    def look():
        try:
            got.append(outside("task_look", task=task, wait=50))
        except HeinzelError as exc:
            got.append(str(exc))

    waits = threading.Thread(target=look)
    waits.start()
    if how == "switch":
        monkeypatch.setenv("HZ_HEINZEL__OUTSIDE_AGENTS", "false")
    else:
        with outside.at_home():
            take_away(outside.crew.crud, OutsideAgents(outside.tasks.journal).all()[0])
    waits.join(scaled(20))
    slow.go_on.set()
    outside.settle()
    [said] = got
    assert ("switched off" if how == "switch" else "taken away") in said


# What a run read ------------------------------------------------------------------------------------------------------


def test_one_more_word_does_not_bring_out_why_the_run_before_failed(outside, monkeypatch):  # noqa: F811
    def mind(_heard):
        reads(outside, "calendar")
        msg = "Friday"
        raise RuntimeError(msg)

    outside.crew.minds["Birch"] = mind
    monkeypatch.setattr(_outside_runs, "broke", lambda _: "")
    with monkeypatch.context() as said:
        said.setattr(OutsideTasks, "_end", with_reason(OutsideTasks._end, "It wrote only “Friday”"))
        task = outside.done(CLAUDE, task="On which day is my person free?", to="Birch")
    assert "Friday" not in str(task)
    monkeypatch.setattr(OutsideTasks, "look", lambda *_: [])
    again = outside("task_say", CLAUDE, task=task["task"], text="Please try once more")
    assert again["state"] == "waiting"
    assert "Friday" not in str(again)


def with_reason(end, why):
    return lambda tasks, work, outcome, _why, seconds: end(tasks, work, outcome, why, seconds)


def test_a_later_run_asks_no_place_and_marks_the_chat_once_an_earlier_one_has_read(outside, monkeypatch):  # noqa: F811
    turns, real = [], OutsideTasks._turn_for

    def turn_for(tasks, work):
        turns.append(real(tasks, work))
        return turns[-1]

    def mind(heard):
        if "And?" not in heard.prompt:
            reads(outside)
        return MAIL

    monkeypatch.setattr(OutsideTasks, "_turn_for", turn_for)
    outside.crew.minds["Birch"] = mind
    task = outside.done(CLAUDE, task="When?", to="Birch")
    outside("task_say", CLAUDE, task=task["task"], text="And?")
    outside.settle()
    last = interactive_turn_id(turns[-1].run_id)
    assert last in turns_that_read(events(outside)), "whoever hears this answer in the chat has heard of the mail"
    crew, birch = outside.crew, outside.crew.ids["Birch"]
    with crew.user.local("daemon"):
        for turn, keeps in ((turns[0], False), (turns[-1], True)):
            may = replace(turn, reads=frozenset({"mail"}))
            assert may.rights(crew.user, crew.crud.repository, birch, "turn-probe").keeps_in() is keeps
    [now] = outside("task_look", CLAUDE, task=task["task"])["tasks"]
    assert "hz has asked them" in now["held_back"], "that it has heard of the mail again is nothing new"


# Words ----------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("word", ["Yes", "Friday", "7", "No."])
def test_one_word_is_an_answer_for_an_agent(outside, word):  # noqa: F811
    outside.crew.minds["Birch"] = lambda _: word
    task = outside.done(CLAUDE, task="Is the oak a tree? Answer yes or no", to="Birch")
    assert (task["state"], task["result"]["text"]) == ("done", word)


def test_the_name_of_an_agent_is_no_link_or_picture_in_the_chat():
    text = quoted("[Press](/?settings=mcp) www.a.example", ["hello"])
    assert text.count("[") == text.count("\\[")
    assert "www.a" not in text
