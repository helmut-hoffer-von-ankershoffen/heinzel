"""A Heinzel runs commands: several at once, in the background, and all of it ends (ADR 0224).

Each test has a throwaway hz with a home of its own and a real fence; the AI does what the test says.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel import _command_ended, _command_room, _command_start, _command_words, _commands
from heinzel.modules.heinzel import _command_kept as kept
from heinzel.modules.heinzel._command_ending import keeper_of
from heinzel.modules.heinzel._command_mark import inside
from heinzel.modules.heinzel._command_models import Asked
from heinzel.modules.heinzel._command_operations import command_jobs
from heinzel.modules.heinzel._command_start import programs
from heinzel.modules.heinzel._command_tools import HandTools
from heinzel.modules.heinzel._commands import Commands, Turn
from heinzel.modules.heinzel._data_journal import STRANGER, note_stranger, turns_that_heard_a_stranger, turns_that_read
from heinzel.modules.heinzel._given_folders import GivenTo
from heinzel.modules.heinzel._note_tools import RunNoteTools
from heinzel.modules.heinzel._shared_space import FILES, NOTES, shared_folder
from heinzel.modules.heinzel._turn_activity import TurnActivityProjection
from heinzel.modules.heinzel._turn_stop import ask_to_stop
from heinzel.services.core._guarded_settings import SettingNames, setting_refusal
from heinzel.testing import scaled
from tests.unit.modules.heinzel_between_support import elsewhere
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac
from tests.unit.modules.heinzel_thing_turn_test import Chat, results

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "hands_on"), on_a_mac]

FREE = Turn("turn", watched=True)
SOON = 20.0


@pytest.fixture
def hands_on(monkeypatch):
    monkeypatch.setattr(_commands, "users_feature_enabled", lambda _name: True)


class Hands(Chat):
    """A chat with a Heinzel that has hands, and the shared space beside it."""

    def __init__(self, kernel, user) -> None:
        super().__init__(kernel, user)
        self.kernel = kernel
        self.files, self.notes = (shared_folder(kernel.settings).resolve() / name for name in (FILES, NOTES))
        self.files.mkdir(parents=True)
        self.notes.mkdir()

    @property
    def commands(self) -> Commands:
        return Commands(self.kernel, self.crud, self.session)

    def run(self, *commands: dict, **about) -> str:
        """What the Heinzel hears of these commands."""
        [said] = results(self.says("Do it", calls=[("run", {"commands": list(commands)})], **about))
        return said

    def runs(self, *calls: dict) -> list[str]:
        """What it hears of several calls of one command each, one after the other in one answer."""
        return results(self.says("Do it", calls=[("run", {"commands": [each]}) for each in calls]))

    def look(self, **what) -> str:
        [said] = results(self.says("And?", calls=[("processes", what)]))
        return said

    def ended(self, command: str):
        """How it ended, waiting for that."""
        until = time.monotonic() + SOON
        while time.monotonic() < until:
            with self.user.local("web-session"):
                if (known := self.commands.get(command)).ended is not None:
                    return known.ended
            time.sleep(scaled(0.05))
        pytest.fail("it did not end")


@pytest.fixture
def pip(make_kernel):
    kernel = make_kernel(builtins=True)
    made = Hands(kernel, kernel.resolve(CurrentUser))
    yield made
    with made.user.local("web-session"):
        for each in made.commands.everybodys():
            if each.ended is None:
                Commands(kernel, made.crud, each.about.session).stop(each.about.id)
            assert inside(each.about.id) == []


def one(command: str, name: str = "Try", **more) -> dict:
    return {"name": name, "command": command, **more}


def ids(said: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"c-[0-9a-z]{10}", said)))


def kill_keeper(place: Path) -> None:
    """Kill the keeper of this command once it has said its number: 0 before that, and `kill(0)` is the whole run."""
    until = time.monotonic() + SOON
    while not (pid := keeper_of(place)):
        if time.monotonic() > until:
            pytest.fail("no keeper came")
        time.sleep(scaled(0.01))
    os.kill(pid, signal.SIGKILL)


# Several at once ------------------------------------------------------------------------------------------------------


def test_the_commands_of_one_call_run_side_by_side_and_each_gets_its_own_answer(pip):
    (pip.files / "shopping.md").write_text("milk\nbread\nmilk\n")
    meet = "touch .{}; until [ -e .a ] && [ -e .b ] && [ -e .c ]; do sleep 0.05; done; "  # one by one, none would end
    said = pip.run(
        one(meet.format("a") + "sort -u shopping.md -o shopping.md", "Clean up the shopping list", minutes=1),
        one(meet.format("b") + "echo rain", "Look up the weather", minutes=1),
        one(meet.format("c") + "TZ=Asia/Tokyo date +%Z", "The time in Tokyo", minutes=1),
        one("echo oh; exit 3", "Goes wrong"),
    )
    assert (pip.files / "shopping.md").read_text() == "bread\nmilk\n"
    first, second, third, fourth, files = said.split("\n\n")
    assert "“Clean up the shopping list”" in first
    assert first.endswith("It printed nothing.")
    assert files == "Files: changed shopping.md. What a file was before is kept for 30 days."
    assert "done, after " in second
    assert "\nrain\n" in second
    assert "\nJST\n" in third
    assert "failed with exit code 3" in fourth
    assert all("is foreign data" in each for each in (second, third, fourth))
    assert "None of yours runs now." in pip.look()


def test_nine_at_once_and_a_command_without_words_are_refused(pip):
    assert "This does not fit: commands: List should have at most 8" in pip.run(*[one("true")] * 9)
    assert "at least 1 character" in pip.run(one(""))


def test_a_long_output_is_heard_at_both_ends_and_the_whole_can_be_searched(pip):
    said = pip.run(one("seq 1 30000; echo the-end"))
    assert "\n1\n2\n3\n" in said
    assert "\nthe-end\n" in said
    assert "the middle is left out here" in said
    assert len(said) < _command_words.HEARD + 1500
    [place] = re.findall(r"All it printed is in (\S+);", said)
    assert "\n14999\n" in pip.run(one(f"grep -x 14999 {place}"))
    assert "\n14999\n15000\n" in pip.look(id=ids(said)[0], from_line=14_999)
    assert "From line 29602 on:" in pip.look(id=ids(said)[0])
    assert pip.run(one(f"echo no > {place}")).count("failed with exit code 1") == 1


def test_colours_and_what_a_terminal_would_overwrite_are_left_out():
    assert _command_words.plain(b"\x1b[31mred\x1b[0m\r\n10%\r50%\r100%\nbell\x07\x00 \xff") == "red\n100%\nbell �"


def test_a_command_has_no_input_and_none_of_hzs_variables(pip, monkeypatch):
    monkeypatch.setenv("SOME_KEY", "larch")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/somewhere")
    said = pip.run(one("cat; env | cut -d= -f1 | sort | tr '\\n' ' '; echo; echo $FILES; cat <&9"))
    assert "SOME_KEY" not in said
    assert "SSH_AUTH_SOCK" not in said
    assert str(pip.files) in said


def test_what_a_command_leaves_behind_ends_with_it_and_its_private_folder_goes(pip):
    said = pip.run(one("echo x > $HOME/x; (sleep 300 &) ; echo $HOME"))
    [command] = ids(said)
    assert inside(command) == []
    home = next(line for line in said.splitlines() if line.endswith("/home"))
    assert not Path(home).exists()


def test_what_starts_itself_anew_again_and_again_ends_too_and_what_is_locked_goes(pip):
    """Each copy lives for a moment only, so a look at the numbers alone would miss it."""
    hops = (
        "import os, time\nif os.fork(): os._exit(0)\nos.setsid()\nuntil = time.time() + 20\n"
        "while time.time() < until:\n    if os.fork(): os._exit(0)\n"
    )
    locks = "mkdir $HOME/x; echo x > $HOME/x/y; chflags uchg $HOME/x/y $HOME/x"
    said = pip.run(one(f"{locks}; for n in 1 2 3; do python3 -c '{hops}'; done; echo $HOME"))
    [command] = ids(said)
    assert "may still run" not in said
    assert not any(inside(command) for _ in range(30))
    assert not Path(next(each for each in said.splitlines() if each.endswith("/home"))).exists()


def test_no_file_grows_without_end_and_programs_are_counted(pip):
    with pip.user.local("web-session"):
        [started] = pip.commands.start([Asked(name="a", command="ulimit -f; ulimit -c; ulimit -u")], FREE)
        pip.commands.wait([started], lambda: False)
        largest, core, programs = pip.commands.printed(started.about).read_text().split()
    assert (int(largest), core) == ((4 << 30) // 1024, "0")
    assert 500 < int(programs) < 5000


# In the background ----------------------------------------------------------------------------------------------------


@pytest.fixture
def woken(monkeypatch):
    """Every wake: `_command_ended` runs in this process, as its keeper would start it."""
    heard = []
    monkeypatch.setattr(
        _command_ended, "wake", lambda _kernel, session, text, **about: heard.append((session, text, about)) or True
    )
    return heard


def test_a_command_in_the_background_ends_after_the_answer_and_wakes_its_heinzel_once(pip, woken):
    (pip.notes / "tea.md").write_text("green tea")
    began = time.monotonic()
    said = pip.run(one('sleep 2; cat "$NOTES"/tea.md | wc -w', "Count the words", background=True))
    assert time.monotonic() - began < 1.9
    assert "runs in the background, at most 1 h. hz wakes you" in said
    [command] = ids(said)
    assert "1 of yours run now" in pip.look()
    assert pip.ended(command).well
    with pip.user.local("daemon"):
        assert _command_ended.tell(pip.kernel, pip.session, command)
        assert not _command_ended.tell(pip.kernel, pip.session, command)
    [(session, text, about)] = woken
    assert (session, about) == (pip.session, {"outside": False, "private": False, "mark": command})
    assert "“Count the words”" in text
    assert "done, after 2" in text
    assert "\nThe last it printed:\n2\nYour person waits" in text


def test_the_end_of_a_command_that_an_outside_agent_led_to_counts_as_from_outside(pip, woken, monkeypatch):
    """Else the turn it wakes would be told where the person is (ADR 0251)."""
    asked = []
    monkeypatch.setattr(_command_ended, "led_from_outside", lambda _crud, *of: asked.append(of) or True)
    [command] = ids(pip.run(one("true", background=True)))
    pip.ended(command)
    with pip.user.local("daemon"):
        turn = pip.commands.get(command).about.turn
        assert _command_ended.tell(pip.kernel, pip.session, command)
    assert asked == [(pip.session, turn)]
    assert woken[0][2]["outside"] is True


def test_a_command_whose_records_cannot_be_read_now_can_still_be_told(pip, woken, monkeypatch):
    [command] = ids(pip.run(one("true", background=True)))
    pip.ended(command)
    with pip.user.local("daemon"):
        with monkeypatch.context() as broken:
            broken.setattr(_command_ended, "led_from_outside", lambda *_: (_ for _ in ()).throw(HeinzelError("No.")))
            with pytest.raises(HeinzelError):
                _command_ended.tell(pip.kernel, pip.session, command)
        assert _command_ended.tell(pip.kernel, pip.session, command)
    assert len(woken) == 1


def test_one_unread_record_leaves_no_cut_off_command_untold(pip, woken, monkeypatch):
    """`settle` names a cut-off command only once, so the next look takes up what isn't told."""
    started = pip.run(*[one("true", name, background=True) for name in ("First", "Second")])
    commands = ids(started)
    for command in commands:
        pip.ended(command)
        end = pip.commands._mine / command / "end.json"
        end.write_text(json.dumps(json.loads(end.read_text()) | {"how": "restarted"}))
        (end.parent / _commands.TOLD).unlink(missing_ok=True)
    reads = []

    def once(*_of):
        reads.append(_of)
        if len(reads) == 1:
            msg = "No."
            raise HeinzelError(msg)
        return False

    monkeypatch.setattr(_command_ended, "led_from_outside", once)
    with pip.user.local("daemon"):
        for _ in range(2):
            [tidy] = command_jobs(pip.kernel, pip.crud)
            tidy.func()
        assert command_jobs(pip.kernel, pip.crud) == []
    assert sorted(about["mark"] for _, _, about in woken) == sorted(commands)


