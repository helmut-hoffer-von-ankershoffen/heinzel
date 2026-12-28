"""An agent with only a shell gives a task and waits for it with one command (ADR 0247).

Everything in here is made up.
"""

import tempfile
from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _outside_shell
from heinzel.modules.heinzel._outside_shell import TIME_OVER, code_of, render_task, wait_for
from heinzel.services.session._outside_crew import NoAnswerError, ask, open_line
from heinzel.services.session._outside_tasks import Task
from tests.unit.modules.heinzel_outside_test import outside  # noqa: F401 - the fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

NAME = "Claude on larch"


@pytest.fixture
def folder(outside, monkeypatch):  # noqa: F811
    """Where the hz of this crew answers."""
    monkeypatch.setattr(_outside_shell, "AGAIN", 0.02)
    monkeypatch.setattr(_outside_shell, "PAUSE", 0.02)
    with tempfile.TemporaryDirectory() as short:  # the path of a socket may be only about 100 letters long
        line = open_line(Path(short).resolve(), outside.agents)
        yield Path(short).resolve()
        line.close()


def given(folder, **words):
    return ask(folder, NAME, "task_give", {"to": "Birch", **words})["task"]


def test_it_ends_when_the_task_is_done(folder):
    task = wait_for(folder, NAME, given(folder, task="Which tree is the oldest?"), 60)
    assert (task.state, code_of(task)) == ("done", 0)
    assert "The oak is the oldest tree here." in str(render_task(task))


def test_it_ends_when_the_task_asks_something(outside, folder):  # noqa: F811
    outside.crew.minds["Birch"] = lambda _: "There are two.\n\nQuestion: Which one?"
    task = wait_for(folder, NAME, given(folder, task="How old is the tree?"), 60)
    assert (task.question, code_of(task)) == ("Which one?", 2)


def test_it_ends_with_its_time_and_says_that_the_task_goes_on(outside, folder, monkeypatch):  # noqa: F811
    monkeypatch.setattr(outside.tasks, "look", lambda _: [])
    task = wait_for(folder, NAME, given(folder, task="Count"), 0.1)
    assert (task.state, code_of(task)) == ("waiting", TIME_OVER)


def test_it_goes_on_over_a_restart_of_hz_and_not_for_ever(folder, monkeypatch):
    key, real, calls = given(folder, task="Which tree is the oldest?"), ask, []

    def restarts(*words):
        calls.append(words)
        if len(calls) < 3:
            msg = "hz did not answer"
            raise NoAnswerError(msg)
        return real(*words)

    monkeypatch.setattr(_outside_shell, "ask", restarts)
    assert wait_for(folder, NAME, key, 60).state == "done"
    calls.clear()
    monkeypatch.setattr(_outside_shell, "GONE", -1.0)
    with pytest.raises(NoAnswerError):
        wait_for(folder, NAME, key, 60)


def test_a_refusal_ends_it_at_once(folder):
    with pytest.raises(HeinzelError, match="no task with this id"):
        wait_for(folder, NAME, "task-" + "0" * 32, 60)


@pytest.mark.parametrize("state", ["failed", "declined", "stopped"])
def test_what_was_not_done_is_no_success(state):
    said = {"task": "t", "to": "Birch", "asked": "Count", "given_at": "2026-12-28T12:00:00Z"}
    assert code_of(Task.model_validate({**said, "state": state, "changed_at": "2026-12-28T12:00:00Z"})) == 1
