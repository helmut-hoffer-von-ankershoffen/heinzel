"""The list of the shared files says what changed, reads only that, and never takes unread for deleted (ADR 0246)."""

import contextlib
import os
import shutil
import sqlite3
from dataclasses import replace

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _shared_list
from heinzel.modules.heinzel._file_versions import Entry, Outcome, changed_here, settled
from heinzel.modules.heinzel._shared_list import TAG, SharedList
from heinzel.modules.heinzel._space_record import STRANGER

pytestmark = pytest.mark.unit


@pytest.fixture
def files(tmp_path):
    top = tmp_path / "Files"
    top.mkdir()
    return top


@pytest.fixture
def shared(files, tmp_path):
    return SharedList(files, tmp_path / "own" / "files.db", by="the Mini", clock=lambda: 5.0)


def told(looked):
    """Each file, whether it is there, and how often it was changed here."""
    return {each.path: (each.sha256 is not None, sum(each.version.values())) for each in looked.changed}


def test_a_file_is_made_changed_and_deleted_and_each_counts_once(files, shared):
    (files / "a.txt").write_text("one")
    assert told(shared.look()) == {"a.txt": (True, 1)}
    assert told(shared.look()) == {}
    (files / "a.txt").write_text("other")
    assert told(shared.look()) == {"a.txt": (True, 2)}
    (files / "a.txt").unlink()
    assert told(shared.look()) == {"a.txt": (False, 3)}
    assert told(shared.look()) == {}
    (files / "a.txt").write_text("again")
    assert told(shared.look()) == {"a.txt": (True, 4)}


def test_only_what_is_another_on_the_disk_is_read_again(files, shared, monkeypatch):
    for number in range(20):
        (files / f"{number}.txt").write_text(str(number))
    shared.look()
    opened, real = list[str](), SharedList._read
    monkeypatch.setattr(SharedList, "_read", lambda self, path, now: opened.append(path) or real(self, path, now))
    shared.look()
    assert opened == []
    os.utime(files / "3.txt", (1, 1))
    (files / "7.txt").write_text("new")
    assert list(told(shared.look())) == ["7.txt"]  # the other one was only touched
    assert sorted(opened) == ["3.txt", "7.txt"]
    shared.look()
    assert len(opened) == 2


def test_who_asks_gets_only_what_is_new_and_begins_anew_with_another_list(files, shared):
    for name in "abc":
        (files / name).write_text(name)
        shared.look()
    first = shared.since("", 0, most=2)
    assert ([each.path for each in first.entries], first.more) == (["a", "b"], True)
    rest = shared.since(first.name, first.number, first.tags[-TAG:], most=2)
    assert ([each.path for each in rest.entries], rest.more) == (["c"], False)
    assert shared.since(rest.name, rest.number, rest.tags[-TAG:]).entries == []
    (files / "a").write_text("changed")
    shared.look()
    assert [each.path for each in shared.since(rest.name, rest.number, rest.tags[-TAG:]).entries] == ["a"]
    assert len(shared.since("somebody else's", rest.number).entries) == 3


def test_what_cannot_be_read_is_not_deleted(files, shared):
    (files / "in").mkdir()
    (files / "in" / "a.txt").write_text("one")
    (files / "b.txt").write_text("two")
    shared.look()
    (files / "in").chmod(0)
    try:
        looked = shared.look()
        assert (looked.changed, looked.unread) == ([], 1)
    finally:
        (files / "in").chmod(0o700)
    files.rename(files.with_name("away"))
    with pytest.raises(HeinzelError, match="can't be read"):
        shared.look()
    assert shared.entry("b.txt").sha256 is not None


def test_a_folder_that_was_emptied_deletes_nothing(files, shared):
    for number in range(_shared_list.EMPTIED + 1):
        (files / f"{number}.txt").write_text(str(number))
    shared.look()
    for each in files.iterdir():
        each.unlink()
    looked = shared.look()
    assert (looked.emptied, looked.changed) == (True, [])
    (files / "new.txt").write_text("new")
    (files / "0.txt").write_text("0")
    looked = shared.look()  # somebody goes on working in it; the others are still not deleted
    assert (looked.emptied, [each.path for each in looked.changed]) == (True, ["new.txt"])


def test_an_emptied_folder_is_as_before_once_all_are_back(files, shared):
    away = files.with_name("away")
    for number in range(_shared_list.EMPTIED + 1):
        (files / f"{number}.txt").write_text(str(number))
    shared.look()
    files.rename(away)
    files.mkdir()
    assert shared.look().emptied
    files.rmdir()
    away.rename(files)
    assert (shared.look().emptied, shared.look().changed) == (False, [])
    (files / "0.txt").unlink()
    assert told(shared.look()) == {"0.txt": (False, 2)}


