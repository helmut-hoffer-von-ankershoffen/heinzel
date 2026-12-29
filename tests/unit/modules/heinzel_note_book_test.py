"""The notes of a person as files: written, renamed, deleted, brought back, and found again (ADR 0218)."""

import contextlib
import os
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from heinzel import CallIdentity, CurrentUser, HeinzelError, Principal, Settings
from heinzel.modules.heinzel import _note_book, _note_index
from heinzel.modules.heinzel._models import HeinzelSettings
from heinzel.modules.heinzel._note_book import ChangedMeanwhileError, NoteBook, ThereAlreadyError
from heinzel.modules.heinzel._note_change import Change
from heinzel.modules.heinzel._note_erase import drop
from heinzel.modules.heinzel._note_folder import RESERVED
from heinzel.modules.heinzel._note_index import FolderGoneError
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark, Whose
from heinzel.modules.heinzel._note_text import words_of
from heinzel.modules.heinzel._shared_space import shared_folder
from heinzel.testing import process_hang, scaled

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

HELMI = Whose(NoteBy(heinzel="hz-1", name="Helmi", turn="t-1"))
ME = Whose(NoteBy())


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


@pytest.fixture
def book(kernel):
    name = kernel.settings.state_dir / "heinzel" / "workspace-name"
    name.parent.mkdir(parents=True, exist_ok=True)
    name.write_text("larch\n")
    with kernel.resolve(CurrentUser).local("cli"):
        yield NoteBook(kernel)


def text_of(book, note):
    with book.looking() as look:
        return book.open(look, note).text


def found(book, words="", **more):
    with book.looking() as look:
        return [hit.note.title for hit in look.search(words_of(words), **more)[1]]


def test_a_note_is_one_markdown_file_in_the_folder_of_this_workspace(book):
    did = book.make(HELMI, "Nele", "My sister. Allergic to nuts. See [[Nele's visit]].", ["family"])
    assert (did.did, did.file, did.missing) == ("made", "larch/Nele.md", ("Nele's visit",))
    raw = (book.folder.root / "larch" / "Nele.md").read_text()
    assert raw.startswith('---\ntype: "Note"\ntitle: "Nele"\ntags: ["family"]\n')
    assert raw.endswith("See [Nele's visit](Nele's%20visit.md).\n")
    assert '"Helmi"' in raw


@pytest.mark.parametrize("name", ["birch", "Larch"])
def test_notes_and_trash_go_on_when_the_workspace_has_another_name(book, kernel, name):
    kept, gone = book.make(HELMI, "Beans", "In May.").note, book.make(HELMI, "Old", "Gone soon.").note
    book.delete(ME, gone)
    (kernel.settings.state_dir / "heinzel" / "workspace-name").write_text(f"{name}\n")
    book = NoteBook(kernel)
    assert book.make(HELMI, "Roses", "See [[Beans]].").file == f"{name}/Roses.md"
    with book.looking() as look:
        assert {note.path for note in look.all()} == {f"{name}/Roses.md", f"{name}/Beans.md"}
    assert book.go_on(HELMI, kept, add="In June, too.").file == f"{name}/Beans.md"
    assert [each.note.title for _, each in book.trash()] == ["Old"]
    assert book.bring_back(ME, gone).file == f"{name}/Old.md"
    assert [each.name for each in book.folder.root.iterdir() if each.is_dir() and each.name[0] != "."] == [name]


def test_a_folder_begun_by_an_early_hz_is_known_by_its_versions(book, kernel):
    """An early hz kept only where the folder is, and not which one of those in it is its own."""
    kept = book.make(HELMI, "Beans", "In May.").note
    theirs = book.folder.root / "oak" / "Peas.md"
    theirs.parent.mkdir()
    theirs.write_text((book.folder.root / "larch" / "Beans.md").read_text().replace(kept, "n-0000000000"))
    (book.own / "folder").write_text(str(book.folder.root))
    (kernel.settings.state_dir / "heinzel" / "workspace-name").write_text("birch\n")
    assert NoteBook(kernel).go_on(HELMI, kept, add="In June, too.").file == "birch/Beans.md"
    assert not (book.folder.root / "larch").exists()
    assert theirs.exists()