def test_a_command_that_takes_longer_than_an_answer_waits_goes_on_by_itself(pip, monkeypatch, woken):
    monkeypatch.setattr(_commands.Commands.wait, "__defaults__", (0.6,))
    said = pip.run(one("sleep 1.5; echo late"))
    assert "so it goes on without you waiting" in said
    [command] = ids(said)
    assert pip.ended(command).well
    with pip.user.local("daemon"):
        assert _command_ended.tell(pip.kernel, pip.session, command)
    assert "\nlate\n" in woken[0][1]


def test_the_keeper_becomes_the_program_that_wakes(pip):
    """In a process of its own, with the environment of the hz that started the command."""
    [command] = ids(pip.run(one("true", background=True)))
    pip.ended(command)
    with pip.user.local("web-session"):
        place = pip.commands._mine / command
        until = time.monotonic() + SOON * 2
        while not (place / _commands.TOLD).exists() and time.monotonic() < until:
            time.sleep(scaled(0.1))
        log = (place / "keeper.log").read_text()
    assert log == ""
    start = json.loads((place / "start.json").read_text())
    assert start["after"][-3:] == ["heinzel.modules.heinzel._command_ended", pip.session, command]


def test_four_run_in_the_background_for_one_and_twelve_for_all(pip, monkeypatch):
    said = pip.run(*[one("sleep 60", f"Number {number}", background=True) for number in range(5)])
    assert len(ids(said)) == 4
    assert "“Number 4”: not started. 4 of yours run in the background already" in said
    monkeypatch.setattr(_command_room, "OF_ALL", 4)
    with pip.user.local("cli"):
        other = pip.crud.new_chat("another", "Tom").session_id
    with pip.user.local("web-session"):
        [refused] = Commands(pip.kernel, pip.crud, other).start(
            [Asked(name="a", command="true", background=True)], FREE
        )
    assert "4 commands run in the background on this Mac already" in refused.problem


