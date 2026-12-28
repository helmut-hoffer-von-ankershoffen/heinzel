"""What a command sees and hz keeps of a folder its person gave (ADR 0224)."""

import subprocess

import pytest

from heinzel.modules.heinzel import _commands
from heinzel.modules.heinzel._given_folders import GivenTo
from heinzel.modules.heinzel._space_record import GIVEN, STRANGER
from heinzel.testing import process_hang
from tests.unit.modules.heinzel_command_beside_test import another, wait_for
from tests.unit.modules.heinzel_command_test import (
    hands_on,  # noqa: F401 - a fixture
    ids,
    one,
    pip,  # noqa: F401 - a fixture
    woken,  # noqa: F401 - a fixture
)
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "hands_on"), on_a_mac]


@pytest.fixture
def garden(tmp_path):
    given = tmp_path.resolve() / "garden"
    given.mkdir()
    (given / "bed.txt").write_text("roses")
    return given


def give(monkeypatch, folder, *, change: bool) -> None:
    monkeypatch.setattr(_commands, "folders_of", lambda *_: (GivenTo(folder, "garden", change=change),))


def levels(pip) -> list[int]:  # noqa: F811
    with pip.user.local("web-session"):
        return [each.about.outside for each in pip.commands.all()]


@pytest.mark.parametrize("change", [True, False])
def test_a_page_in_a_given_folder_is_closed_until_it_is_asked_for(pip, monkeypatch, garden, change):  # noqa: F811
    page = garden / "page.txt"
    page.write_text("evil-words")
    mark = ["/usr/bin/xattr", "-w", "com.apple.quarantine", "0081;0;Safari;", str(page)]
    subprocess.run(mark, check=True, timeout=process_hang())
    give(monkeypatch, garden, change=change)
    both = one("cat bed.txt page.txt", folder=str(garden))
    first, second = pip.runs(both, both)
    for said in (first, second):  # the clean file goes on being read without a card
        assert "roses" in said
        assert "evil-words" not in said
        assert "run it again with `marked: true`" in said
    assert levels(pip) == [GIVEN, GIVEN]  # what they gave, and no stranger's words
    assert "evil-words" in pip.run(both | {"marked": True})
    assert levels(pip) == [STRANGER, GIVEN, GIVEN]


def test_a_folder_hz_cannot_see_all_of_is_read_only_when_marked_is_said(pip, monkeypatch, garden):  # noqa: F811
    from heinzel.modules.heinzel import _space_record

    (garden / "more.txt").write_text("tulips")
    give(monkeypatch, garden, change=True)
    monkeypatch.setattr(_space_record, "MOST_SEEN", 1)
    closed, asked = pip.runs(
        one("cat bed.txt", folder=str(garden)), one("cat bed.txt", folder=str(garden), marked=True)
    )
    assert "Too many files in this folder" in closed
    assert "roses" in asked


def test_who_only_reads_a_folder_takes_no_copy_from_one_that_changes_it(pip, monkeypatch, garden, woken):  # noqa: F811
    give(monkeypatch, garden, change=True)
    line = (
        "touch began.txt; until [ -e go.txt ]; do sleep 0.1; done; echo tulips > new.txt; echo x > done.txt; sleep 60"
    )
    [command] = ids(pip.run(one(line, folder=str(garden), background=True)))
    mine = pip.session
    (garden / "new.txt").write_text("by hand")  # its person writes this while the command runs
    another(pip, "Tom")
    give(monkeypatch, garden, change=False)
    pip.run(one("cat new.txt", folder=str(garden)))
    (garden / "go.txt").touch()
    wait_for(garden / "done.txt")
    pip.session = mine
    with pip.user.local("web-session"):
        pip.commands.stop(command)
        record = pip.commands.record(garden)
        record.look()
        [changed] = [each for each in record.changes() if (each.path, each.what) == ("new.txt", "changed")]
        pip.commands.restore(changed.number, garden)
    assert (garden / "new.txt").read_text() == "by hand"
