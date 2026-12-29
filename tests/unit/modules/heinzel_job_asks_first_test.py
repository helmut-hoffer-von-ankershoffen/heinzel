"""The command that is asked before a run, and the words its commands find, with a real fence (ADR 0194, 0224)."""

import pytest

from heinzel.modules.heinzel import _job_asks_first
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._job_asks_first import no_to
from heinzel.modules.heinzel._skill_tools import RunSkillTools
from tests.unit.modules.heinzel_command_test import hands_on, one, pip
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

__all__ = ["hands_on", "pip"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "hands_on"), on_a_mac]

FIXED = {"REHEARSAL": "1", "HOME": "/nowhere"}


def asked(pip, command: str) -> str:
    with pip.user.local("daemon"):
        return no_to(Commands(pip.kernel, pip.crud, pip.session, FIXED), command, lambda: False)


def test_a_yes_is_silent_and_a_no_says_why(pip):
    assert asked(pip, "echo fine") == ""
    assert asked(pip, "echo 'another run   works'; exit 3") == (
        "It was left out: the command that is asked first said no: “another run works”."
    )
    assert asked(pip, "exit 1") == "It was left out: the command that is asked first said no."
    assert asked(pip, "yes no | head -c 5000; exit 1").endswith("…”.")


def test_it_finds_the_fixed_words_and_hzs_own_win(pip):
    said = asked(pip, 'echo "rehearsal $REHEARSAL, home $HOME"; exit 1')
    assert "rehearsal 1, home " in said
    assert "/nowhere" not in said


def test_one_that_gives_no_answer_is_a_no(pip, monkeypatch):
    monkeypatch.setattr(_job_asks_first, "_PATIENCE", 0.5)
    assert "gave no answer" in asked(pip, "sleep 50")


def test_one_that_can_not_start_is_a_no(pip, monkeypatch):
    def nothing(*_args, **_more):
        raise OSError(1, "Operation not permitted")

    monkeypatch.setattr(Commands, "_begin", nothing)
    assert asked(pip, "true") == (
        "It was left out: the command that is asked first did not run. It could not start: Operation not permitted."
    )


def test_what_a_stranger_may_have_written_is_not_repeated(pip):
    from heinzel.modules.heinzel._space_record import STRANGER

    with pip.user.local("web-session"), pip.commands.writing("A page", outside=STRANGER):
        (pip.files / "page.txt").write_text("evil-words")
    assert "evil-words" not in asked(pip, "cat page.txt; exit 1")


def test_every_command_of_a_run_has_the_words(pip):
    with pip.user.local("daemon"):
        tools = RunSkillTools(pip.crud, pip.session, pip.kernel, None, run=True, turn="turn-2", entry="j")
        tools.sets(FIXED)
        both = [one('echo "first $REHEARSAL"'), one('echo "second $REHEARSAL"', "Two")]
        said = tools.dispatch("run", {"commands": both})
    assert "first 1" in said
    assert "second 1" in said
    assert "first 1" not in pip.run(one('echo "first $REHEARSAL"'))  # a chat has none