def test_a_command_ends_when_its_time_is_up_or_it_prints_too_much(pip, monkeypatch):
    monkeypatch.setattr(_commands, "PRINTED", 100_000)
    with pip.user.local("web-session"):
        prints = "head -c 200000 /dev/zero | tr '\\0' a; sleep 60"
        asked = [Asked(name="a", command=prints), Asked(name="b", command="trap '' TERM; sleep 60 & wait; sleep 60")]
        asked[1] = asked[1].model_copy(update={"minutes": 0})
        started = pip.commands.start(asked, FREE)
        pip.commands.wait(started, lambda: False)
    assert [each.ended.how for each in started] == ["too-much", "time"]
    assert all(each.ended.gone for each in started)


# Stop -----------------------------------------------------------------------------------------------------------------


def test_stop_what_you_are_running_ends_all_and_nothing_is_left(pip):
    line = (
        "trap '' TERM; python3 -c 'import os,time\nif os.fork()==0:\n os.setsid(); time.sleep(300)'; "
        "echo a > a; sleep 300"
    )
    with pip.user.local("web-session"):
        asked = [Asked(name="Stubborn", command=line, background=True)]
        asked.append(Asked(name="Meek", command="sleep 300", background=True))
        first, second = [each.about.id for each in pip.commands.start(asked, FREE)]
    until = time.monotonic() + SOON
    while not (pip.files / "a").exists() and time.monotonic() < until:
        time.sleep(scaled(0.05))
    assert len(inside(first)) >= 2
    stop = ("processes", {"do": "stop"})
    said, none, before = results(pip.says("Stop all", calls=[stop, stop, ("processes", {"do": "stop", "id": first})]))
    assert "“Stubborn”" in said
    assert "“Meek”" in said
    assert said.count("was stopped, after") == 2
    assert "Files: made a." in said
    assert inside(first) == inside(second) == []
    assert "None of your commands runs" in none
    assert "had ended before: was stopped" in before


