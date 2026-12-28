"""Who changed which shared file, what it was before, and whose words are in it (ADR 0224)."""

import os
import subprocess
import sys
import time

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _space_record as record
from heinzel.modules.heinzel._space_maker import Maker
from heinzel.modules.heinzel._space_record import GIVEN, STRANGER, Page, SpaceRecord, Whose
from heinzel.testing import process_hang

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

PIP = Whose("hz-1", "c-1", "Tidy up")
on_a_mac = pytest.mark.skipif(sys.platform != "darwin", reason="only a Mac's files carry the mark themselves")


@pytest.fixture
def space(tmp_path):
    folder = tmp_path.resolve() / "Files"
    folder.mkdir()
    (folder / "list.md").write_text("milk")
    made = SpaceRecord(folder, tmp_path / "own")
    assert made.look().changes == []  # what was there before is no change of anybody
    return made


def told(looked):
    return [(each.what, each.path, each.before, each.outside, each.whose) for each in looked.changes]


def test_each_change_is_noted_with_who_made_it_and_what_it_was_can_be_brought_back(space):
    files = space.folder
    (files / "list.md").write_text("bread")
    (files / "new").mkdir()
    (files / "new/a.txt").write_text("a")
    assert told(space.look([PIP])) == [("changed", "list.md", True, 0, (PIP,)), ("made", "new/a.txt", False, 0, (PIP,))]
    assert space.look([PIP]).changes == []
    (files / "list.md").unlink()
    [gone] = space.look().changes
    assert (gone.what, gone.size, gone.whose) == ("removed", None, ())
    changed = next(each for each in space.changes() if each.what == "changed")
    space.restore(changed.number)
    assert (files / "list.md").read_text() == "milk"
    space.restore(gone.number)
    assert (files / "list.md").read_text() == "bread"
    assert [each.path for each in space.changes()][:2] == ["list.md", "list.md"]


@on_a_mac
def test_the_copy_of_a_locked_file_goes_when_nobody_needs_it_any_more(space):
    locked = space.folder / "locked.txt"
    locked.write_text("larch")
    os.chflags(locked, 2)  # `uchg`: neither changed nor removed
    space.look([PIP])
    [first] = [each for each in (space._own / "copies").iterdir() if each.read_text() == "larch"]
    os.chflags(locked, 0)
    locked.unlink()
    [gone] = [each for each in space.look([PIP]).changes if each.what == "removed"]
    with space._list() as db:
        db.execute("UPDATE changes SET at = 0 WHERE number = ?", (gone.number,))
    space.look([PIP])
    (space.folder / "new.txt").write_text("x")
    space.look([PIP])
    assert not first.exists()


def test_the_list_shows_the_mark_a_file_has_since_a_change(space):
    (space.folder / "list.md").write_text("evil")
    [changed] = space.look([PIP], outside=STRANGER).changes
    assert [each.outside for each in space.changes()] == [changed.outside] == [STRANGER]
    assert [each.change.outside for each in space.files(Page(9))] == [STRANGER]
    assert space.states(changed.number)[0].outside == STRANGER
    space.restore(changed.number)
    assert (space.folder / "list.md").read_text() == "milk"
    # hz stays careful with that place: a stranger's words were in it.
    assert [each.outside for each in space.changes()] == [space.mark_of("list.md"), STRANGER] == [STRANGER, STRANGER]


def test_a_list_from_before_the_second_mark_is_read_and_goes_on(space):
    """Its lines have only the mark of before; what the file was after is told by the next line, or by the file."""
    (space.folder / "list.md").write_text("evil")
    (space.folder / "web.txt").write_text("evil too")
    space.look([PIP], outside=STRANGER)
    (space.folder / "list.md").unlink()
    space.look([PIP])
    with space._list() as db:
        db.execute("ALTER TABLE changes DROP COLUMN since")
    assert {(each.what, each.path, each.outside) for each in space.changes()} == {
        ("changed", "list.md", STRANGER),
        ("made", "web.txt", STRANGER),
        ("removed", "list.md", STRANGER),
    }
    (space.folder / "new.txt").write_text("x")
    space.look([PIP], outside=GIVEN)
    assert [(each.change.path, each.change.outside) for each in space.files(Page(9))] == [
        ("new.txt", GIVEN),
        ("list.md", STRANGER),
        ("web.txt", STRANGER),
    ]


@on_a_mac
def test_what_was_written_while_a_marked_file_came_in_gets_its_mark(space):
    began = time.time()
    (space.folder / "mine.txt").write_text("x")
    space.look([PIP])
    assert space.worst_since(began) == 0
    hidden = space.folder / ".page"
    hidden.write_text("evil")
    subprocess.run(
        ["/usr/bin/xattr", "-w", "com.apple.quarantine", "0081;0;Safari;", str(hidden)],
        check=True,
        timeout=process_hang(),
    )
    (space.folder / "copy.txt").write_text("evil")
    [copy] = space.look([PIP]).changes
    assert (copy.path, copy.outside, space.worst_since(began)) == ("copy.txt", STRANGER, STRANGER)
    later = time.time()
    (space.folder / "own.txt").write_text("y")
    [own] = space.look([PIP]).changes
    assert (own.outside, space.worst_since(later)) == (0, 0)


