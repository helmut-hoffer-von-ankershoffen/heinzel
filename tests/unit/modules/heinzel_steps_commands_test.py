"""The commands among the steps of an answer: how many, which went wrong, and their output while it grows (ADR 0252).

Each test has a throwaway hz with a home of its own and a real fence, as in heinzel_command_test.py.
"""

import time

import pytest

from heinzel.modules.heinzel._done_work import Works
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