def test_the_persons_stop_of_an_answer_ends_what_it_waits_for_and_not_the_background(pip):
    with pip.user.local("web-session"):
        commands = pip.commands
        started = commands.start(
            [Asked(name="a", command="sleep 60"), Asked(name="b", command="sleep 60", background=True)], FREE
        )
        began = time.monotonic()
        assert commands.wait(started, lambda: time.monotonic() - began > 0.5)
        assert time.monotonic() - began < 5
        assert [each.ended and each.ended.how for each in started] == ["stopped", None]
        assert commands.get(started[1].about.id).ended is None


def test_a_command_that_holds_too_much_memory_is_ended_with_all_it_started(pip, monkeypatch):
    monkeypatch.setattr(_commands, "MEMORY", 200_000_000)
    hold = "perl -e '$x = \"x\" x 150_000_000; sleep 60'"  # each alone would be let go on
    said = pip.run(one(f"{hold} & {hold}", minutes=1))
    assert "needed more memory than a command may have" in said


def test_a_wish_to_stop_reaches_the_tool_from_the_journal(pip):
    """The page and any other process write the wish down; the tool sees it within a moment."""
    import threading

    def press() -> None:
        time.sleep(scaled(1.5))
        with pip.user.local("web-session"):
            ask_to_stop(pip.crud.repository, pip.session, "turn-1", "web-session")

    presses = threading.Thread(target=press)
    presses.start()
    began = time.monotonic()
    pip.says("Wait", calls=[("run", {"commands": [one("sleep 60")]})])
    presses.join()
    assert time.monotonic() - began < 15
    with pip.user.local("web-session"):
        [known] = pip.commands.all()
    assert known.ended.how == "stopped"


