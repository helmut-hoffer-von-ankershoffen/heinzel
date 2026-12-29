"""`hz heinzel bundle-check`: what a person hears about a folder, and that no agent asks for them (ADR 0218)."""

import pytest

from heinzel import HeinzelError
from heinzel.heads._exposure import exposed
from heinzel.modules.heinzel import _thing_folder
from tests.unit.modules.heinzel_note_operations_test import HELMI, book, kernel, through  # noqa: F401 - fixtures

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.fixture
def home(tmp_path, monkeypatch):
    place = (tmp_path / "home").resolve()
    (place / "Garden").mkdir(parents=True)
    monkeypatch.setattr(_thing_folder, "_home", lambda: place)
    return place


def test_the_notes_themselves_can_be_checked(through, book):  # noqa: F811
    with pytest.raises(HeinzelError, match="no folder “Notes” yet"):
        through("bundle-check", folder="Notes")
    book.make(HELMI, "Nele", "My sister.")
    seen = through("bundle-check", folder="Notes")
    assert (seen.conformant, seen.version, seen.concepts, seen.findings) == (True, "0.3", 1, [])


def test_a_folder_is_checked_by_its_whole_path_and_nothing_changes(through, home):  # noqa: F811
    (home / "Garden" / "bed.md").write_text("---\ntype: [\n---\n")
    seen = through("bundle-check", folder=str(home / "Garden"))
    assert (seen.conformant, seen.folder) == (False, str(home / "Garden"))
    assert [(each.file, each.kind) for each in seen.findings] == [("bed.md", "wrong"), ("index.md", "look")]
    assert [each.name for each in (home / "Garden").iterdir()] == ["bed.md"]


@pytest.mark.parametrize(
    ("folder", "says"),
    [
        ("Garden", "whole path"),
        ("/etc", "home folder only"),
        ("{home}", "whole home folder"),
        ("{home}/.ssh", "stays closed"),
        ("{home}/Garden", "no Markdown file"),
        ("{home}/Gone", "no such folder"),
    ],
)
def test_what_can_not_be_looked_into_is_said(through, home, folder, says):  # noqa: F811
    (home / ".ssh").mkdir()
    with pytest.raises(HeinzelError, match=says):
        through("bundle-check", folder=folder.format(home=home))


def test_no_agent_looks_into_folders_this_way(through, kernel, home):  # noqa: F811
    with pytest.raises(HeinzelError):
        through("bundle-check", caller="agent", folder=str(home / "Garden"))
    assert not [each.name for each in exposed(kernel, "mcp") if "bundle" in each.name]
