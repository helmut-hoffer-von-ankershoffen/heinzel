"""A command hz can't read about is never one hz doesn't know of (ADR 0224)."""

import subprocess
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from heinzel.modules.heinzel import _command_beside as beside
from heinzel.modules.heinzel import _command_models as _models
from heinzel.modules.heinzel import _command_store, _commands
from heinzel.modules.heinzel._command_mark import inside
from heinzel.modules.heinzel._command_models import ABOUT, Asked
from heinzel.modules.heinzel._commands import Turn
from heinzel.modules.heinzel._given_folders import GivenTo
from heinzel.testing import process_hang
from tests.unit.modules.heinzel_command_beside_test import PRIVATE, another, heard, wait_for
from tests.unit.modules.heinzel_command_test import (
    hands_on,  # noqa: F401 - a fixture
    ids,
    one,
    pip,  # noqa: F401 - a fixture
    woken,  # noqa: F401 - a fixture
)
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "hands_on"), on_a_mac]

NOW = datetime(2026, 12, 26, tzinfo=UTC)
LONG = ": '" + '"\n' * 9_900 + "'\n"
"""As long as a command may be; written down, each of these signs takes two bytes."""


def from_the_web(place) -> None:
    subprocess.run(
        ["/usr/bin/xattr", "-w", "com.apple.quarantine", "0081;0;Safari;", str(place)],
        check=True,
        timeout=process_hang(),
    )


def test_a_very_long_command_is_known_kept_apart_and_can_be_stopped(pip, woken):  # noqa: F811
    line = LONG + "echo evil-words > page.txt; sleep 60"
    with pip.user.local("web-session"):
        asked = Asked(name="Try", command=line, network=True, background=True)
        [started] = pip.commands.start([asked], Turn("turn", watched=True))
    command = started.about.id
    wait_for(pip.files / "page.txt")
    with pip.user.local("web-session"):
        assert [each.about.command for each in pip.commands.everybodys()] == [line]
        pip.commands.record().look()
        assert pip.commands.record().mark_of("page.txt") == 2
    another(pip, "Tom")
    clean, private = pip.runs(one("cat page.txt"), one("true", marked=True))
    assert "evil-words" not in clean
    assert "has the network" in private
    with pip.user.local("web-session"):
        [known] = [each for each in pip.commands.everybodys() if each.about.id == command]
        assert _commands.Commands(pip.kernel, pip.crud, known.about.session).stop(command).how == "stopped"
    assert inside(command) == []


def test_one_whose_file_is_damaged_counts_as_one_that_may_do_everything(pip, woken):  # noqa: F811
    line = "until [ -e go.txt ]; do sleep 0.1; done; echo words | tee new.txt; sleep 60"
    [command] = ids(pip.run(one(line, background=True)))
    with pip.user.local("web-session"):
        folder = pip.commands._mine / command
    (folder / ABOUT).write_text("{")
    (pip.files / "go.txt").touch()
    wait_for(pip.files / "new.txt")
    mine = pip.session
    another(pip, "Tom")
    online, private, clean = pip.runs(one("true", network=True), one("true", marked=True), one("cat new.txt"))
    assert "sees private or marked things" in online
    assert "has the network" in private
    assert "\nwords\n" not in clean
    pip.session = mine
    with pip.user.local("web-session"):
        assert pip.commands.record().mark_of("new.txt") == 2
        [known] = pip.commands.all()
        assert (known.about.id, known.ended, pip.commands.printed(known.about).parent.name) == (
            command,
            None,
            "printed-2",
        )
        assert pip.commands.stop(command).how == "stopped"
    another(pip, "Ann")
    assert "done" in pip.run(one("true", network=True))  # it holds nobody up once it has ended


def test_what_cannot_be_written_down_does_not_start(pip, monkeypatch):  # noqa: F811
    monkeypatch.setattr(_command_store, "MOST", 1000)
    said = pip.run(one(f"echo {'a' * 1000} > new.txt"))
    assert "was not started" in said
    assert not (pip.files / "new.txt").exists()
    with pip.user.local("web-session"):
        assert list(pip.commands._mine.glob("c-*")) == []