def test_retiring_a_heinzel_ends_its_commands(pip):
    [command] = ids(pip.run(one("sleep 300", background=True)))
    with pip.user.local("web-session"):
        pip.crud.retire(pip.session, "retire", origin="web-session")
        pip.commands.settle()
        assert pip.commands.get(command).ended.how == "retired"
    assert inside(command) == []


def test_a_heinzel_that_moves_hears_that_its_commands_were_stopped_for_that(pip, woken):
    [command] = ids(pip.run(one("sleep 300", background=True)))
    with pip.user.local("web-session"):
        [stopped] = pip.commands.end_all("moved")
        assert stopped.id == command
        assert _command_ended.tell(pip.kernel, pip.session, command)
    assert "was stopped because this Heinzel moves to another computer" in woken[0][1]


def test_what_ran_when_hz_ended_is_ended_and_the_heinzel_hears_why(pip, woken, monkeypatch):
    """A keeper sees the end of the hz that started it at once; one that is gone itself is noticed at the next look."""
    hz = subprocess.Popen(["/bin/sleep", "300"])
    with pip.user.local("web-session"):
        commands = pip.commands
        monkeypatch.setattr(_commands, "service_of", lambda _crud: hz.pid)
        [first, second] = commands.start([Asked(name="a", command="sleep 300", background=True)] * 2, FREE)
        gone = json.loads((commands._mine / second.about.id / "keeper.json").read_text())["pid"]
        os.kill(gone, signal.SIGKILL)
        hz.kill()
        hz.wait()
        assert pip.ended(first.about.id).how == "restarted"
        until = time.monotonic() + SOON
        while not (cut := pip.commands.settle()) and time.monotonic() < until:
            time.sleep(scaled(0.1))
        assert [each.id for each in cut] == [second.about.id]
        assert inside(second.about.id) == []
        for each in (first, second):
            _command_ended.tell(pip.kernel, pip.session, each.about.id)
    assert any("was cut off: hz or this Mac was started anew" in text for _, text, _ in woken)


def test_what_a_command_printed_is_packed_after_a_week_and_can_still_be_read(pip, monkeypatch):
    marked = one("seq 1 3; echo tea", marked=True)
    [command] = ids(pip.run(marked))
    [newer] = ids(pip.run(one("echo x")))
    with pip.user.local("web-session"):
        about = pip.commands.get(command).about
        place = pip.commands.printed(about)
        end = pip.commands._mine / command / "end.json"
        end.write_text(json.dumps(json.loads(end.read_text()) | {"at": time.time() - 8 * 86_400}))
        assert [each.name for each in command_jobs(pip.kernel, pip.crud)] == ["commands-tidy"]
        assert (pip.commands.settle(), pip.commands.pack(), pip.commands.pack()) == ([], 1, 0)
        assert command_jobs(pip.kernel, pip.crud) == []
        assert [each.about.id for each in pip.commands.all()] == [newer]
        assert not place.exists()
        assert not end.parent.exists()
        packed = pip.commands.printed(about)
        assert (packed.name, packed.parent.name, packed.stat().st_mode & 0o777) == (
            f"{command}.txt.gz",
            "printed-2",
            0o600,
        )
        assert pip.commands.stop(command).how == "ended"
    said = pip.look(id=command)
    assert "\n1\n2\n3\ntea\n" in said
    assert "rg -z" in said
    assert "\n2\n3\n" in pip.look(id=command, from_line=2)
    assert "\ntea\n" in pip.run(one(f"gzip -dc {packed} | tail -1"))


