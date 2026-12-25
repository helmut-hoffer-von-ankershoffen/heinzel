"""Folders are compared by what they are: another spelling of a folder is the same folder."""

import sys
import unicodedata
from pathlib import Path

import pytest

from heinzel.modules.work._folders import DATA_VOLUME, disk_kind, disk_path, within

pytestmark = pytest.mark.unit


def spelled(folder: Path, other: str | Path) -> Path:
    """Another spelling of a folder; the test is skipped where the disk takes it for another folder."""
    path = folder.parent / other
    if not (path.exists() and path.samefile(folder)):
        pytest.skip("on this disk that is another folder")
    return path


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A folder as the disk writes it, with some in it."""
    (tmp_path / "Tools/deep").mkdir(parents=True)
    (tmp_path / "Tools-2").mkdir()
    (tmp_path / "config").mkdir()
    return disk_path(tmp_path)


def test_a_folder_is_within_itself_and_those_above(root):
    tools = root / "Tools"
    assert [within(inner, tools) for inner in (tools, tools / "deep", tools / "later/deeper")] == [True] * 3
    assert [within(inner, tools) for inner in (root, root / "Tools-2", root / "later")] == [False] * 3
    assert within(root, Path("/"))


@pytest.mark.parametrize("other", ["tools", "TOOLS"])
def test_other_letters_are_the_same_folder(root, other):
    tools = root / "Tools"
    same = spelled(tools, other)
    assert within(tools / "deep", same)
    assert within(same / "deep", tools)
    assert within(same / "later", tools)
    assert disk_path(same / "DEEP") == tools / "deep"


def test_letters_the_disk_takes_for_others_are_the_same_folder(root):
    same = spelled(root / "config", "con\N{LATIN SMALL LIGATURE FI}g")
    assert within(same, root / "config")
    assert disk_path(same) == root / "config"


def test_the_data_volume_shows_the_same_folders_and_holds_all_of_them(root):
    tools = root / "Tools"
    same = spelled(tools, DATA_VOLUME / tools.relative_to("/"))
    assert within(same / "deep", tools)
    assert within(tools / "deep", same)
    assert disk_path(same) == tools
    for above in (DATA_VOLUME, DATA_VOLUME.parent, DATA_VOLUME.parent.parent):
        assert within(tools, above)


@pytest.mark.parametrize(
    ("later", "other"),
    [
        ("later", "later"),
        ("later", "LATER"),
        ("sp\N{LATIN SMALL LETTER A WITH DIAERESIS}ter", "SPA\N{COMBINING DIAERESIS}TER"),
        (".config", ".CON\N{LATIN SMALL LIGATURE FI}G"),
        (".kube", ".\N{KELVIN SIGN}ube"),
        ("later/deep", "Later/Deep"),
    ],
)
def test_a_folder_that_is_not_there_yet_is_known_by_its_name_as_a_disk_compares_it(root, later, other):
    assert within(root / other, root / later)
    assert within(root / other / "inner", root / later)
    assert not within(root / f"{other}-2", root / later)
    assert not within((root / other).parent, root / later)
    assert not within(root / "Tools" / other, root / later)


def test_a_folder_that_came_in_between_is_known_by_its_name_too(root):
    """One comparison may see it and the next one not: then its place and name decide."""
    (root / unicodedata.normalize("NFD", "sp\N{LATIN SMALL LETTER A WITH DIAERESIS}ter")).mkdir()
    assert within(
        root / "sp\N{LATIN SMALL LETTER A WITH DIAERESIS}ter/inner",
        root / "SP\N{LATIN CAPITAL LETTER A WITH DIAERESIS}TER",
    )


def test_the_disks_path_has_no_links_and_no_dots(root):
    (root / "link").symlink_to(root / "Tools")
    assert disk_path(root / "link/../Tools/deep/..") == root / "Tools"
    with pytest.raises(FileNotFoundError):
        disk_path(root / "none")


def test_macos_says_what_kind_of_disk_a_folder_is_on(root):
    if sys.platform != "darwin":
        assert disk_kind(root) == ""
        return
    assert (disk_kind(root), disk_kind(Path("/")), disk_kind(Path("/dev"))) == ("apfs", "apfs", "devfs")
    with pytest.raises(OSError, match="No such file"):
        disk_kind(root / "none")