def test_an_early_folder_that_can_not_be_told_is_not_guessed(book, kernel):
    book.make(HELMI, "Beans", "In May.")
    (book.folder.root / "oak").mkdir()
    (book.folder.root / "oak" / "Beans.md").write_bytes((book.folder.root / "larch" / "Beans.md").read_bytes())
    (book.own / "folder").write_text(str(book.folder.root))
    (kernel.settings.state_dir / "heinzel" / "workspace-name").write_text("birch\n")
    with pytest.raises(FolderGoneError):
        NoteBook(kernel).make(HELMI, "Roses", "In June.")
    assert {each.name for each in book.folder.root.iterdir() if each.is_dir()} == {"larch", "oak"}


def test_the_folder_of_another_workspace_is_not_taken_for_one_copy_in_it(book, kernel):
    kept = book.make(HELMI, "Beans", "In May.").note
    raw = (book.folder.root / "larch" / "Beans.md").read_text()
    (book.folder.root / "larch").rename(book.folder.root.parent / "away")
    oak = book.folder.root / "oak"
    oak.mkdir()
    for title, note in (("Beans", kept), ("Apples", "n-0000000001"), ("Peas", "n-0000000002")):
        (oak / f"{title}.md").write_text(raw.replace(kept, note))
    (book.own / "folder").write_text(str(book.folder.root))
    (kernel.settings.state_dir / "heinzel" / "workspace-name").write_text("birch\n")
    with pytest.raises(FolderGoneError):
        NoteBook(kernel).make(HELMI, "Roses", "In June.")
    assert [each.name for each in book.folder.root.iterdir() if each.is_dir()] == ["oak"]
    assert {each.name for each in oak.iterdir()} == {"Beans.md", "Apples.md", "Peas.md"}


def test_another_name_never_hides_that_the_folder_is_gone(book, kernel):
    book.make(HELMI, "Beans", "In May.")
    (book.folder.root / "larch").rename(book.folder.root.parent / "away")
    (kernel.settings.state_dir / "heinzel" / "workspace-name").write_text("birch\n")
    with pytest.raises(FolderGoneError):
        NoteBook(kernel).make(HELMI, "Roses", "In June.")


def test_the_folder_follows_the_data_folder_of_hz(book, kernel):
    assert book.folder.root == kernel.settings.data_dir / "Heinzel" / "Notes"
    assert book.own.is_relative_to(kernel.settings.state_dir)


def test_only_an_hz_in_its_usual_place_uses_the_home_folder(kernel, tmp_path, monkeypatch):
    """An hz somebody only tries out has the same home folder, and must not write among the person's own notes."""
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("HZ_DATA_DIR", "HZ_STATE_DIR"):
        monkeypatch.delenv(name, raising=False)
    usual = Settings()
    assert shared_folder(usual) == tmp_path / "Heinzel"
    for name in ("data_dir", "state_dir"):
        moved = usual.model_copy(update={name: tmp_path / "elsewhere"})
        assert shared_folder(moved) == moved.data_dir / "Heinzel"


def test_only_the_setting_puts_it_elsewhere(kernel, monkeypatch, tmp_path):
    monkeypatch.setenv("HZ_HEINZEL__SHARED_FOLDER", str(tmp_path / "vault"))
    assert shared_folder(kernel.settings) == tmp_path / "vault"
    assert "shared_folder" in HeinzelSettings.ignored_in_project


def test_somebody_else_at_the_same_hz_has_notes_of_their_own(book, kernel):
    book.make(HELMI, "Nele", "Nuts")
    user = kernel.resolve(CurrentUser)
    guest = CallIdentity(Principal("u-" + "b" * 32), "api-bearer", "someone", "hz", frozenset({"private:read"}))
    with user.using(guest):
        theirs = NoteBook(kernel)
        assert found(theirs) == []
        assert not theirs.folder.root.is_relative_to(book.folder.root)


def test_a_second_note_of_the_same_name_is_the_first_one(book):
    book.make(HELMI, "Nele", "One")
    with pytest.raises(ThereAlreadyError) as there:
        book.make(HELMI, "nele", "Two")
    assert there.value.note.title == "Nele"


