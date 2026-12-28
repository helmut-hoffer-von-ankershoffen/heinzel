"""The commands among the steps of an answer: how many, which went wrong, and their output while it grows (ADR 0252).

Each test has a throwaway hz with a home of its own and a real fence, as in heinzel_command_test.py.
"""

import os
import signal
import threading
import time

import pytest

from heinzel.modules.heinzel._command_ending import cut_off, keeper_of
from heinzel.modules.heinzel._done_calls import Calls
from heinzel.modules.heinzel._done_work import Works
from heinzel.modules.heinzel._step_ends import commands_as
from heinzel.modules.heinzel._turn_progress import Titles
from heinzel.modules.heinzel._turn_stop import ask_to_stop
from heinzel.testing import scaled
from tests.unit.modules.heinzel_command_test import (
    SOON,
    hands_on,  # noqa: F401 - a fixture
    ids,
    one,
    pip,  # noqa: F401 - a fixture
)
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "hands_on"), on_a_mac]


def group(pip):  # noqa: F811
    """The one group of steps of the last answer: its counts by kind, and how many of its steps failed."""
    with pip.user.local("web-session"):
        messages = pip.crud.snapshot(pip.session).messages
    [piece] = messages[-1].did.pieces
    return {each.kind: each.count for each in piece.steps}, piece.failed


def opened(pip, command):  # noqa: F811
    """What the page reads of a command, each time anew."""
    return Works(pip.crud, pip.session, pip.kernel.settings.state_dir, pip.commands).opened(command)


def test_a_call_with_a_command_that_failed_says_so_and_counts_each_of_them(pip):  # noqa: F811
    pip.run(one("echo rain"), one("exit 3"))
    assert group(pip) == ({"command": 2}, 1)
    pip.run(one("echo sun"))
    assert group(pip) == ({"command": 1}, 0)


def test_a_command_that_waits_for_a_yes_is_a_question_and_not_a_failure(pip):  # noqa: F811
    (pip.files / "page.txt").write_text("from the web")
    pip.run(one("echo x > page.txt", network=True))  # from now on the network waits on a card
    assert "stands on a card" in pip.run(one("echo larch", "Look up the tree", network=True))
    assert group(pip) == ({"question": 1}, 0)
    assert "stands on a card" in pip.run(one("echo larch", "Look it up", network=True), one("exit 3"))
    assert group(pip) == ({"command": 2}, 1), "one waits, and the other went wrong"


def test_what_a_command_prints_can_be_read_while_it_prints_it(pip):  # noqa: F811
    [command] = ids(pip.run(one("echo first; sleep 60", "Count the words", background=True)))
    with pip.user.local("web-session"):
        until = time.monotonic() + SOON
        while not (seen := opened(pip, command)).text and time.monotonic() < until:
            time.sleep(scaled(0.05))
        assert (seen.name, seen.running, seen.text.strip()) == ("Count the words", True, "first")
        pip.commands.stop(command)
        assert not opened(pip, command).running


# How a call ended -----------------------------------------------------------------------------------------------------


def call_of(pip):  # noqa: F811
    """The newest call that ran commands, as the page gets it."""
    works = Works(pip.crud, pip.session, pip.kernel.settings.state_dir, pip.commands)
    page = Calls(pip.crud, pip.session, Titles(None), commands_as(works.commands)).page()
    return next(call for answer in page.answers for call in reversed(answer.calls) if call.tool == "run")


def stopped_in(pip) -> int:  # noqa: F811
    return pip.crud.snapshot(pip.session).messages[-1].did.pieces[-1].stopped


def later(press) -> threading.Thread:
    """Does it on another thread, as soon as a command runs."""
    presses = threading.Thread(target=press)
    presses.start()
    return presses


@pytest.fixture
def at_work(pip):  # noqa: F811
    """Waits for the first command that runs, and gives its number."""

    def first() -> str:
        until = time.monotonic() + SOON
        while time.monotonic() < until:
            if running := [each.about.id for each in pip.commands.all() if each.ended is None]:
                return running[0]
            time.sleep(scaled(0.05))
        pytest.fail("no command runs")

    return first


