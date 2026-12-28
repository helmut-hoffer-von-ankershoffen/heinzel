"""What another Mac says about a file is looked at before any of it is used (ADR 0246)."""

import pytest
from pydantic import ValidationError

from heinzel.modules.heinzel._between_files import FileState, believed, may_go, told
from heinzel.modules.heinzel._file_versions import Entry, beside
from heinzel.modules.heinzel._space_record import STRANGER

pytestmark = pytest.mark.unit

MAC, HASH = "a" * 32, "b" * 64


def state(**other):
    fields = {"path": "in/a.txt", "version": {MAC: 1}, "sha256": HASH, "size": 3, "at": 5.0, "mac": MAC, "by": "Mini"}
    return fields | other


def test_what_one_mac_tells_is_what_the_other_gets():
    entry = Entry("in/Grüße.txt", {MAC: 2, f"={MAC}": 1}, HASH, 3, 5.5, MAC, "the Mini", 1)
    assert believed(FileState.model_validate_json(told(entry).model_dump_json()), now=6.0) == entry


@pytest.mark.parametrize(
    "path",
    [
        "/etc/hosts",
        "../a.txt",
        "in/../../a.txt",
        "in//a.txt",
        "./a.txt",
        " /a.txt",
        ".ssh/config",
        "in/.hidden",
        "Library/a.txt",
        "in/LIBRARY/a.txt",
        "a\\b.txt",
        "a\nb.txt",
        "a\x00.txt",
        "a\u202etxt.exe",
        "a\u200b.txt",
        "a" * 250,
        "/".join(["a"] * 20),
    ],
)
def test_a_path_that_leads_elsewhere_or_hides_something_is_refused(path):
    assert not may_go(path)
    assert believed(FileState(**state(path=path)), now=6.0) is None


@pytest.mark.parametrize("path", ["a.txt", "Bücher/Bu\u0308cher.txt", "in/a b (1).txt", "家/本.txt"])
def test_plain_names_may_go(path):
    assert may_go(path)


@pytest.mark.parametrize("by", ["../../Mini", "a/b", "", "\u202eMini", "x" * 200])
def test_the_name_of_a_mac_never_makes_another_folder(by):
    entry = believed(FileState(**state(by=by)), now=6.0)
    assert entry is not None
    second = beside(entry)
    assert second.startswith("in/a (from ")
    assert second.count("/") == 1
    assert may_go(second)


@pytest.mark.parametrize(
    "wrong",
    [
        {"version": {}},
        {"version": {MAC: 0}},
        {"version": {MAC: 2**41}},
        {"version": {"../x": 1}},
        {"version": {f"{number:032x}": 1 for number in range(65)}},
        {"sha256": "b" * 63},
        {"size": -1},
        {"at": -1.0},
        {"at": float("inf")},
        {"mac": "somebody"},
    ],
)
def test_numbers_and_hashes_have_their_bounds(wrong):
    with pytest.raises(ValidationError):
        FileState(**state(**wrong))


def test_a_file_from_the_future_or_a_deleted_one_with_a_size_is_refused():
    assert believed(FileState(**state(at=1_000.0)), now=6.0) is None
    assert believed(FileState(**state(sha256=None, size=3)), now=6.0) is None
    assert believed(FileState(**state(sha256=None, size=0)), now=6.0) is not None


@pytest.mark.parametrize("mark", [-1, 3, 99])
def test_a_mark_nobody_knows_counts_as_a_strangers(mark):
    assert believed(FileState(**state(mark=mark)), now=6.0).mark == STRANGER
    fields = state()
    assert "mark" not in fields
    assert believed(FileState(**fields), now=6.0).mark == STRANGER
