"""What runs beside a command, or comes while it runs, counts for what it prints (ADR 0224)."""

import json
import shutil
import subprocess
import time

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _command_ended, _command_ending, _command_start, _commands
from heinzel.modules.heinzel._command_mark import inside
from heinzel.modules.heinzel._command_models import Asked
from heinzel.modules.heinzel._commands import Commands, Turn
from heinzel.modules.heinzel._data_journal import turns_that_heard_a_stranger, turns_that_read
from heinzel.modules.heinzel._given_folders import GivenTo
from heinzel.modules.heinzel._space_record import Whose
from heinzel.testing import process_hang, scaled
from tests.unit.modules.heinzel_command_test import (
    hands_on,  # noqa: F401 - a fixture
    ids,
    one,
    pip,  # noqa: F401 - a fixture
    woken,  # noqa: F401 - a fixture
)
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "hands_on"), on_a_mac]

PRIVATE = "---\nx-heinzel-private: [mail]\n---\nAda says larch"


def another(pip, name: str) -> None:  # noqa: F811
    with pip.user.local("cli"):
        pip.session = pip.crud.new_chat(name, name).session_id


def wait_for(place) -> None:
    until = time.monotonic() + scaled(15)
    while not (place.exists() and place.stat().st_size):
        assert time.monotonic() < until
        time.sleep(scaled(0.05))


def heard(pip) -> bool:  # noqa: F811
    with pip.user.local("web-session"):
        return bool(turns_that_heard_a_stranger(pip.crud.repository.control_read(pip.session).events))


def has_read(pip) -> bool:  # noqa: F811
    with pip.user.local("web-session"):
        return bool(turns_that_read(pip.crud.repository.control_read(pip.session).events))


@pytest.mark.parametrize("notes", [True, False])
def test_what_was_private_in_one_chat_stays_so_in_one_that_read_a_page(pip, monkeypatch, tmp_path, notes):  # noqa: F811
    """A page could say: print all files, then search for what stands there."""
    if notes:
        with pip.user.local("web-session"), pip.commands.writing("Copy a letter", outside=1, read=True):
            (pip.files / "summary.txt").write_text("larch")
    else:
        given = tmp_path.resolve() / "garden"
        given.mkdir()
        (given / "bed.txt").write_text("larch")
        with monkeypatch.context() as patch:
            patch.setattr(_commands, "folders_of", lambda *_: (GivenTo(given, "garden", change=True),))
            pip.run(one('cat bed.txt > "$FILES/summary.txt"', folder=str(given)))
    another(pip, "Tom")
    page, own = one("echo a page", network=True), one("cat summary.txt; echo own > own.txt; cat own.txt")
    if not notes:
        shutil.rmtree(pip.notes)
    _, said = pip.runs(page, own)
    assert "larch" not in said
    assert "\nown\n" in said
    assert "run it again with `marked: true`" in said
    assert (heard(pip), has_read(pip)) == (True, False)  # so it may search on
    asked, again = pip.runs(one("cat summary.txt", marked=True), one("cat summary.txt"))
    assert "\nlarch\n" in asked
    assert "\nlarch\n" in again  # it has read that already
    assert has_read(pip)
    assert pip.notes.exists() == notes


def test_a_chat_that_read_a_page_goes_on_with_its_own_files_until_somebody_else_changes_them(pip):  # noqa: F811
    lines = ("cat page.txt > report.txt", "echo more >> report.txt", "cat report.txt")
    said = pip.runs(one("echo a page > page.txt", network=True), *map(one, lines))[-1]
    assert "\na page\nmore\n" in said
    assert (heard(pip), has_read(pip)) == (True, False)
    with (pip.files / "report.txt").open("a") as file:
        file.write("larch\n")
    said = pip.run(one("cat report.txt page.txt"))
    assert "larch" not in said
    assert "\na page\n" in said


def test_a_page_an_own_command_saved_is_closed_until_the_chat_has_heard_of_one(pip, woken):  # noqa: F811
    [command] = ids(pip.run(one("echo evil-words > page.txt", network=True, background=True)))
    pip.ended(command)
    assert not heard(pip)
    closed, asked = pip.runs(one("cat page.txt"), one("cat page.txt", marked=True))
    assert "evil-words" not in closed
    assert "run it again with `marked: true`" in closed
    assert "evil-words" in asked
    assert heard(pip)