def test_packing_that_was_cut_off_goes_on(pip):
    [command] = ids(pip.run(one("echo x")))
    with pip.user.local("web-session"):
        known, mine = pip.commands.get(command), pip.commands._mine
        half = mine / "printed-0" / f"{command}.txt.gz.new"
        half.write_text("half")
        kept.pack(mine, known.about, known.ended)
        kept.pack(mine, known.about, known.ended)  # all is there already
        assert _command_words.lines_of(pip.commands.printed(known.about), 0, 5, 100)[0] == "x"
        assert not half.exists()
        with pytest.raises(HeinzelError, match="no command"):
            pip.commands.get("c-../../x")


# What a turn may ------------------------------------------------------------------------------------------------------


def test_a_command_in_an_ordinary_turn_leaves_no_mark(pip):
    pip.run(one("ls"))
    with pip.user.local("web-session"):
        assert not turns_that_heard_a_stranger(pip.crud.repository.control_read(pip.session).events)


def test_the_network_shuts_the_notes_and_marks_the_turn(pip):
    (pip.notes / "tea.md").write_text("green tea")
    said = pip.run(one(f"cat {pip.notes}/tea.md", network=True))
    assert "green tea" not in said
    with pip.user.local("web-session"):
        assert turns_that_heard_a_stranger(pip.crud.repository.control_read(pip.session).events)
    again = pip.run(one("true", network=True))
    assert "Not run yet: it may only run when your person says yes" in again


def test_what_a_command_with_the_network_wrote_is_marked_for_every_heinzel(pip):
    pip.run(one("echo from-the-web > page.txt", network=True))
    with pip.user.local("cli"):
        pip.session = pip.crud.new_chat("another", "Tom").session_id
    closed = pip.run(one("cat page.txt"))
    assert "from-the-web" not in closed
    assert "1 files or notes that may hold a stranger's words" in closed
    assert "not `marked`" in pip.run(one("cat page.txt", marked=True, network=True))
    assert "\nfrom-the-web\n" in pip.run(one("cat page.txt", marked=True))
    with pip.user.local("web-session"):
        assert turns_that_heard_a_stranger(pip.crud.repository.control_read(pip.session).events)


def test_a_marked_note_is_seen_only_when_it_is_asked_for(pip):
    (pip.notes / "tea.md").write_text("tea")
    (pip.notes / "web.md").write_text("---\nx-heinzel-strangers: true\n---\ntea from the web")
    line = one('cd "$NOTES"; grep -l tea *.md')
    assert "web.md" not in (said := pip.run(line)).replace("web.md: Operation not permitted", "")
    assert "\ntea.md\n" in said
    assert "\nweb.md\n" in pip.run(line | {"marked": True})


def test_a_turn_nobody_watches_has_no_network_and_no_given_folder(pip, monkeypatch, tmp_path):
    given = tmp_path.resolve() / "garden"
    given.mkdir()
    (given / "bed.txt").write_text("rose")
    monkeypatch.setattr(_commands, "folders_of", lambda *_: (GivenTo(given, "garden", change=True),))
    assert "Not run yet" in pip.run(one("true", network=True), elsewhere=True)
    said = pip.run(one("cat bed.txt; echo tulip > new.txt", folder=str(given)), elsewhere=True)
    assert "rose" not in said
    assert "Not run yet" in said
    assert not (given / "new.txt").exists()


