"""What stands fixed for a job, and the profile of its person, when the job works in a folder (ADR 0194, 0218, 0224)."""

import pytest

from heinzel.modules.heinzel import _job_runs
from heinzel.modules.heinzel._change_models import THE_PERSON
from heinzel.modules.heinzel._command_beside import about_in
from heinzel.modules.heinzel._command_ending import FOLDER as COMMANDS
from heinzel.modules.heinzel._job_asks_first import NAME
from heinzel.modules.heinzel._job_setup import FixedWord, JobSetup
from heinzel.testing import scaled
from tests.unit.modules.heinzel_job_folder_runs_test import garden, one
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

__all__ = ["garden"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits"), pytest.mark.timeout(scaled(120)), on_a_mac]


def asks(command: str) -> dict[str, JobSetup]:
    return {"setup": JobSetup(ask_first=command)}


def abouts(garden) -> dict:
    places = (garden.state / COMMANDS / garden.session).glob("c-*")
    return {about.name: about for about in map(about_in, places)}


def test_the_fixed_words_reach_every_command_there_and_hzs_own_win(garden):
    words = [FixedWord(name="BED", value="beans"), FixedWord(name="FOLDER", value="/nowhere")]
    garden.garden(setup=JobSetup(fixed=words))
    garden.go(one('echo "first $BED in $FOLDER"'), one('echo "second $BED"'))
    assert f"first beans in {garden.folder}" in garden.answers[0]
    assert "second beans" in garden.answers[1]


def test_the_command_asked_first_runs_in_the_folder_without_a_network(garden):
    garden.garden(**asks("cp beds.txt asked.txt; exit 3"))
    run = garden.go(one("echo never > never.txt"))
    assert (run.outcome, run.reason) == (
        "skipped",
        "It was left out: the command that is asked first said no.",
    )
    assert sorted(each.name for each in garden.folder.iterdir()) == ["asked.txt", "beds.txt"]
    asked = abouts(garden)[NAME]
    assert (asked.given, asked.alone, asked.network) == (str(garden.folder), True, False)
    assert garden.prompts == [], "no AI was asked"
    assert not garden.told, "nothing worked there, so the notice of the first run is still to come"


def test_after_its_yes_the_run_goes_on_as_ever(garden):
    garden.garden(**asks("test -f beds.txt"))
    assert garden.go(one("echo peas > new.txt")).outcome == "done"
    assert (garden.folder / "new.txt").read_text() == "peas\n"
    assert abouts(garden)["Try"].network
    assert len(garden.told) == 1


def test_in_a_rehearsal_it_is_asked_in_the_copy(garden):
    garden.garden(rehearsal=True, **asks("test -f beds.txt && touch asked.txt"))
    assert garden.go(one("ls")).outcome == "done"
    assert "asked.txt" in garden.answers[0]
    assert [each.name for each in garden.folder.iterdir()] == ["beds.txt"]


def test_another_command_to_ask_is_a_new_order_and_is_told(garden):
    garden.garden(**asks("true"))
    garden.go()
    garden.go()
    assert len(garden.told) == 1
    with garden.user.local("web-session"):
        garden.journal.update(garden.session, "garden", asks("test -f beds.txt"), THE_PERSON)
    garden.go()
    assert len(garden.told) == 2


def test_the_profile_stays_out_of_a_run_that_can_send_anything_anywhere(garden, monkeypatch):
    monkeypatch.setattr(_job_runs, "profile_line", lambda _kernel: "They are allergic to nuts.")
    garden.garden()
    garden.go(one("true"))
    assert "Put the beds in order." in garden.prompts[0]
    assert not any("allergic" in each for each in garden.prompts)
