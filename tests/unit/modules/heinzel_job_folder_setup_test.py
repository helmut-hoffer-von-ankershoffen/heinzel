"""What stands fixed for a job, and the profile of its person, when the job works in a folder (ADR 0194, 0218, 0224)."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from heinzel.modules.heinzel import _chat_parts, _job_runs
from heinzel.modules.heinzel._change_models import THE_PERSON
from heinzel.modules.heinzel._command_beside import about_in
from heinzel.modules.heinzel._command_ending import FOLDER as COMMANDS
from heinzel.modules.heinzel._folder_commands import FolderCommands
from heinzel.modules.heinzel._heinzel_delete import HeinzelDeletion
from heinzel.modules.heinzel._job_asks_first import NAME
from heinzel.modules.heinzel._job_left import going
from heinzel.modules.heinzel._job_records import PAUSED
from heinzel.modules.heinzel._job_setup import FixedWord, JobSetup
from heinzel.testing import scaled
from tests.unit.modules.heinzel_job_folder_runs_test import SOON, garden, gone, in_a_moment, one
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
    assert len(garden.told) == 1, "it worked there, so its person heard of the folder"


@pytest.mark.parametrize("tell", ["never", "needs-you", "every-time"])
def test_the_person_hears_of_the_folder_before_the_command_asked_first_works_there(garden, monkeypatch, tell):
    seen, starts = [], FolderCommands.start

    def start(self, *asked):
        seen.append(len(garden.told))
        return starts(self, *asked)

    monkeypatch.setattr(FolderCommands, "start", start)
    garden.garden(tell=tell, **asks("rm -f beds.txt; exit 1"))
    assert [garden.go().outcome for _ in range(2)] == ["skipped", "skipped"]
    assert seen == [1, 1], "before the first one, and once for the same order"
    [(_title, body)] = garden.told.values()
    assert "Order the beds" in body


@pytest.mark.parametrize("end", ["exit 1", "sleep 30"])
def test_where_no_notice_goes_out_the_chat_says_it_of_a_run_without_a_report(garden, monkeypatch, end):
    monkeypatch.setattr(garden.notices, "emit_once", lambda *_args, **_more: False)
    garden.garden(**asks(end))
    garden.begin()
    if end != "exit 1":
        in_a_moment(lambda: press_stop(garden, []))
    run = garden.carry_out()
    assert "New here: this Heinzel works by itself in " in run.reason
    assert "New here: this Heinzel works by itself in " in garden.messages()[-1][1]


def press_stop(garden, said: list) -> None:
    """What the page does with a press on Stop."""
    with garden.user.local("web-session"):
        said.append(garden.chat.stop(garden.session, garden.handed[-1][1]))


def take_back(garden, _said: list) -> None:
    with garden.user.local("web-session"):
        garden.journal.take_access(garden.session)


def pause(garden, _said: list) -> None:
    with garden.user.local("web-session"):
        garden.journal.change(garden.session, "garden", PAUSED)


@pytest.mark.parametrize(
    ("does", "why"),
    [
        (press_stop, "You stopped it before the Heinzel began"),
        (take_back, "You took back what this Heinzel may use while it ran"),
        (pause, "This job is paused"),
    ],
)
def test_what_ends_a_run_ends_the_command_asked_first_and_no_turn_begins(garden, does, why):
    # Delay the PID to exercise cancellation on a slow command launch.
    garden.garden(tell="every-time", **asks("sleep 1; echo $$ > pid; sleep 40; touch late"))
    garden.steps, said = [one("touch worked")], []
    garden.begin()
    pid_file = garden.folder / "pid"
    pid = ""
    began = time.monotonic()
    with ThreadPoolExecutor(max_workers=1) as worker:
        running = worker.submit(garden.carry_out)
        while not running.done() and time.monotonic() - began < SOON:
            if pid_file.is_file() and (pid := pid_file.read_text().strip()):
                break
            time.sleep(scaled(0.01))
        does(garden, said)
        run = running.result()
    assert pid, "the setup command must publish its PID before cancellation"
    assert time.monotonic() - began < SOON
    assert (run.outcome, run.reason) == ("failed", why)
    assert gone(pid)
    assert sorted(each.name for each in garden.folder.iterdir()) == ["beds.txt", "pid"]
    assert garden.prompts == [], "no AI was asked"
    assert garden.messages()[-1][1] == f"This run did not get done: {why}."
    if does is press_stop:
        assert [each.stopping for each in said] == [True]
        assert garden.notices.sent == [], "who pressed Stop needs no notice of it"


def test_deleting_the_heinzel_for_good_ends_the_command_asked_first_before_anything_goes(garden):
    garden.garden(**asks("echo $$ > pid; sleep 40; touch late"))
    garden.begin()
    runs = []
    ran = threading.Thread(target=lambda: runs.append(garden.carry_out()))
    ran.start()
    deletion = HeinzelDeletion(garden.crud, None, None, garden.kernel)
    try:
        until = time.monotonic() + SOON
        while not (garden.folder / "pid").exists() and time.monotonic() < until:
            time.sleep(scaled(0.05))
        assert going(garden.state, garden.session) == [garden.handed[-1][1]]
        assert "has just begun" in _chat_parts.HOLDS[1](deletion, garden.session)
        with deletion._silent(garden.session):
            assert going(garden.state, garden.session) == []
            assert gone((garden.folder / "pid").read_text())
    finally:
        ran.join()
    assert [each.reason for each in runs] == ["You stopped it before the Heinzel began"]
    assert garden.prompts == [], "no AI was asked"
    assert sorted(each.name for each in garden.folder.iterdir()) == ["beds.txt", "pid"]


def test_a_stop_before_its_process_began_ends_the_run(garden):
    garden.garden()
    garden.steps, said = [one("touch worked")], []
    garden.begin()
    press_stop(garden, said)
    run = garden.carry_out()
    assert (said[0].stopping, said[0].answer) == (True, None)
    assert (run.outcome, run.reason) == ("failed", "You stopped it before the Heinzel began")
    assert not garden.told, "nothing worked there"
    assert [each.name for each in garden.folder.iterdir()] == ["beds.txt"]


def test_a_stop_while_it_waits_for_its_turn_ends_the_run(garden):
    garden.garden(**asks("true"))
    garden.steps, said = [one("touch worked")], []
    garden.begin()
    with garden.crud.repository.main_writer(garden.session):  # the Heinzel answers its person
        timer = threading.Timer(2.0, press_stop, (garden, said))
        timer.start()
        run = garden.carry_out()
        timer.join()
    assert (run.outcome, run.reason) == ("failed", "You stopped it before the Heinzel began")
    assert not (garden.folder / "worked").exists()


def test_a_stop_after_the_run_stops_nothing(garden):
    garden.garden(**asks("exit 1"))
    garden.go()
    garden.go()  # the same reason once more, so this one has no line in the chat
    said = []
    press_stop(garden, said)
    assert said[0].stopping is False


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