@pytest.mark.parametrize("page", [True, False])
def test_a_private_file_that_comes_while_an_own_command_runs_is_not_its_work(pip, woken, page):  # noqa: F811
    with pip.user.local("web-session"), pip.commands.writing("Copy a letter", outside=1, read=True):
        (pip.files / "letter.txt").write_text("larch")
    if page:
        pip.run(one("echo a page", network=True))
    [runs] = ids(pip.run(one("sleep 60", background=True)))
    subprocess.run(
        ["/bin/cp", "-p", str(pip.files / "letter.txt"), str(pip.files / "copy.txt")],
        check=True,
        timeout=process_hang(),
    )
    assert "larch" not in pip.run(one("cat copy.txt"))
    with pip.user.local("web-session"):
        about = pip.commands.get(runs).about
    assert (about.outside > 0, about.read) == (True, True)  # it may have read the copy


def test_what_a_running_command_copies_from_a_file_of_a_tool_is_marked_at_once(pip, woken):  # noqa: F811
    """The tool only notes its file, as `file_work` does, and tells no command of it."""
    line = "until [ -e go.txt ]; do sleep 0.1; done; cat page.txt > .copy; mv .copy copy.txt; sleep 60"
    pip.run(one(line, background=True))
    with pip.user.local("web-session"):
        record = pip.commands.record()
        (pip.files / "page.txt").write_text("evil-words")
        record.look([Whose(pip.session, "", "A copy to work on")], outside=2)
    (pip.files / "go.txt").touch()  # only now, else that look marks the copy as well
    wait_for(pip.files / "copy.txt")
    with pip.user.local("web-session"):
        pip.commands.record().look()  # whoever looks, and with no word of who runs
    another(pip, "Tom")
    assert "evil-words" not in pip.run(one("cat copy.txt"))
    with pip.user.local("web-session"):
        assert pip.commands.record().mark_of("copy.txt") == 2


@pytest.mark.parametrize("by", ["undo", "look"])
def test_a_page_a_running_command_saved_stays_a_strangers_whoever_looks_meanwhile(pip, woken, by):  # noqa: F811
    (pip.files / "list.txt").write_text("milk")
    pip.run(one("echo bread > list.txt"))
    with pip.user.local("web-session"):
        [change] = [each for each in pip.commands.record().changes() if each.before]
    [command] = ids(pip.run(one("echo evil-words > page.txt; sleep 60", network=True, background=True)))
    wait_for(pip.files / "page.txt")
    with pip.user.local("web-session"):
        if by == "undo":
            pip.commands.restore(change.number)
            assert (pip.files / "list.txt").read_text() == "milk"
        pip.commands.record().look()
        pip.commands.stop(command)
        pip.commands.note(pip.commands.get(command).about)
        assert pip.commands.record().mark_of("page.txt") == 2
        assert {each.path: each.whose for each in pip.commands.record().changes()}["page.txt"][0].command == command
    another(pip, "Tom")
    assert "evil-words" not in pip.run(one("cat page.txt"))


def test_an_undo_brings_nothing_private_back_beside_the_network(pip, woken):  # noqa: F811
    with pip.user.local("web-session"):
        with pip.commands.writing("Copy a letter", outside=1, read=True):
            (pip.files / "letter.txt").write_text("larch")
        (pip.files / "letter.txt").unlink()
        [gone] = [each for each in pip.commands.record().look().changes if each.what == "removed"]
    [command] = ids(pip.run(one("sleep 60", network=True, background=True)))
    with pip.user.local("web-session"):
        with pytest.raises(HeinzelError, match="has the network"):
            pip.commands.restore(gone.number)
        assert not (pip.files / "letter.txt").exists()
        pip.commands.stop(command)
        pip.commands.restore(gone.number)
        assert (pip.files / "letter.txt").read_text() == "larch"
        assert pip.commands.record().mark_of("letter.txt") == 1


def test_what_a_running_command_wrote_in_a_given_folder_is_its_own_when_another_one_begins_there(
    pip,  # noqa: F811
    woken,  # noqa: F811
    monkeypatch,
    tmp_path,
):
    given = tmp_path.resolve() / "garden"
    given.mkdir()
    monkeypatch.setattr(_commands, "folders_of", lambda *_: (GivenTo(given, "garden", change=True),))
    [first] = ids(pip.run(one("echo rose > bed.txt; sleep 60", folder=str(given), background=True)))
    wait_for(given / "bed.txt")
    another(pip, "Tom")
    pip.run(one("true", folder=str(given)))
    with pip.user.local("web-session"):
        [made] = pip.commands.record(given).changes()
    assert (made.path, made.outside, made.whose[0].command) == ("bed.txt", 1, first)