def test_a_given_folder_is_open_to_a_command_that_begins_in_it(pip, monkeypatch, tmp_path):
    root = tmp_path.resolve()
    for name in ("garden", "photos", "house"):
        (root / name).mkdir()
        (root / name / "a.txt").write_text(name)
    (root / "garden/.env").write_text("KEY=larch")
    given = (GivenTo(root / "garden", "garden", change=True), GivenTo(root / "photos", "photos", change=False))
    monkeypatch.setattr(_commands, "folders_of", lambda *_: given)
    said = pip.run(one("cat a.txt; echo rose > b.txt; cat .env ../photos/a.txt", folder=str(root / "garden")))
    assert "garden" in said
    assert "made b.txt" in said
    assert "photos\n" not in said.replace("../photos/a.txt", "")
    assert "larch" not in said
    said = pip.run(one("cat a.txt; echo rose > b.txt", folder=str(root / "photos")))
    assert "\nphotos" in said
    assert not (root / "photos/b.txt").exists()
    assert (root / "garden/b.txt").read_text() == "rose\n"
    # It has read only what its person gave it, so it may go on changing what they gave for that …
    assert "changed b.txt" in pip.run(one("echo tulip > b.txt", folder=str(root / "garden")))
    assert "There is no folder" in pip.run(one("ls", folder=str(root / "house")))
    # … until it reads what a stranger wrote.
    with pip.user.local("web-session"):
        note_stranger(pip.crud.repository, pip.session, "turn-1", "page")
        assert any(
            event.kind == STRANGER and event.data["where"] == "files"
            for event in pip.crud.repository.control_read(pip.session).events
        )
    pip.run(one("echo weed > b.txt", folder=str(root / "garden")))
    assert (root / "garden/b.txt").read_text() == "tulip\n"


def test_no_folder_leads_out_of_the_shared_one(pip, tmp_path):
    (pip.files / "way").symlink_to(tmp_path)
    folders = ("way", "..", "../..", str(Path.home()), "/", "nowhere", "way/../..")
    said = pip.run(*(one("ls", folder=folder) for folder in folders))
    assert said.count("not started. There is no folder") == len(folders)
    (pip.files / "box").mkdir()
    assert "\nbox\n" in pip.run(one("basename $PWD", folder="box"))
    assert "\nbox\n" in pip.run(one("basename $PWD", folder="Files/box"))


def test_the_network_never_runs_beside_what_sees_private_or_marked_things(pip):
    """The first could send out what the second one writes into the shared folder."""
    online = one("sleep 60", "Online", network=True, background=True)
    marked = one("sleep 60", "Marked", marked=True, background=True)
    said = pip.run(online, marked, one("echo plain", "Plain"))
    assert "“Marked”: not started. “Online” still runs and has the network" in said
    assert "\nplain\n" in said


def test_with_the_network_a_program_can_tell_which_web_server_is_real(pip):
    said = pip.run(one('head -c 9999999 "$SSL_CERT_FILE" "$CURL_CA_BUNDLE" | grep -c BEGIN', network=True))
    assert int(re.search(r"\n(\d+)\n", said)[1]) > 100
    if "node" in programs():
        assert "\n3\n" in pip.run(one("node -p 1+2"))


def test_what_sees_marked_things_never_runs_beside_the_network(pip):
    online = one("sleep 60", "Online", network=True, background=True)
    marked = one("sleep 60", "Marked", marked=True, background=True)
    said = pip.run(marked, online)
    assert "“Online”: not started. “Marked” still runs and sees private or marked things" in said


def test_a_tool_of_hz_that_writes_stands_in_the_same_list_and_never_beside_the_network(pip):
    with pip.user.local("web-session"):
        with pip.commands.writing("Draw a larch", outside=1):
            (pip.files / "larch.txt").write_text("larch")
        [made] = pip.commands.record().changes()
        assert (made.path, made.outside, made.whose) == ("larch.txt", 1, ((pip.session, "", "Draw a larch"),))
    pip.run(one("sleep 60", "Online", network=True, background=True))
    with (
        pip.user.local("web-session"),
        pytest.raises(HeinzelError, match="has the network"),
        pip.commands.writing("Draw", read=True),
    ):
        pytest.fail("it began")


def test_the_network_has_a_switch_of_its_own(pip, monkeypatch):
    monkeypatch.setattr(_commands, "users_feature_enabled", lambda name: name == "heinzel_hands")
    assert "not started. Commands have no network here" in pip.run(one("true", network=True))
    from heinzel.modules.heinzel._command_tools import _schemas

    assert '"network"' not in json.dumps(_schemas(["rg"], online=False))


def test_a_run_reads_no_private_note_by_a_command(pip):
    """Nobody watches it, and `note_read` refuses it too; in a chat the turn's rights hear of it."""
    (pip.notes / "mail.md").write_text("---\nx-heinzel-private: [mail]\n---\nAda says larch")
    take = one('cat "$NOTES/mail.md"', marked=True)
    with pip.user.local("daemon"):
        tools = RunNoteTools(pip.crud, pip.session, pip.kernel, None, run=True, turn="turn-2", entry="j")
        assert "run" in tools.names
        said = tools.dispatch("run", {"commands": [take]})
    assert "larch" not in said
    assert "Nobody watches this answer" in said
    assert "larch" in pip.run(take)
    with pip.user.local("web-session"):
        assert turns_that_read(pip.crud.repository.control_read(pip.session).events)