def test_a_file_that_went_with_its_folder_comes_back_with_it(space):
    (space.folder / "a/b").mkdir(parents=True)
    (space.folder / "a/b/c.txt").write_text("deep")
    space.look()
    subprocess.run(["/bin/rm", "-r", str(space.folder / "a")], check=True, timeout=process_hang())
    [gone] = space.look([PIP]).changes
    space.restore(gone.number)
    assert (space.folder / "a/b/c.txt").read_text() == "deep"


def test_what_only_was_touched_is_no_change_and_a_change_with_the_old_time_is_one(space):
    file = space.folder / "list.md"
    before = file.stat()
    os.utime(file)
    assert space.look([PIP]).changes == []
    file.write_text("mild")
    os.utime(file, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert [each.what for each in space.look([PIP]).changes] == ["changed"]


def test_a_large_file_and_what_is_hidden(space, monkeypatch):
    """A large one is noted and not kept; git's own files are not even noted."""
    monkeypatch.setattr(record, "LARGE", 3)
    (space.folder / ".git").mkdir()
    (space.folder / ".git/HEAD").write_text("ref")
    (space.folder / "big.bin").write_text("large")
    assert told(space.look()) == [("made", "big.bin", False, 0, ())]
    (space.folder / "big.bin").write_text("larger")
    [change] = space.look().changes
    assert not change.before
    with pytest.raises(HeinzelError, match="not kept"):
        space.restore(change.number)


def test_after_thirty_days_only_the_line_is_left_of_it(space, monkeypatch):
    (space.folder / "list.md").write_text("bread")
    space.look()
    assert len(list((space._own / "copies").iterdir())) == 2
    now = record.time.time()
    monkeypatch.setattr(record.time, "time", lambda: now + 31 * 86_400)
    (space.folder / "b").write_text("b")
    space.look()
    assert [(each.path, each.before) for each in space.changes()] == [("b", False), ("list.md", False)]
    assert len(list((space._own / "copies").iterdir())) == 2


def test_a_mark_stays_with_the_file_and_a_whole_folder_is_closed_as_one(space):
    files = space.folder
    (files / "web").mkdir()
    for name in ("web/a", "web/b", "one"):
        (files / name).write_text(name)
    space.look([PIP], outside=STRANGER)
    (files / "photo").write_text("photo")
    space.look([PIP], outside=GIVEN)
    assert space.closed() == (files / "one", files / "photo", files / "web")
    assert space.closed(GIVEN) == (files / "one", files / "web")
    (files / "web/mine").write_text("mine")
    (files / "one").rename(files / "two")
    space.look()
    assert space.closed(GIVEN) == (files / "two", files / "web/a", files / "web/b")
    assert [space.mark_of(name) for name in ("two", "photo", "web/mine", "none")] == [STRANGER, GIVEN, 0, 0]


def test_too_many_marks_close_their_folder_and_never_the_shared_one_itself(space, monkeypatch):
    monkeypatch.setattr(record, "_NAMED", 3)
    (space.folder / "web").mkdir()
    (space.folder / "web/mine").write_text("mine")
    space.look()
    for number in range(4):
        (space.folder / f"web/{number}").write_text("theirs")
    space.look(outside=STRANGER)
    assert space.closed() == (space.folder / "web",)
    for number in range(4):
        (space.folder / f"{number}").write_text("theirs")
    space.look(outside=STRANGER)
    assert space.closed() is None


def test_what_hz_has_not_seen_counts_as_a_strangers(space, monkeypatch):
    monkeypatch.setattr(record, "MOST_SEEN", 2)
    for number in range(4):
        (space.folder / str(number)).write_text("x")
    assert not space.look().whole
    assert space.closed() is None


@on_a_mac
def test_a_file_from_the_web_is_marked_and_a_copy_keeps_the_mark(space):
    files = space.folder
    (files / "letter.pdf").write_text("Dear Ada")
    subprocess.run(
        ["/usr/bin/xattr", "-w", "com.apple.quarantine", "0081;0;Browser;", str(files / "letter.pdf")],
        check=True,
        timeout=process_hang(),
    )
    (files / "plain").write_text("written meanwhile, so it may hold what the letter says")
    space.look([PIP])
    (files / "photo").write_text("photo")
    space.look([PIP])
    (files / "photo").write_text("photo 2")
    space.look([PIP], outside=GIVEN)
    subprocess.run(["/bin/cp", "-p", str(files / "photo"), str(files / "copy")], check=True, timeout=process_hang())
    space.look()
    marks = [space.mark_of(name) for name in ("letter.pdf", "plain", "photo", "copy")]
    assert marks == [STRANGER, STRANGER, GIVEN, GIVEN]


def test_a_link_leads_hz_nowhere(space, tmp_path):
    """Neither when it looks, nor when it brings something back to where a link stands now."""
    away = tmp_path.resolve() / "away"
    away.mkdir()
    (away / "diary").write_text("private")
    (space.folder / "box").mkdir()
    (space.folder / "box/diary").write_text("mine")
    space.look()
    subprocess.run(["/bin/rm", "-r", str(space.folder / "box")], check=True, timeout=process_hang())
    (space.folder / "box").symlink_to(away)
    (space.folder / "file").symlink_to(away / "diary")
    [gone] = space.look([PIP]).changes
    assert (gone.what, gone.path) == ("removed", "box/diary")
    with pytest.raises(HeinzelError, match="can't be brought back"):
        space.restore(gone.number)
    assert (away / "diary").read_text() == "private"
    assert all((space._own / "copies" / name).read_text() != "private" for name in space._names())


def test_the_first_file_of_an_empty_folder_is_a_change_too(tmp_path):
    space = SpaceRecord(tmp_path.resolve() / "Files", tmp_path / "own")
    space.folder.mkdir()
    space.look()
    (space.folder / "a").write_text("a")
    assert [each.path for each in space.look([PIP]).changes] == ["a"]


@pytest.mark.skipif(os.geteuid() == 0, reason="nothing is shut to this user")
def test_a_folder_hz_can_not_see_into_is_closed_and_what_comes_out_of_it_is_marked(space):
    """Neither by its mode nor by its depth can a command hide a stranger's words, and get them back as clean ones."""
    box = space.folder / "box"
    box.mkdir()
    (box / "a").write_text("a")
    space.look()
    (box / "b").write_text("from outside")
    box.chmod(0)
    try:
        assert space.look([PIP], outside=STRANGER).changes == []
        assert space.closed() == (box,)
    finally:
        box.chmod(0o700)
    assert [each.path for each in space.look([PIP]).changes] == ["box/b"]
    assert space.mark_of("box/b") == STRANGER
    deep = space.folder
    here = os.open(deep, os.O_RDONLY)
    for _ in range(5):
        os.mkdir("d" * 250, dir_fd=here)
        below = os.open("d" * 250, os.O_RDONLY, dir_fd=here)
        os.close(here)
        here = below
    os.close(os.open("page", os.O_WRONLY | os.O_CREAT, dir_fd=here))
    os.close(here)
    space.look([PIP], outside=STRANGER)
    assert any("ddd" in each.name for each in space.closed())


def test_who_made_a_file_is_open_where_a_look_did_not_get_to_it(space, monkeypatch):
    files = space.folder
    (files / "box").mkdir()
    (files / "box/a").write_text("a")
    space.look()
    assert space.maker("box/a") == space.maker("list.md") == space.maker("none") == Maker()
    monkeypatch.setattr(record, "MOST_SEEN", 1)
    assert not space.look([PIP]).whole
    unseen = "box/a" if space.maker("list.md") == Maker() else "list.md"
    assert space.maker(unseen) == Maker()  # it is still the very file of before
    (files / unseen).write_text("evil")
    (files / "box/new").write_text("evil")
    assert space.maker(unseen) == space.maker("box/new") == Maker(unsure=True)
    monkeypatch.setattr(record, "MOST_SEEN", 100)
    space.look()
    assert space.maker(unseen) == space.maker("box/new") == Maker(unsure=True)
    (files / unseen).write_text("by hand")
    space.look()
    assert space.maker(unseen) == Maker()
    # what is brought back is as open as it was
    space.restore(space.changes()[0].number)
    assert (files / unseen).read_text() == "evil"
    assert space.maker(unseen) == Maker(unsure=True)


def test_a_file_hz_can_not_tell_about_counts_as_one_a_heinzel_may_have_changed(space, monkeypatch):
    (space.folder / "a").write_text("a")
    space.look()
    assert not space.names_somebody("a")
    monkeypatch.setattr(record, "MOST_SEEN", 1)
    space.look([PIP])
    assert space.names_somebody("a") != space.names_somebody("list.md")  # the one the look did not get to


def test_a_file_that_no_command_could_change_is_its_persons_though_a_look_missed_it(space, monkeypatch):
    (space.folder / "a").write_text("a")
    space.look()
    monkeypatch.setattr(record, "MOST_SEEN", 1)
    space.look()
    for name in ("a", "list.md"):
        (space.folder / name).write_text("by hand")
        assert space.maker(name) == Maker()


@pytest.mark.skipif(os.geteuid() == 0, reason="nothing is shut to this user")
def test_who_made_a_file_is_open_where_hz_can_not_see_into_the_folder(space):
    box = space.folder / "box"
    box.mkdir()
    (box / "a").write_text("a")
    space.look()
    box.chmod(0)
    space.look([PIP])
    box.chmod(0o700)
    assert space.maker("box/a") == Maker()
    (box / "a").write_text("evil")
    (box / "b").write_text("evil")
    assert space.maker("box/a") == space.maker("box/b") == Maker(unsure=True)