def test_the_person_can_say_that_they_are_to_be_deleted(files, shared):
    for number in range(_shared_list.EMPTIED + 1):
        (files / f"{number}.txt").write_text(str(number))
    shared.look()
    for each in files.iterdir():
        each.unlink()
    assert shared.look().emptied
    looked = shared.look(deleted=True)
    assert (looked.emptied, len(looked.changed)) == (False, _shared_list.EMPTIED + 1)
    assert all(each.sha256 is None for each in looked.changed)
    assert not shared.look().emptied


def test_with_too_many_files_nothing_counts_as_deleted(files, shared, monkeypatch):
    for number in range(4):
        (files / f"{number}.txt").write_text(str(number))
    shared.look()
    monkeypatch.setattr(_shared_list, "MOST_NAMES", 2)
    looked = shared.look()
    assert (looked.whole, looked.changed) == (False, [])


def test_nothing_hidden_closed_linked_or_only_in_icloud_is_named(files, shared, tmp_path, monkeypatch):
    (tmp_path / "secret.txt").write_text("secret")
    (files / "link.txt").symlink_to(tmp_path / "secret.txt")
    (files / "linked").symlink_to(tmp_path)
    for closed in (".git", "Library", "node_modules"):
        (files / closed).mkdir()
        (files / closed / "a.txt").write_text("closed")
    (files / ".hidden").write_text("hidden")
    (files / "open.txt").write_text("open")
    (files / "cloud.txt").write_text("cloud")
    away = (files / "cloud.txt").stat().st_ino
    monkeypatch.setattr(_shared_list, "is_here", lambda info: info.st_ino != away)
    looked = shared.look()
    assert (list(told(looked)), looked.unread) == (["open.txt"], 1)


def test_names_a_mac_takes_for_one_are_one_file(files, shared):
    (files / "Offer.txt").write_text("one")
    shared.look()
    (files / "Offer.txt").rename(files / "offer.txt")
    assert told(shared.look()) == {"offer.txt": (True, 2)}
    assert shared.entry("OFFER.TXT").path == "offer.txt"
    assert len(shared.since("", 0).entries) == 1


def test_a_strangers_mark_goes_along_and_stays_with_a_deleted_file(files, tmp_path):
    shared = SharedList(
        files, tmp_path / "files.db", by="the Mini", mark=lambda path: STRANGER if path == "web.txt" else 0
    )
    (files / "web.txt").write_text("from the web")
    (files / "mine.txt").write_text("mine")
    assert {each.path: each.mark for each in shared.look().changed} == {"web.txt": STRANGER, "mine.txt": 0}
    (files / "web.txt").unlink()
    assert [each.mark for each in shared.look().changed] == [STRANGER]


def test_a_file_that_is_being_written_waits_for_the_next_look(files, shared, monkeypatch):
    (files / "a.txt").write_text("half")
    real = _shared_list.mark_on

    def goes_on(file):
        with (files / "a.txt").open("a") as more:
            more.write(" and more")
        return real(file)

    monkeypatch.setattr(_shared_list, "mark_on", goes_on)
    assert (shared.look().changed, shared.look().unread) == ([], 1)
    monkeypatch.setattr(_shared_list, "mark_on", real)
    assert list(told(shared.look())) == ["a.txt"]


class Clock:
    """Each question is a second later."""

    now = 5.0

    def __call__(self) -> float:
        self.now += 1
        return self.now