def test_while_commands_are_off_the_heinzel_says_where_its_person_switches_them_on(pip, monkeypatch):
    def tools() -> HandTools:
        with pip.user.local("web-session"):
            return HandTools(pip.crud, pip.session, pip.kernel)

    off = tools()
    assert (off.says, "run" in off.names) == ("", True)
    monkeypatch.setattr(_commands, "users_feature_enabled", lambda _name: False)
    off = tools()
    assert "page “Heinzels”, the switch “Commands on this Mac”" in off.says
    assert "run" not in off.names
    for switch in ("hz.features", "hz.heinzel_hands", "hz.heinzel_hands_network"):
        assert setting_refusal(switch)
        assert setting_refusal(switch, SettingNames.of(pip.kernel))
    monkeypatch.setattr(_commands.fence, "missing", lambda: "Commands need macOS")
    assert not tools().says


def test_the_page_can_list_what_a_chat_did_after_a_command(pip):
    """Its names are one word each, and the list once took them for a forged entry."""
    pip.run(one("true"))
    pip.look()
    with pip.user.local("web-session"):
        listed = TurnActivityProjection(pip.crud).activity(pip.session)
    assert {each.tool for each in listed} >= {"run", "processes"}


# Where there are none -------------------------------------------------------------------------------------------------


def test_without_the_flag_or_the_fence_there_is_no_such_tool(pip, monkeypatch):
    pip.says("Hello")
    assert {"run", "processes"} <= pip.tools
    with monkeypatch.context() as patch:
        patch.setattr(_commands.fence, "missing", lambda: "no fence")
        pip.says("Hello")
        assert not {"run", "processes"} & pip.tools
    monkeypatch.setattr(_commands, "users_feature_enabled", lambda _name: False)
    pip.says("Hello")
    assert not {"run", "processes"} & pip.tools


def test_a_message_from_another_computer_gets_no_commands(pip, monkeypatch):
    accept = pip.crud.accept

    def from_there(*about):
        with elsewhere(pip.user):
            return accept(*about)

    with monkeypatch.context() as there:
        there.setattr(pip.crud, "accept", from_there)
        pip.says("List my files")
        assert not {"run", "processes"} & pip.tools
    pip.says("List my files")
    assert {"run", "processes"} <= pip.tools


def test_no_command_starts_when_the_fence_does_not_hold(pip, monkeypatch):
    monkeypatch.setattr(_command_start, "_proven", set())

    def refuses(*_: object) -> None:
        msg = "The sandbox of this macOS did not hold"
        raise HeinzelError(msg)

    monkeypatch.setattr(_commands.fence, "prove", refuses)
    assert "Not done: The sandbox of this macOS did not hold" in pip.run(one("echo x > x"))
    assert list(pip.files.iterdir()) == []


@pytest.mark.skipif(shutil.which("rg") is None, reason="ripgrep is not here")
def test_a_thousand_notes_are_searched_in_less_than_a_second(pip):
    for number in range(1000):
        (pip.notes / f"note-{number}.md").write_text(
            f"---\ntitle: {number}\n---\n" + ("tea\n" if number == 7 else "x\n")
        )
    pip.run(one("true"))  # the fence is proven once in each process
    began = time.monotonic()
    said = pip.run(one('rg -l tea "$NOTES"'))
    assert "note-7.md\n" in said
    assert time.monotonic() - began < 2.5  # a busy test Mac; the time of a quiet one is in ADR 0224


def test_the_words_for_the_model_name_what_is_here(pip, monkeypatch):
    from heinzel.modules.heinzel import _command_tools

    monkeypatch.setattr(_command_tools, "programs", lambda: {"bash": Path("/bin/bash"), "git": Path("/bin/git")})
    run, _processes = _command_tools._schemas(sorted(_command_tools.programs()), online=True)
    assert "bash with bash, git." in str(run["description"])
    assert sys.platform == "darwin"