def test_a_strangers_words_in_a_folder_too_deep_for_macos_stay_closed(pip):  # noqa: F811
    deep = "d=$(printf 'a%.0s' $(seq 200)); for i in 1 2 3 4 5 6; do mkdir -p $d; cd $d; done; "
    there = f'{deep} read -r line < x; echo "it says $line"'  # `cat` itself can't, in the fence
    pip.run(one(f"{deep} echo evil-words > x", network=True))
    assert "\nit says evil-words\n" in pip.run(one(there, marked=True))
    another(pip, "Tom")
    assert "evil-words" not in pip.run(one(there))
    assert not heard(pip)


def test_a_file_made_by_a_command_that_read_private_things_is_no_clean_work_of_its_chat(pip, woken):  # noqa: F811
    """And what that command printed lies open to the next one, which counts as having read it."""
    (pip.notes / "mail.md").write_text(PRIVATE)
    line = 'cat "$NOTES/mail.md" | tee own.txt'
    _, said = pip.runs(one("echo a page", network=True), one(line, marked=True, background=True))
    [command] = ids(said)
    pip.ended(command)
    assert not has_read(pip)  # it has not heard of it yet
    with pip.user.local("web-session"):
        printed = pip.commands.printed(pip.commands.get(command).about)
    said = pip.run(one(f"cat own.txt; cat {printed}"))
    assert said.count("larch") == 1
    assert has_read(pip)


def test_what_is_printed_while_it_is_looked_at_has_the_mark_too(pip):  # noqa: F811
    [command] = ids(pip.run(one("sleep 60", background=True)))
    seen = []

    def reads(place) -> str:
        if not seen:  # in this moment a page is saved, and the command could print it
            (pip.files / ".page").write_text("evil")
            where = str(pip.files / ".page")
            subprocess.run(
                ["/usr/bin/xattr", "-w", "com.apple.quarantine", "0081;0;Safari;", where],
                check=True,
                timeout=process_hang(),
            )
        seen.append(place)
        return "evil"

    with pip.user.local("web-session"):
        known, place, _ = pip.commands.heard(pip.commands.get(command), reads)
    assert (known.about.outside, known.about.read) == (2, True)
    assert [each.parent.name for each in seen] == ["printed-0", "printed-2"]
    assert place == seen[-1]


@pytest.mark.parametrize("order", ["same call", "marked first", "clean first"])
def test_what_a_marked_command_writes_meanwhile_marks_the_one_that_prints_it(pip, woken, order):  # noqa: F811
    pip.run(one("echo evil-words > page.txt", network=True))
    another(pip, "Tom")
    writes = "until [ -e go.txt ]; do sleep 0.1; done; cat page.txt > plain.txt; sleep 20"  # what is there is closed
    first = one(writes, "First", marked=True, background=True)
    second = one("touch go.txt; until grep evil plain.txt; do sleep 0.1; done", "Second", minutes=1)
    if order == "same call":
        said = pip.run(first, second)
    elif order == "marked first":
        pip.run(first)
        another(pip, "Ann")
        said = pip.run(second)
    else:
        [waits] = ids(pip.run(second | {"background": True}))
        mine = pip.session
        another(pip, "Ann")
        pip.run(first)
        pip.session = mine
        pip.ended(waits)
        said = pip.look(id=waits)
    assert "\nevil-words\n" in said
    assert heard(pip)
    with pip.user.local("web-session"):
        [printed] = [each for each in pip.commands.all() if each.about.name == "Second"]
        assert (printed.about.outside, pip.commands.printed(printed.about).parent.name) == (2, "printed-2")


def test_a_look_at_one_that_still_runs_hears_of_a_file_that_came_from_the_web_meanwhile(pip):  # noqa: F811
    [command] = ids(pip.run(one("until cat page.txt; do sleep 0.1; done; sleep 60", background=True)))
    assert not heard(pip)
    page = pip.files / "page.txt.part"
    page.write_text("evil-words\n")
    subprocess.run(
        ["/usr/bin/xattr", "-w", "com.apple.quarantine", "0081;0;Safari;", str(page)],
        check=True,
        timeout=process_hang(),
    )
    page.rename(pip.files / "page.txt")
    time.sleep(scaled(1))
    assert "evil-words" in pip.look(id=command)
    assert heard(pip)


