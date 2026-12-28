"""A command reads the skills as they were when it began, and none that came later (ADR 0224, 0237)."""

import time

import pytest

from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._skill_shelf import SkillShelf
from heinzel.testing import scaled
from tests.unit.modules.heinzel_command_beside_test import wait_for
from tests.unit.modules.heinzel_command_test import (
    hands_on,  # noqa: F401 - a fixture
    ids,
    one,
    pip,  # noqa: F401 - a fixture
    woken,  # noqa: F401 - a fixture
)
from tests.unit.modules.heinzel_skill_tools_test import ABOUT, STEPS, _brought_in
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "hands_on"), on_a_mac]


@pytest.mark.parametrize("network", [True, False])
def test_what_is_brought_in_or_changed_while_a_command_runs_never_reaches_it(pip, woken, network):  # noqa: F811
    with pip.user.local("web-session"):
        shelf = SkillShelf(pip.kernel)
        known = shelf.make(NoteBy(), "water-the-plants", ABOUT, STEPS)
    look = 'ls "$SKILLS"; cat "$SKILLS"/*/SKILL.md; cat "$SKILLS/greet/SKILL.md"'
    line = f"touch began.txt; echo x > began.txt; until [ -e go.txt ]; do sleep 0.1; done; ({look}) > seen.txt 2>&1"
    [command] = ids(pip.run(one(line, network=network, background=True)))
    wait_for(pip.files / "began.txt")
    with pip.user.local("web-session"):
        _brought_in(shelf)
        shelf.change(NoteBy(), known, body="Rain does it.")
        shelf.lay_out()  # as for the person's own AI
    (pip.files / "go.txt").touch()
    pip.ended(command)
    seen = (pip.files / "seen.txt").read_text()
    assert seen.startswith("water-the-plants\n")
    assert "Water what is dry" in seen
    assert "Rain does it" not in seen
    assert "Say hello" not in seen
    until = time.monotonic() + scaled(15)
    while (pip.commands._mine / command / "home").exists():  # its copy goes with it, after its end is written
        assert time.monotonic() < until
        time.sleep(scaled(0.05))


def test_a_skill_of_others_is_there_for_a_command_that_asks_for_marked_things(pip):  # noqa: F811
    with pip.user.local("web-session"):
        _brought_in(SkillShelf(pip.kernel))
    look = one('cat "$SKILLS/greet/SKILL.md"')
    closed, asked = pip.runs(look, look | {"marked": True})
    assert "Say hello" not in closed
    assert "Say hello" in asked
