"""A stranger's words in a given folder are heard as such, whichever tool reads the file (ADR 0236)."""

import pytest

from heinzel import CurrentUser
from heinzel.modules.heinzel import _commands
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._space_record import GIVEN, STRANGER, from_the_web
from tests.unit.modules.heinzel_made_files_test import garden  # noqa: F401 - a fixture
from tests.unit.modules.heinzel_make_where_test import NEW, Where
from tests.unit.modules.heinzel_make_without_commands_test import no_commands  # noqa: F401 - a fixture
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "no_commands"), on_a_mac]


@pytest.fixture
def pip(make_kernel) -> Where:
    kernel = make_kernel(builtins=True)
    return Where(kernel, kernel.resolve(CurrentUser))


@pytest.mark.parametrize(
    ("name", "asked"),
    [
        ("file_read", {"path": "EVIL.txt"}),
        ("file_find", {"words": ["tulips"]}),
        ("file_find", {"words": ["evil"]}),  # a name is its writer's words too
    ],
)
@pytest.mark.parametrize("noted", [False, True])
def test_who_reads_or_finds_a_strangers_words_in_a_folder_has_heard_them(
    pip,
    garden,  # noqa: F811
    name,
    asked,
    noted,
):
    folder = pip.give(garden)
    if noted:
        with pip.user.local("web-session"):
            record = Commands(pip.kernel, pip.crud, pip.session).record(garden)
            record.placed("evil.txt", b"tulips, says a page", _commands.Whose(pip.session, "", ""), outside=STRANGER)
    else:
        (garden / "evil.txt").write_text("tulips, says a page")
        with (garden / "evil.txt").open("rb+") as file:
            assert from_the_web(file.fileno())
    asked_last = pip.says("Look", folder, calls=[(name, {"file": folder, **asked}), ("file_make", NEW)])[-1]
    made = str([part.content for part in asked_last if part.part_kind == "tool-return"][-1])
    assert "After a stranger's words" in made
    assert not (garden / "new.txt").exists()


def test_a_plain_file_of_a_folder_marks_no_stranger(pip, garden):  # noqa: F811
    folder = pip.give(garden)
    pip.says("Look", folder, calls=[("file_read", {"file": folder, "path": "plan.txt"}), ("file_make", NEW)])
    assert (garden / "new.txt").exists()


def test_a_copy_to_work_on_keeps_the_mark_the_file_carries(pip, garden, monkeypatch):  # noqa: F811
    monkeypatch.setattr(_commands, "users_feature_enabled", lambda _name: True)
    with (garden / "plan.txt").open("rb+") as file:
        assert from_the_web(file.fileno())
    (garden / "own.txt").write_text("mine")
    with pip.user.local("web-session"):
        folder = pip.journal.give(str(garden), change=False).file
    calls = [("file_work", {"file": folder, "path": name}) for name in ("plan.txt", "own.txt")]
    asked = pip.says("Change them", folder, calls=calls)
    said = [str(part.content) for part in asked[-1] if part.part_kind == "tool-return"]
    assert ["marked: true" in each for each in said] == [True, False]
    with pip.user.local("web-session"):
        record = Commands(pip.kernel, pip.crud, pip.session).record()
        assert (record.mark_of("plan.txt"), record.mark_of("own.txt")) == (STRANGER, GIVEN)