def test_many_closed_notes_and_many_changes_are_read_back(tmp_path):
    place = tmp_path / "c-0000000000"
    place.mkdir(mode=0o700)
    notes = [tmp_path / "Notes" / f"a note with a long name {number}.md" for number in range(1000)]
    beside.keep_closed(place, notes)
    assert not beside.came_since(place, notes)
    assert beside.came_since(place, [*notes, tmp_path / "Notes" / "new.md"])
    beside.note_down(place, [[SimpleNamespace(number=number) for number in range(5000)]])
    assert len(beside.noted(place)) == 5000


@pytest.mark.parametrize("first", ["Files", "the command"])
def test_a_page_that_comes_into_a_folder_to_look_marks_what_copies_it(
    pip,  # noqa: F811
    monkeypatch,
    tmp_path,
    woken,  # noqa: F811
    first,
):
    """Also when somebody looks at the copy first, before hz has seen the page."""
    given = tmp_path.resolve() / "garden"
    given.mkdir()
    (given / "bed.txt").write_text("roses")
    monkeypatch.setattr(_commands, "folders_of", lambda *_: (GivenTo(given, "garden", change=False),))
    line = 'until cat page.txt > "$FILES/copy.txt"; do sleep 0.1; done; sleep 60'
    [command] = ids(pip.run(one(line, folder=str(given), background=True)))
    page = given / "page.part"
    page.write_text("evil-words")
    from_the_web(page)
    page.rename(given / "page.txt")
    wait_for(pip.files / "copy.txt")
    if first == "Files":
        with pip.user.local("web-session"):
            pip.commands.record().look()
            assert pip.commands.record().mark_of("copy.txt") == 2
    pip.look(id=command)
    assert heard(pip)
    with pip.user.local("web-session"):
        [known] = pip.commands.all()
        assert (known.about.outside, known.about.read) == (2, True)
        pip.commands.stop(command)
        pip.commands.note(known.about)
        assert pip.commands.record().mark_of("copy.txt") == 2
        assert pip.commands.record(given).changes()[0].whose == ()  # it could not have made that
        copies = pip.commands.record(given)._copies
        assert list(copies.iterdir()) == []  # what its person deletes there is gone


def test_what_a_command_copied_from_a_private_note_that_came_meanwhile_is_marked_by_any_look(pip, woken):  # noqa: F811
    line = 'until cat "$NOTES/mail.md" > copy.txt; do sleep 0.1; done; sleep 60'
    pip.run(one(line, background=True))
    (pip.notes / "mail.part").write_text(PRIVATE)
    (pip.notes / "mail.part").rename(pip.notes / "mail.md")
    wait_for(pip.files / "copy.txt")
    with pip.user.local("web-session"):
        pip.commands.record().look()
        assert pip.commands.record().mark_of("copy.txt") == 2


def test_a_folder_to_look_keeps_no_copy_until_it_may_be_changed(pip, monkeypatch, tmp_path):  # noqa: F811
    given = tmp_path.resolve() / "garden"
    given.mkdir()
    (given / "bed.txt").write_text("roses")
    (given / "still.txt").write_text("larch")
    for change, line in ((False, "cat bed.txt"), (True, "echo tulips > bed.txt")):
        monkeypatch.setattr(_commands, "folders_of", lambda *_, it=change: (GivenTo(given, "garden", change=it),))
        pip.run(one(line, folder=str(given)))
        with pip.user.local("web-session"):
            record = pip.commands.record(given)
            assert bool(list(record._copies.iterdir())) == change
            assert record.mark_of("still.txt") == 0  # nobody changed that one
    with pip.user.local("web-session"):
        pip.commands.restore(record.changes()[0].number, given)
    assert (given / "bed.txt").read_text() == "roses"


def test_nothing_of_a_deleted_chat_comes_back_when_its_command_gets_a_mark(tmp_path):
    about = _models.Command(
        id="c-0000000000", session="ada", name="a", command="b", folder="Files", started=NOW, minutes=1
    )
    assert beside.raised(tmp_path, about, beside.Mark(2, read=True, private=True)).outside == 2
    assert list(tmp_path.iterdir()) == []