def test_going_on_adds_replaces_and_says_who_had_what_before(book):
    note = book.make(HELMI, "Nele", "Allergic to nuts.").note
    with book.looking() as look:
        before = book.open(look, "Nele").version
    book.go_on(HELMI, note, add="Likes tea.")
    assert text_of(book, note) == "Allergic to nuts.\n\nLikes tea."
    book.go_on(HELMI, note, changes=[Change("tea", "coffee")])
    assert text_of(book, note).endswith("Likes coffee.")
    with pytest.raises(HeinzelError, match="0 times"):
        book.go_on(HELMI, note, changes=[Change("milk", "x")])
    with pytest.raises(ChangedMeanwhileError):
        book.go_on(HELMI, note, text="All new", seen=before)


def test_a_new_title_keeps_the_id_and_mends_the_links(book):
    note = book.make(HELMI, "Nele", "My sister.").note
    book.make(HELMI, "Visit", "[[Nele]] and [[Nele|she]] come.")
    did = book.go_on(HELMI, note, title="Nele Berg")
    assert (did.did, did.note, did.mended) == ("renamed", note, 1)
    assert not (book.folder.root / "larch" / "Nele.md").exists()
    assert text_of(book, "Visit") == "[Nele Berg](Nele%20Berg.md) and [she](Nele%20Berg.md) come."
    assert text_of(book, "Nele") == "My sister."  # the old name still leads to it
    book.go_on(HELMI, note, title="NELE BERG")
    files = {path.name for path in (book.folder.root / "larch").iterdir()}
    assert files - RESERVED == {"NELE BERG.md", "Visit.md"}


def test_undo_goes_back_step_by_step(book):
    note = book.make(HELMI, "Nele", "One").note
    book.go_on(HELMI, note, text="Two", title="Nele Berg")
    book.go_on(HELMI, note, text="Three")
    book.undo(ME, note)
    assert text_of(book, note) == "Two"
    book.undo(ME, note)
    assert text_of(book, note) == "One"
    assert found(book) == ["Nele"]
    assert book.undo(ME, note).did == "away"
    assert found(book) == []


def test_what_a_person_writes_with_an_editor_is_found_and_never_lost(book):
    note = book.make(HELMI, "Nele", "One").note
    file = book.folder.root / "larch" / "Nele.md"
    file.write_text(file.read_text().replace("One", "She sings in a choir."))
    (book.folder.root / "larch" / "Bike.md").write_text("The red one is broken. See [[Nele]].")
    assert found(book, "choir") == ["Nele"]
    assert found(book, "broken") == ["Bike"]
    with book.looking() as look:
        nele = look.by_id(note)
        assert nele.by == NoteBy()
        assert [each.title for each in look.linked_from(nele)] == ["Bike"]
    book.go_on(HELMI, note, text="Written over.")
    assert [(each.text, each.by.name) for each in book.versions.all(note)] == [
        ("One", "Helmi"),
        ("She sings in a choir.", ""),
        ("Written over.", "Helmi"),
    ]
    book.undo(ME, note)
    assert text_of(book, note) == "She sings in a choir."


def test_a_file_hz_can_not_read_stays_as_it_is(book):
    book.make(HELMI, "Nele", "One")
    bad = book.folder.root / "larch" / "Bad.md"
    bad.write_text("---\n: : [\n---\nHi")
    with book.looking() as look:
        assert look.unread() == ["larch/Bad.md"]
    with pytest.raises(HeinzelError):
        book.make(HELMI, "Bad", "New")
    assert bad.read_text() == "---\n: : [\n---\nHi"


def test_deleted_is_out_of_every_list_and_comes_back(book):
    note = book.make(HELMI, "Bike", "Red.", ["things"]).note
    book.make(HELMI, "Garage", "The [[Bike]] is here.")
    book.delete(HELMI, note)
    assert found(book, "red") == []
    assert found(book, tag="things") == []
    assert book.deleted("Bike") is not None
    with pytest.raises(HeinzelError, match="in the trash"):
        text_of(book, "Bike")
    book.make(HELMI, "Bike", "A new one.")
    assert book.bring_back(ME, note).title == "Bike 2"
    assert text_of(book, note) == "Red."


