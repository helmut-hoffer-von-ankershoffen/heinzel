"""Which file a Heinzel means, and whose words are in it: never another one, never a mark that got lost (ADR 0236)."""

import unicodedata
from pathlib import Path

import pytest

from heinzel import CurrentUser
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._space_record import STRANGER, Whose, from_the_web
from tests.unit.modules.heinzel_made_files_test import garden  # noqa: F401 - a fixture
from tests.unit.modules.heinzel_make_picture_test import Pip
from tests.unit.modules.heinzel_make_without_commands_test import no_commands  # noqa: F401 - a fixture
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "no_commands"), on_a_mac]

SWAP = {"replace": [{"old": "roses", "new": "tulips"}]}
NEW = {"name": "new.txt", "content": "hello", "folder": "Garden"}


class Where(Pip):
    """A Heinzel with folders to look and change."""

    def give(self, folder: Path) -> str:
        with self.user.local("web-session"):
            return self.journal.give(str(folder), change=True).file

    def stranger(self, name: str, folder: Path | None = None) -> None:
        """A file with a stranger's words that hz noted."""
        with self.user.local("web-session"):
            record = Commands(self.kernel, self.crud, self.session).record(folder)
            record.placed(name, b"roses, says a page", Whose(self.session, "", "a page"), outside=STRANGER)

    def makes(self, *calls):
        return self.does("Do it", "file_make", *calls)


@pytest.fixture
def pip(make_kernel) -> Where:
    kernel = make_kernel(builtins=True)
    return Where(kernel, kernel.resolve(CurrentUser))


@pytest.mark.parametrize("given", [False, True])
@pytest.mark.parametrize("asked", ["evil é.txt", unicodedata.normalize("NFD", "Evil é.txt"), "EVIL É.TXT"])
def test_a_name_written_another_way_keeps_the_mark(pip, garden, given, asked):  # noqa: F811
    pip.give(garden)
    pip.stranger("Evil é.txt", garden if given else None)
    where = {"file": "Garden", "path": asked} if given else {"file": asked}
    [copy, there] = pip.makes({**where, **SWAP, "name": "copy.txt", "folder": "Files"}, NEW)
    assert copy["is in"] == "Files/copy.txt"
    assert "After a stranger's words" in there
    assert not (garden / "new.txt").exists()


def test_a_file_hz_has_not_looked_at_brings_the_mark_it_carries(pip, garden):  # noqa: F811
    pip.give(garden)
    with (garden / "plan.txt").open("rb+") as file:
        assert from_the_web(file.fileno())
    [said, there] = pip.makes({"file": "plan.txt", "folder": "Garden", **SWAP}, NEW)
    assert "After a stranger's words" in said
    assert "After a stranger's words" in there
    assert (garden / "plan.txt").read_text() == "roses\n"


def test_a_result_for_the_folder_above_does_not_replace_the_file_below(pip, garden):  # noqa: F811
    (garden / "beds").mkdir()
    (garden / "beds" / "list.txt").write_text("roses\n")
    pip.give(garden)
    [said] = pip.makes({"file": "Garden/beds/list.txt", "folder": "Garden", **SWAP})
    assert said["is in"] == "Garden/list.txt"
    assert (garden / "beds" / "list.txt").read_text() == "roses\n"
    [said] = pip.makes({"file": "beds/list.txt", "folder": "Garden", **SWAP})
    assert said["is in"] == "Garden/beds/list.txt"


def test_a_name_that_is_in_the_chat_and_in_the_folder_is_asked_about(pip, garden):  # noqa: F811
    pip.give(garden)
    file = pip.added("plan.txt", b"roses of the chat\n")
    [said] = pip.does("Do it", "file_make", {"file": "plan.txt", "folder": "Garden", **SWAP}, files=[file])
    assert file in said
    assert "“Garden”" in said
    assert [each.name for each in garden.iterdir()] == ["plan.txt"]
    assert (garden / "plan.txt").read_text() == "roses\n"


def test_files_is_always_the_shared_folder(pip, garden):  # noqa: F811
    theirs = garden.parent / "Files"
    theirs.mkdir()
    (theirs / "report.txt").write_text("roses, my own\n")
    (pip.files / "report.txt").write_text("roses\n")
    pip.give(theirs)
    for where in ({"file": "Files/report.txt"}, {"file": "report.txt", "folder": "Files"}, {"file": "report.txt"}):
        (pip.files / "report.txt").write_text("roses\n")
        [said] = pip.makes({**where, **SWAP})
        assert said["is in"] == "Files/report.txt"
        assert pip.there["report.txt"] == b"tulips\n"
        assert (theirs / "report.txt").read_text() == "roses, my own\n"
    assert str(theirs) in pip.schemas["file_make"]
    pip.makes({"file": str(theirs / "report.txt"), **SWAP})
    assert (theirs / "report.txt").read_text() == "tulips, my own\n"


def test_two_folders_of_one_name_are_asked_about(pip, garden):  # noqa: F811
    other = garden.parent / "Old" / "Garden"
    other.mkdir(parents=True)
    pip.give(garden)
    pip.give(other)
    for call in ({"file": "Garden/plan.txt", **SWAP}, NEW):
        [said] = pip.makes(call)
        assert str(garden) in said
        assert str(other) in said
    [said] = pip.makes({"file": str(garden / "plan.txt"), **SWAP})
    assert said["is in"] == "Garden/plan.txt"


@pytest.mark.parametrize("where", [{"file": "Garden/", "path": "plan.txt"}, {"file": "garden", "path": "/PLAN.txt"}])
def test_a_folder_may_be_written_with_a_slash_or_other_letters(pip, garden, where):  # noqa: F811
    pip.give(garden)
    [said] = pip.makes({**where, **SWAP})
    assert said["is in"] == "Garden/plan.txt"


@pytest.mark.parametrize(
    "where",
    [
        {"file": "~nobody/x"},
        {"file": "Garden/../secret.txt"},
        {"file": "../secret.txt", "folder": "Garden"},
        {"file": "Garden", "path": "../secret.txt"},
        {"file": "link.txt", "folder": "Garden"},
        {"file": "plan.txt", "folder": "Garden/.."},
    ],
)
def test_no_way_leads_out_of_the_folder(pip, garden, where):  # noqa: F811
    (garden.parent / "secret.txt").write_text("roses\n")
    (garden / "link.txt").symlink_to(garden.parent / "secret.txt")
    pip.give(garden)
    [said] = pip.makes({**where, **SWAP})
    assert isinstance(said, str)
    assert said.startswith("Not done")
    assert (garden.parent / "secret.txt").read_text() == "roses\n"
    assert not pip.there