def test_a_command_that_its_person_stopped_did_not_work_to_its_end(pip, at_work):  # noqa: F811
    def from_the_list() -> None:
        with pip.user.local("web-session"):
            pip.commands.stop(at_work())

    presses = later(from_the_list)
    pip.run(one("sleep 60"))
    presses.join()
    with pip.user.local("web-session"):
        call = call_of(pip)
        assert (call.status, call.by_you, call.commands_failed) == ("stopped", True, 0)
        assert [(each.state, each.by_you) for each in call.went] == [("stopped", True)]
        assert (group(pip), stopped_in(pip)) == (({"command": 1}, 0), 1)


def test_a_command_that_is_stopped_as_it_begins_is_not_said_to_go_on(pip, at_work):  # noqa: F811
    """Its keeper was gone before it could write the end down; who stopped it does so a moment later."""

    def as_it_begins() -> None:
        with pip.user.local("web-session"):
            place = pip.commands._mine / at_work()
            os.kill(keeper_of(place), signal.SIGKILL)
            time.sleep(scaled(0.3))
            cut_off(place, "stopped")

    presses = later(as_it_begins)
    said = pip.run(one("sleep 60"))
    presses.join()
    assert "runs in the background" not in said
    assert "was stopped" in said
    with pip.user.local("web-session"):
        assert (call_of(pip).status, stopped_in(pip)) == ("stopped", 1)


def test_a_command_that_ended_with_the_stop_of_the_answer_says_so_too(pip, at_work):  # noqa: F811
    def stop_the_answer() -> None:
        with pip.user.local("web-session"):
            at_work()
            ask_to_stop(pip.crud.repository, pip.session, "turn-1", "web-session")

    presses = later(stop_the_answer)
    pip.says("Wait", calls=[("run", {"commands": [one("echo rain"), one("sleep 60")]})])
    presses.join()
    with pip.user.local("web-session"):
        call = call_of(pip)
        assert (call.status, call.by_you) == ("stopped", True)
        assert [each.by_you for each in call.went] == [False, True], "the first had worked"


def test_a_command_that_its_heinzel_stopped_was_not_stopped_by_its_person(pip):  # noqa: F811
    pip.run(one("sleep 60", background=True))
    pip.look(do="stop")
    with pip.user.local("web-session"):
        call = call_of(pip)
        assert (call.status, call.by_you, [each.by_you for each in call.went]) == ("stopped", False, [False])


def test_a_call_whose_only_command_failed_did_not_work(pip):  # noqa: F811
    pip.run(one("exit 3"))
    with pip.user.local("web-session"):
        call = call_of(pip)
        assert (call.status, call.commands_failed) == ("failed", 1)
        assert [(each.state, each.how, each.code) for each in call.went] == [("failed", "ended", 3)]


def test_the_commands_of_a_call_stand_in_the_order_in_which_they_began(pip):  # noqa: F811
    pip.run(one("echo rain", "First"), one("exit 3", "Second"), one("echo sun", "Third"))
    with pip.user.local("web-session"):
        call = call_of(pip)
        assert [opened(pip, each).name for each in call.commands] == ["First", "Second", "Third"]
        assert [each.state for each in call.went] == ["done", "failed", "done"]
        assert (call.status, call.commands_failed, call.not_begun) == ("failed", 1, 0)


def test_one_that_never_began_is_not_counted_as_run(pip):  # noqa: F811
    pip.run(one("echo rain"), one("echo sun", folder="/nowhere/at/all"))
    with pip.user.local("web-session"):
        call = call_of(pip)
        assert (len(call.commands), call.not_begun, call.commands_failed) == (1, 1, 1)
        assert group(pip) == ({"command": 1}, 1)


def test_a_command_beside_the_answer_runs_until_it_ends_itself(pip):  # noqa: F811
    go = pip.files / "go"
    [command] = ids(pip.run(one("until [ -e go ]; do sleep 0.05; done; exit 4", background=True)))
    with pip.user.local("web-session"):
        call = call_of(pip)
        assert (call.status, call.seconds) == ("running", None)
        assert call.waited is not None
    go.write_text("")
    pip.ended(command)
    with pip.user.local("web-session"):
        call = call_of(pip)
        assert (call.status, call.went[0].code) == ("failed", 4)
        assert call.seconds > call.waited