def test_after_thirty_days_it_is_gone_for_good(book):
    note = book.make(HELMI, "Bike", "Red.").note
    book.delete(HELMI, note)
    assert book.tidy(datetime.now(UTC) + timedelta(days=29)) == 0
    assert book.tidy(datetime.now(UTC) + timedelta(days=31)) == 1
    assert book.trash() == []
    assert book.versions.all(note) == []


@pytest.mark.parametrize("goes", ["by a press", "after 30 days"])
def test_a_copy_that_leaves_the_trash_takes_no_version_of_the_note_that_stays(book, kernel, goes):
    note = book.make(HELMI, "Bike", "Red.").note
    book.go_on(HELMI, note, text="Blue.")
    file = book.folder.root / "larch" / "Bike.md"
    raw = file.read_bytes()
    book.delete(HELMI, note)
    file.write_bytes(raw)  # the person puts back a copy they had made
    if goes == "by a press":
        drop(kernel, note)
    else:
        assert book.tidy(datetime.now(UTC) + timedelta(days=31)) == 1
    assert book.trash() == []
    assert [each.text for each in book.versions.all(note)] == ["Red.", "Blue."]
    book.undo(ME, note)
    assert text_of(book, note) == "Red."


@pytest.mark.parametrize("why", ["a file can't be read", "the folder is not there"])
def test_versions_go_with_the_file_in_the_trash_also_when_nobody_could_tell_at_first(book, why):
    gone = book.make(HELMI, "Bike", "Red.").note
    book.make(HELMI, "Other", "Green.")
    book.delete(HELMI, gone)
    own, late = book.folder.root / "larch", datetime.now(UTC) + timedelta(days=31)
    if why == "a file can't be read":
        (own / "Other.md").chmod(0)
        assert book.tidy(late) == 0
        (own / "Other.md").chmod(0o600)
    else:
        own.rename(own.with_name("elsewhere"))
        assert book.tidy(late) == 0
        own.with_name("elsewhere").rename(own)
    assert [each.note.note for _, each in book.trash()] == [gone]  # it waits, and its versions with it
    assert [each.text for each in book.versions.all(gone)] == ["Red."]
    assert book.tidy(late) == 1
    assert (book.trash(), book.versions.all(gone)) == ([], [])


def test_what_the_person_put_into_the_trash_themselves_stays_there(book):
    trash = book.folder.root / ".trash" / book.folder.own
    trash.mkdir(parents=True)
    note = book.make(HELMI, "Bike", "Red.")
    (book.folder.root / note.file).rename(trash / "Bike.md")
    (trash / "My own.md").write_text("Written long ago.")
    for path in trash.iterdir():
        os.utime(path, (1_700_000_000, 1_700_000_000))
    assert {each.note.title for _, each in book.trash()} == {"Bike", "My own"}
    assert book.tidy() == 0
    assert {path.name for path in trash.iterdir()} == {"Bike.md", "My own.md"}
    assert book.versions.all(note.note)


def test_a_copy_from_another_workspace_is_read_and_never_written(book):
    birch = book.folder.root / "birch"
    book.make(HELMI, "Garden", "Ours.")
    birch.mkdir()
    (birch / "Nele.md").write_text("Allergic to nuts. [Garden](Garden.md)")
    with book.looking() as look:
        nele = look.titled("Nele")
        assert (nele.workspace, nele.mark.strangers) == ("birch", True)
    for write in (
        lambda: book.go_on(HELMI, nele.note, add="x"),
        lambda: book.delete(HELMI, nele.note),
        lambda: book.undo(ME, nele.note),
    ):
        with pytest.raises(HeinzelError, match="only read here"):
            write()
    assert book.make(HELMI, "Nele", "Sings.").file == "larch/Nele.md"
    assert (birch / "Nele.md").read_text().startswith("Allergic")