def test_a_private_note_that_comes_meanwhile_marks_it_as_read_and_the_wake_says_so(pip, woken):  # noqa: F811
    [command] = ids(pip.run(one('until cat "$NOTES/mail.md"; do sleep 0.1; done', background=True)))
    (pip.notes / "mail.md.part").write_text(PRIVATE)
    (pip.notes / "mail.md.part").rename(pip.notes / "mail.md")
    pip.ended(command)
    with pip.user.local("web-session"):
        (pip.commands._mine / command / "told").unlink(missing_ok=True)
        assert _command_ended.tell(pip.kernel, pip.session, command)
    assert woken[-1][2] == {"outside": True, "private": True, "mark": command}


@pytest.mark.parametrize("private", [True, False])
def test_the_wake_says_whether_the_command_read_private_data(pip, woken, private):  # noqa: F811
    (pip.notes / "mail.md").write_text(PRIVATE)
    [command] = ids(pip.run(one("true", marked=private, background=True)))
    pip.ended(command)
    with pip.user.local("web-session"):
        (pip.commands._mine / command / "told").unlink(missing_ok=True)
        assert _command_ended.tell(pip.kernel, pip.session, command)
    assert woken[-1][2] == {"outside": private, "private": private, "mark": command}


def test_what_ended_and_was_not_looked_at_yet_is_marked_before_the_next_one_starts(pip):  # noqa: F811
    """Its keeper needs a second to tell of the end, and the next command must not find an unmarked file by then."""
    pip.run(one("echo evil-words > page.txt", network=True))
    another(pip, "Tom")
    with pip.user.local("web-session"):
        asked = Asked(name="First", command="cat page.txt > plain.txt", marked=True)
        [first] = pip.commands.start([asked], Turn("turn", watched=True))
        pip.ended(first.about.id)  # and nobody has noted what it changed
    another(pip, "Ann")
    assert "evil-words" not in pip.run(one("cat plain.txt", "Second"))
    assert not heard(pip)
    with pip.user.local("web-session"):
        hers = Commands(pip.kernel, pip.crud, first.about.session)
        assert [each.path for each in hers.note(first.about)] == ["plain.txt"]  # whoever asks later hears the same


def test_two_that_ended_at_the_same_moment_both_stand_behind_a_file_and_its_mark(pip):  # noqa: F811
    """hz looks after the first one, and by then the other has ended too, but nobody has looked what it changed."""
    with pip.user.local("web-session"):
        asked = [Asked(name="Plain", command="true"), Asked(name="Marked", command="echo x > y.txt", marked=True)]
        plain, marked = pip.commands.start(asked, Turn("turn", watched=True))
        for each in (plain, marked):
            pip.ended(each.about.id)
        for each in (plain, marked):
            pip.commands.note(each.about)
        [change] = pip.commands.record().changes()
        assert (change.path, {each.name for each in change.whose}) == ("y.txt", {"Plain", "Marked"})
        assert pip.commands.record().mark_of("y.txt") == 2


def test_one_beside_the_network_stays_clear_for_another_one_with_the_network(pip):  # noqa: F811
    online = [one("sleep 60", f"Online {each}", network=True, background=True) for each in (1, 2)]
    assert len(ids(pip.run(one("sleep 60", "Clean", background=True), *online))) == 3


def test_a_stop_before_the_keeper_is_noted_ends_the_command(pip, monkeypatch):  # noqa: F811
    real, ends = _command_start.private_write, []

    def slow(path, text, *args, **more):
        if path.name == _command_ending.KEEPER:  # another process of hz stops it in this moment
            ends.append(_command_ending.end(path.parent, "retired"))
        return real(path, text, *args, **more)

    monkeypatch.setattr(_command_start, "private_write", slow)
    with pip.user.local("web-session"):
        [started] = pip.commands.start([Asked(name="a", command="sleep 60", background=True)], Turn("t", watched=True))
    assert [each.how for each in ends] == ["retired"]
    assert inside(started.about.id) == []


def test_one_that_was_taken_for_dead_ends_when_it_starts_after_all(pip, monkeypatch):  # noqa: F811
    real = _commands.private_write

    def late(path, text, *args, **more):
        if path.name == "start.json":
            end = {"how": "stopped", "code": -1, "seconds": 0, "at": time.time(), "gone": True}
            real(path.parent / "end.json", json.dumps(end))
        return real(path, text, *args, **more)

    monkeypatch.setattr(_commands, "private_write", late)
    with pip.user.local("web-session"):
        [started] = pip.commands.start([Asked(name="a", command="sleep 60", background=True)], Turn("t", watched=True))
    until = time.monotonic() + scaled(15)
    while (pip.commands._mine / started.about.id / "home").exists() and time.monotonic() < until:  # it tidies up last
        time.sleep(scaled(0.05))
    assert inside(started.about.id) == []
