"""With commands switched off a Heinzel still makes and changes files where it may, and its person can go back."""

import pytest

from heinzel import CurrentUser
from heinzel.modules.heinzel import _commands, _thing_models
from tests.unit.modules.heinzel_made_files_test import garden  # noqa: F401 - a fixture
from tests.unit.modules.heinzel_make_picture_test import Pip, photo
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "no_commands"), on_a_mac]


@pytest.fixture
def no_commands(monkeypatch):
    monkeypatch.setattr(_commands, "users_feature_enabled", lambda _name: False)
    monkeypatch.setattr(_thing_models, "users_feature_enabled", lambda _name: True)


@pytest.fixture
def pip(make_kernel) -> Pip:
    kernel = make_kernel(builtins=True)
    return Pip(kernel, kernel.resolve(CurrentUser))


def test_in_a_folder_to_change_a_file_is_made_and_changed_and_a_picture_gets_one_beside_it(pip, garden):  # noqa: F811
    before = photo(400, 300)
    (garden / "bed.jpg").write_bytes(before)
    with pip.user.local("web-session"):
        pip.journal.give(str(garden), change=True)

    pip.does("Say hello", "file_make", {"name": "hello.txt", "content": "hello", "folder": "Garden"})
    [new] = pip.made()
    assert (garden / "hello.txt").read_text() == "hello\n"
    assert (new.what, new.can_undo, pip.saved(new)) == ("made", False, b"hello\n")

    swap = {"file": "Garden", "path": "plan.txt", "replace": [{"old": "roses", "new": "tulips"}]}
    pip.does("Tulips", "file_make", swap)
    [changed] = pip.made()
    assert (garden / "plan.txt").read_text() == "tulips\n"
    assert (changed.what, changed.can_undo, pip.saved(changed)) == ("changed", True, b"tulips\n")
    assert pip.through("made-undo", made=changed.id).undone
    assert (garden / "plan.txt").read_text() == "roses\n"

    pip.does("Grey", "picture_change", {"file": "Garden", "path": "bed.jpg", "steps": [{"do": "gray"}]})
    [picture] = pip.made()
    assert (garden / "bed.jpg").read_bytes() == before
    assert (picture.what, picture.can_undo) == ("made", False)
    assert (garden / picture.name).read_bytes() == pip.saved(picture)


@pytest.mark.parametrize(
    "where",
    [
        {"file": "plan.txt", "folder": "Garden"},  # as Haiku says it
        {"file": "Garden", "path": "plan.txt", "folder": "Garden"},
        {"file": "Garden/plan.txt"},
        {"file": "plan.txt", "folder": "Garden", "name": "plan.txt"},
    ],
)
def test_a_file_of_a_given_folder_is_found_however_it_is_named(pip, garden, where):  # noqa: F811
    (garden / "bed.jpg").write_bytes(photo(400, 300))
    with pip.user.local("web-session"):
        pip.journal.give(str(garden), change=True)
    [said] = pip.does("Tulips", "file_make", {**where, "replace": [{"old": "roses", "new": "tulips"}]})
    assert said["is in"] == "Garden/plan.txt"
    assert "undo" in said["for your person"]
    assert sorted(each.name for each in garden.iterdir()) == ["bed.jpg", "plan.txt"]
    assert (garden / "plan.txt").read_text() == "tulips\n"
    [turned] = pip.does(
        "Turn it", "picture_change", {"file": "bed.jpg", "folder": "Garden", "steps": [{"do": "turn", "degrees": 90}]}
    )
    assert turned["is in"].startswith("Garden/bed")
    assert turned["is in"] != "Garden/bed.jpg"


def test_a_new_file_in_a_folder_used_for_the_first_time_is_told_as_new(pip, garden):  # noqa: F811
    with pip.user.local("web-session"):
        pip.journal.give(str(garden), change=True)
    [said] = pip.does("Say hello", "file_make", {"name": "hello.txt", "content": "hello", "folder": "Garden"})
    assert "note" not in said
    assert "undo" not in said["for your person"]


def test_a_file_that_is_nowhere_is_told_with_the_folders_to_look_in(pip, garden):  # noqa: F811
    with pip.user.local("web-session"):
        pip.journal.give(str(garden), change=True)
    [said] = pip.does("Tulips", "file_make", {"file": "none.txt", "replace": [{"old": "a", "new": "b"}]})
    assert "“Garden”" in said


def test_an_earlier_version_comes_back(pip):
    for words in ("one", "two"):
        there = {"file": "list.txt"} if words == "two" else {}
        pip.does(words, "file_make", {"name": "list.txt", "content": words, **there})
    [made] = pip.made()
    first = next(each for each in made.versions if each.number == 1)
    assert pip.through("made-back", made=first.id).now
    assert pip.there["list.txt"] == b"one\n"
