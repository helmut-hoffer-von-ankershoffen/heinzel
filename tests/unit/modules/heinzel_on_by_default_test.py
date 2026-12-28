"""Files and commands of a Heinzel are on in an hz nobody has set up, and stay off once switched off (ADR 0115).

Nothing is stood in for but the AI: the switches are read from the files of a throwaway home, and the fence is real.
"""

import os
from pathlib import Path

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel._command_tools import HandTools
from tests.unit.modules.heinzel_command_test import one
from tests.unit.modules.heinzel_made_files_test import Work
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits"), on_a_mac]

HANDS = {"run", "processes"}


@pytest.fixture
def pip(make_kernel) -> Work:
    kernel = make_kernel(builtins=True)
    return Work(kernel, kernel.resolve(CurrentUser))


def offered(pip: Work) -> frozenset[str]:
    with pip.user.local("web-session"):
        return HandTools(pip.crud, pip.session, pip.kernel).names


def person_says(text: str) -> None:
    own = Path(os.environ["HZ_CONFIG_HOME"]) / "config.toml"
    own.parent.mkdir(parents=True, exist_ok=True)
    own.write_text(f"[hz]\n{text}\n")


def test_a_new_hz_takes_files_and_runs_commands_and_nobody_switched_anything_on(pip):
    said = pip.through("adding")
    assert (said.pictures, said.folders) == (True, True)
    assert offered(pip) >= HANDS
    assert "\nlarch\n" in pip.run(one("echo larch"))
    assert pip.commands.online()


@pytest.mark.parametrize("named", ["", 'features = ["heinzel_hands", "heinzel_things"]\n'])
def test_what_its_person_switched_off_stays_off_whatever_a_project_or_an_old_preview_says(
    pip, monkeypatch, tmp_path, named
):
    project = tmp_path / "project"
    project.mkdir()
    (project / "hz.toml").write_text("[hz]\nheinzel_hands = true\nheinzel_things = true\n")
    monkeypatch.chdir(project)
    person_says(f"{named}heinzel_hands = false\nheinzel_things = false")
    assert not offered(pip) & HANDS
    said = pip.through("adding")
    assert (said.pictures, said.folders) == (False, False)
    assert "Settings, Heinzels" in said.pictures_why
    with pytest.raises(HeinzelError):
        pip.through("run-command", name="Try", command="true")


def test_the_web_of_commands_goes_off_by_itself(pip):
    person_says("heinzel_hands_network = false")
    assert offered(pip) >= HANDS
    assert "Commands have no network here" in pip.run(one("true", network=True))