def test_a_folder_that_is_gone_is_not_an_empty_one(book, tmp_path):
    book.make(HELMI, "Nele", "One")
    book.folder.root.rename(tmp_path / "elsewhere")
    with pytest.raises(FolderGoneError), book.looking():
        pass
    (tmp_path / "elsewhere").rename(book.folder.root)
    assert found(book, "one") == ["Nele"]


def test_a_mark_stays_with_the_note(book):
    marked = Whose(NoteBy(heinzel="hz-1", name="Helmi"), NoteMark(private=["mail"], strangers=True))
    note = book.make(marked, "Offer", "From a mail.").note
    book.go_on(HELMI, note, text="Said again.")
    with book.looking() as look:
        assert look.by_id(note).mark == NoteMark(private=["mail"], strangers=True)


@pytest.mark.parametrize("private", [[], ["mail"]])
def test_a_mark_comes_back_with_the_text_it_was_for(book, private):
    marked = Whose(NoteBy(heinzel="hz-1", name="Helmi"), NoteMark(private=private, strangers=True))
    read = NoteMark(private=private)  # that somebody read it makes it no less private
    note = book.make(marked, "Offer", "From a mail.").note

    def mark():
        with book.looking() as look:
            return look.by_id(note).mark

    book.go_on(ME, note, checked=True)
    book.go_on(ME, note, text="My own words.")
    assert book.undo(ME, note).marked is bool(private)
    assert (text_of(book, note), mark()) == ("From a mail.", read), "the person had said that of this text"
    assert book.undo(ME, note).marked is True
    assert (text_of(book, note), mark()) == ("From a mail.", marked.mark), "and has taken it back"
    book.go_on(ME, note, text="My own words.", checked=True)
    assert mark() == read
    book.undo(ME, note)
    assert (text_of(book, note), mark()) == ("From a mail.", marked.mark)


def test_a_link_leads_out_of_nothing(book):
    (book.folder.root / "larch").mkdir(parents=True, exist_ok=True)
    (book.folder.root / "larch" / "Out.md").symlink_to("/etc/hosts")
    assert found(book) == []
    with pytest.raises(HeinzelError, match="is there already"):
        book.make(HELMI, "../../Out", "Hi")
    assert book.make(HELMI, "../../In", "Hi").file == "larch/In.md"


def test_near_goes_along_the_links_both_ways(book):
    book.make(HELMI, "Nele", "My sister.")
    book.make(HELMI, "Visit", "[[Nele]] comes; see [[Cake]].")
    book.make(HELMI, "Cake", "Without nuts.")
    book.make(HELMI, "Bike", "Red.")
    with book.looking() as look:
        nele = look.titled("Nele")
        assert [(hit.note.title, hit.steps) for hit in look.search(near=(nele, 2))[1]] == [("Visit", 1), ("Cake", 2)]


def test_a_damaged_index_is_made_anew(book):
    book.make(HELMI, "Nele", "Nuts")
    (book.own / "index.sqlite").write_bytes(b"not a database" * 100)
    for ending in ("-wal", "-shm"):
        (book.own / f"index.sqlite{ending}").unlink(missing_ok=True)
    assert found(book, "nuts") == ["Nele"]


def test_an_index_in_use_is_not_taken_for_a_damaged_one(book, monkeypatch):
    """Whoever deletes it under another one who has it open can end hz: the memory that one reads is gone."""
    book.make(HELMI, "Nele", "Nuts")
    file = book.own / "index.sqlite"
    file.unlink()
    monkeypatch.setattr(_note_index, "_WAIT", 0.05)
    with contextlib.closing(sqlite3.connect(file, isolation_level=None)) as other:
        other.execute("CREATE TABLE theirs(x)")
        other.execute("BEGIN")
        other.execute("SELECT * FROM theirs").fetchall()
        before = file.stat().st_ino
        with pytest.raises(HeinzelError, match="in use; try again"):
            found(book, "nuts")
        assert file.stat().st_ino == before
    assert found(book, "nuts") == ["Nele"]


