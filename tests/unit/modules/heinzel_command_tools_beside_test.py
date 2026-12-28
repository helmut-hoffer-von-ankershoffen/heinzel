"""What a tool of hz writes, or a person brings back, while commands run: safe as beside another command (ADR 0224)."""

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._space_record import GIVEN, STRANGER, Whose
from tests.unit.modules.heinzel_command_beside_test import another, wait_for
from tests.unit.modules.heinzel_command_test import ids, one
from tests.unit.modules.heinzel_made_files_test import (
    Work,
    all_on,  # noqa: F401 - a fixture
    garden,  # noqa: F401 - a fixture
)
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac
from tests.unit.modules.heinzel_thing_turn_test import results

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "all_on"), on_a_mac]


@pytest.fixture
def pip(make_kernel):
    kernel = make_kernel(builtins=True)
    made = Work(kernel, kernel.resolve(CurrentUser))
    yield made
    stop_all(made)


def stop_all(pip) -> None:
    with pip.user.local("web-session"):
        for each in pip.commands.everybodys():
            if each.ended is None:
                Commands(pip.kernel, pip.crud, each.about.session).stop(each.about.id)


def beside(pip, line: str = "sleep 60", **more) -> str:
    """A command of another Heinzel that goes on running; this chat hears nothing of it."""
    mine = pip.session
    another(pip, "Nele")
    [command] = ids(pip.run(one(line, background=True, **more)))
    pip.session = mine
    return command


@pytest.mark.parametrize("where", ["Files", "Garden"])
def test_a_person_brings_nothing_private_back_beside_the_network(pip, garden, where):  # noqa: F811
    """Neither by the undo of an answer nor by an earlier version."""
    place, folder = (pip.files, None) if where == "Files" else (garden, garden)
    with pip.user.local("web-session"):
        thing = pip.journal.give(str(garden), change=True).file
        pip.commands.record(folder).placed("letter.txt", b"larch\n", Whose(pip.session, "", "a copy"), outside=GIVEN)
    to = {"folder": str(garden)} if folder else {"marked": True}
    lines = [one(f"echo {word} > letter.txt", **to) for word in ("birch", "rose")]
    for line in lines:
        pip.says("Do it", thing, calls=[("run", {"commands": [line]})])
    [made] = pip.made()
    earlier = made.versions[-1].id
    beside(pip, network=True)
    for name, which in (("made-undo", made.id), ("made-back", earlier)):
        with pytest.raises(HeinzelError, match="has the network"):
            pip.through(name, made=which)
    assert (place / "letter.txt").read_text() == "rose\n"
    stop_all(pip)
    pip.through("made-undo", made=made.id)
    assert (place / "letter.txt").read_text() == "birch\n"
    with pip.user.local("web-session"):
        mark = GIVEN if folder else STRANGER  # in `Files` it asked for marked files to change this one
        assert pip.commands.record(folder).mark_of("letter.txt") == mark


@pytest.mark.parametrize("where", ["Files", "Garden"])
def test_a_tool_writes_nothing_private_beside_the_network(pip, garden, where):  # noqa: F811
    file = pip.added("letter.txt", b"larch\n")
    with pip.user.local("web-session"):
        folder = pip.journal.give(str(garden), change=True).file
    new = {"name": "new.txt", "content": "milk", "folder": where}
    changed = {"file": file, "replace": [{"old": "larch", "new": "birch"}], "name": "changed.txt", "folder": where}
    beside(pip, network=True)
    calls = [("file_make", new), ("file_work", {"file": file}), ("file_make", changed)]
    clean, copy, private = results(pip.says("Do it", file, folder, calls=calls))
    place = pip.files if where == "Files" else garden
    assert "has the network" in copy
    assert "has the network" in private
    assert not (pip.files / "letter.txt").exists()
    assert not (place / "changed.txt").exists()
    stop_all(pip)
    pip.says("Again", file, folder, calls=calls[1:])
    assert (pip.files / "letter.txt").read_text() == "larch\n"
    assert (place / "changed.txt").read_text() == "birch\n"
    assert "has the network" in clean or (place / "new.txt").read_text() == "milk\n"


@pytest.mark.parametrize("where", ["Files", "Garden"])
def test_what_a_running_command_wrote_keeps_its_mark_when_a_tool_writes_beside_it(pip, garden, where):  # noqa: F811
    with pip.user.local("web-session"):
        folder = pip.journal.give(str(garden), change=True).file
    if where == "Files":
        place, record, mark = pip.files, None, STRANGER
        command = beside(pip, "echo evil-words > page.txt; sleep 60", network=True)
    else:
        place, record, mark = garden, garden, GIVEN
        line = one("echo rose > page.txt; sleep 60", folder=str(garden), background=True)
        [command] = ids(results(pip.says("Do it", folder, calls=[("run", {"commands": [line]})]))[0])
        another(pip, "Tom")
        with pip.user.local("web-session"):
            folder = pip.journal.give(str(garden), change=True).file
    wait_for(place / "page.txt")
    [said] = results(pip.says("Do it", calls=[("file_make", {"name": "new.txt", "content": "milk", "folder": where})]))
    assert (place / "new.txt").read_text() == "milk\n", said
    with pip.user.local("web-session"):
        its = pip.commands.record(record)
        [page] = [each for each in its.changes() if each.path == "page.txt"]
        assert (page.outside, its.mark_of("page.txt")) == (mark, mark)
        assert command in [each.command for each in page.whose]