class Other:
    """Another Mac: what it has, and what it remembers of the tags."""

    def __init__(self) -> None:
        self.files, self.name, self.tags = dict[str, Entry](), "", ""

    def ask(self, shared, *, tags: bool = True) -> dict[str, Entry]:
        """What a visit does; `tags`: whether this Mac was here before. The second files, by path."""
        shared.heard(self.files.values())
        page = shared.since(self.name, len(self.tags) // TAG if tags else 0, self.tags[-TAG:])
        if page.restored:
            assert shared.compare(self.name, 0, self.tags) is not None
            page = shared.since(self.name, len(self.tags) // TAG, self.tags[-TAG:])
        assert not page.restored
        self.tags = (self.tags if page.begins else "") + page.tags
        self.name, beside = page.name, dict[str, Entry]()
        for entry in page.entries:
            done = settled(self.files.get(entry.path), entry)
            self.files[entry.path] = done.here
            if done.beside is not None:
                beside[done.beside.path] = done.beside
        return beside

    def delete(self, path: str, at: float) -> None:
        self.files[path] = changed_here(
            self.files[path], "f" * 32, replace(self.files[path], sha256=None, size=0, at=at)
        )


def by_cp(backup, file):
    file.write_bytes(backup.read_bytes())  # the file keeps its number on the disk


def by_sqlite(backup, file):
    with contextlib.closing(sqlite3.connect(backup)) as old, contextlib.closing(sqlite3.connect(file)) as new:
        old.backup(new)


def as_a_new_file(backup, file):
    file.unlink()
    file.with_name("taken").write_bytes(b"")
    by_cp(backup, file)


@pytest.fixture(params=[by_cp, by_sqlite, as_a_new_file])
def restored(request, files, tmp_path):
    """The list is as it was after the first text; the other Mac has the second and the third, and the tags."""
    own = tmp_path / "own"
    shared, other = SharedList(files, own / "files.db", by="the Mini", clock=Clock()), Other()
    for name in ("a.txt", "b.txt"):
        (files / name).write_text(f"first {name}")
    shared.look()
    other.ask(shared)
    shutil.copy(own / "files.db", tmp_path / "backup")
    for text in ("second", "third"):
        (files / "a.txt").write_text(text)
        shared.look()
        other.ask(shared)
    request.param(tmp_path / "backup", own / "files.db")
    (files / "a.txt").write_text("first a.txt")
    return shared, other


def counted_past(files, shared, *, past: bool):
    """The restored list goes on counting, further than the other Mac knows."""
    for number in range(9 if past else 1):
        (files / "c.txt").write_text(f"since then {number}")
        shared.look()


both_ways = pytest.mark.parametrize("past", [False, True])
asked_before = pytest.mark.parametrize("tags", [True, False])


@both_ways
@asked_before
def test_from_a_backup_what_was_not_touched_since_is_no_new_change(files, restored, past, tags):
    shared, other = restored
    newest = other.files["a.txt"]
    counted_past(files, shared, past=past)
    assert other.ask(shared, tags=tags) == {}
    assert other.files["a.txt"] == newest
    assert settled(shared.entry("a.txt"), newest) == Outcome(newest)


@both_ways
@asked_before
def test_from_a_backup_what_was_written_since_stays_beside_the_other(files, restored, past, tags):
    shared, other = restored
    there = other.files["a.txt"].sha256
    (files / "a.txt").write_text("written since")
    counted_past(files, shared, past=past)
    mine = shared.entry("a.txt").sha256
    beside = other.ask(shared, tags=tags)
    assert {other.files["a.txt"].sha256, *(each.sha256 for each in beside.values())} == {mine, there}


@both_ways
@asked_before
def test_from_a_backup_what_was_deleted_elsewhere_does_not_come_back(files, restored, past, tags):
    shared, other = restored
    other.delete("b.txt", at=7.5)
    counted_past(files, shared, past=past)
    other.ask(shared, tags=tags)
    assert other.files["b.txt"].sha256 is None
    assert settled(shared.entry("b.txt"), other.files["b.txt"]).here.sha256 is None


def test_from_a_backup_what_was_written_since_wins_over_a_deletion(files, restored):
    shared, other = restored
    other.delete("b.txt", at=7.5)
    (files / "b.txt").write_text("written since")
    shared.look()
    other.ask(shared)
    assert other.files["b.txt"].sha256 is not None


@pytest.mark.parametrize("right_again", [False, True])
def test_from_a_backup_a_clock_that_was_set_back_loses_nothing(files, restored, right_again):
    shared, other = restored
    there = other.files["a.txt"]
    shared._clock.now -= 10_000
    (files / "a.txt").write_text("written since")
    shared.look()
    if right_again:
        shared._clock.now += 10_000
    shared.heard([there])  # nobody compared the tags
    done = settled(shared.entry("a.txt"), there)
    assert done.beside is not None
    assert there.sha256 in {done.here.sha256, done.beside.sha256}


def test_who_knows_no_more_than_the_list_changes_nothing(files, shared):
    (files / "a.txt").write_text("one")
    shared.look()
    before = shared.since("", 0)
    assert not shared.heard(before.entries)
    assert shared.compare(before.name, 0, before.tags) == before.number
    assert shared.since("", 0) == before


def test_with_nothing_in_common_it_asks_for_older_tags(files, shared):
    for number in range(4):
        (files / "a.txt").write_text(str(number))
        shared.look()
    page = shared.since("", 0)
    assert len(page.tags) == 4 * TAG
    assert shared.compare(page.name, 2, "x" * 2 * TAG) is None
    assert shared.compare(page.name, 0, page.tags[: 2 * TAG] + "x" * TAG) == 2
    assert shared.since("", 0).name != page.name


def test_no_file_says_it_is_from_the_future(files, shared):
    (files / "a.txt").write_text("one")
    os.utime(files / "a.txt", (4e9, 4e9))
    assert [each.at for each in shared.look().changed] == [5.0]