def test_those_who_open_the_index_at_once_do_it_one_after_the_other(book, monkeypatch):
    book.make(HELMI, "Nele", "Nuts")
    (book.own / "index.sqlite").unlink()
    inside, most, begin = [], [], threading.Barrier(4)
    set_up = _note_index._set_up

    def slowly(db):
        inside.append(1)
        most.append(len(inside))
        time.sleep(scaled(0.02))
        set_up(db)
        inside.pop()

    def looks():
        begin.wait(process_hang())
        with book.index.looking() as look:
            return [note.title for note in look.all()]

    monkeypatch.setattr(_note_index, "_set_up", slowly)
    with ThreadPoolExecutor(4) as pool:
        titles = [each.result(process_hang()) for each in [pool.submit(looks) for _ in range(4)]]
    assert titles == [["Nele"]] * 4
    assert most == [1] * 4


def test_of_those_who_look_first_one_remembers_which_folder_it_is(book, monkeypatch):
    book.make(HELMI, "Nele", "Nuts")
    (book.own / "folder").unlink()
    wrote, begin = [], threading.Barrier(4)
    write = _note_index.private_write

    def slowly(path, text):
        wrote.append(path.name)
        time.sleep(scaled(0.05))
        write(path, text)

    def looks():
        begin.wait(process_hang())
        with book.index.looking() as look:
            return len(list(look.all()))

    monkeypatch.setattr(_note_index, "private_write", slowly)
    with ThreadPoolExecutor(4) as pool:
        assert [each.result(process_hang()) for each in [pool.submit(looks) for _ in range(4)]] == [1] * 4
    assert wrote == ["folder"]


def test_an_index_that_somebody_made_anew_meanwhile_stays(book, monkeypatch):
    book.make(HELMI, "Nele", "Nuts")
    file, made = book.own / "index.sqlite", []
    set_up = _note_index._set_up

    def damaged_once(db):
        if not made:
            file.with_name("new").write_bytes(b"")
            file.with_name("new").replace(file)
            made.append(file.stat().st_ino)
            msg = "database disk image is malformed"
            raise sqlite3.DatabaseError(msg)
        set_up(db)

    monkeypatch.setattr(_note_index, "_set_up", damaged_once)
    assert found(book, "nuts") == ["Nele"]
    assert made == [file.stat().st_ino]


def test_somebody_else_who_writes_for_too_long(book, monkeypatch):
    monkeypatch.setattr(_note_book, "_WAIT", 0.05)
    with book.writing(), pytest.raises(HeinzelError, match="Somebody else is writing"):
        book.make(HELMI, "Nele", "One")


def test_one_more_point_stands_right_below_the_others(book):
    note = book.make(ME, "Nele", "My sister.\n\n- No nuts.").note
    book.go_on(ME, note, add="- No celery.")
    book.go_on(ME, note, add="She visits in May.")
    with book.looking() as look:
        assert book.open(look, note).text == "My sister.\n\n- No nuts.\n- No celery.\n\nShe visits in May."


@pytest.fixture
def nudges(book, monkeypatch):
    """How many notes there are at each moment the other Macs are told to look; nobody writes then."""
    told = list[int]()

    class There:
        class rounds:  # noqa: N801 - as the service has it
            @staticmethod
            def nudge() -> None:
                with book.writing():
                    told.append(len(list(book.folder.files())))

    monkeypatch.setattr(_note_book, "between", lambda _kernel: There)
    return told


def test_the_other_macs_hear_of_each_change_once_and_when_all_of_it_is_written(book, nudges):
    nele = book.make(HELMI, "Nele", "My sister.").note
    book.make(HELMI, "Visit", "With [[Nele]].")
    assert nudges == [1, 2]
    book.go_on(ME, nele, title="Nele K.", seen=None, add="Nuts.")  # mends the link in the other note, too
    assert nudges == [1, 2, 2]
    book.delete(ME, nele)
    book.bring_back(ME, nele)
    assert nudges == [1, 2, 2, 1, 2]


def test_nothing_is_told_when_nothing_changed(book, nudges):
    def page():
        return book.page("hz-1", "Helmi", lambda head, _: (head, "I look after the garden."), HELMI, version=False)

    page()
    told = len(nudges)
    assert told == 1
    page()
    text_of(book, "Helmi")
    book.tidy()
    assert len(nudges) == told
