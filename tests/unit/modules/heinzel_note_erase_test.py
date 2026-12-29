"""Deleting notes for good: nothing of them stays, nothing else goes, and a crash halfway is finished (ADR 0218)."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel import _note_erase
from heinzel.modules.heinzel._heinzel_delete import HeinzelDeletion
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_erase import (
    DIARY,
    drop,
    erase,
    erase_copies,
    erase_heinzel,
    erase_rest,
    erased,
    notes_of,
)
from heinzel.modules.heinzel._note_folder import RESERVED
from heinzel.modules.heinzel._note_models import NoteBy, Whose
from heinzel.modules.heinzel._note_profile import ABOUT_YOU, Profiles
from heinzel.modules.heinzel._note_text import words_of
from heinzel.modules.heinzel._session_crud import SessionCrud

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

SECRET = "marzipan"
ME = Whose(NoteBy())


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


@pytest.fixture
def helmi(kernel) -> str:
    with kernel.resolve(CurrentUser).local("cli"):
        yield kernel.resolve(SessionCrud).new_chat("create", "Helmi").session_id


@pytest.fixture
def book(kernel, helmi) -> NoteBook:
    return NoteBook(kernel)


def by(session: str) -> Whose:
    return Whose(NoteBy(heinzel=session, name="Helmi"))


def left(book: NoteBook, word: str = SECRET) -> list[str]:
    """Every file of the notes and beside them that still has this word."""
    return [
        str(path)
        for folder in (book.folder.root, book.own)
        for path in folder.rglob("*")
        if path.is_file() and word.encode() in path.read_bytes().lower()
    ]


def filled(kernel, book: NoteBook, session: str) -> tuple[str, str, str]:
    """A page, a diary that stands, and one in the trash, each with an older version that has the word."""
    pages = Profiles(kernel)
    pages.change_section(session, ABOUT_YOU, lambda _: f"- Likes {SECRET}.")
    pages.change_section(session, ABOUT_YOU, lambda _: "- Likes tea.")
    standing = book.make(by(session), "Diary of Helmi, December 2026", f"We ate {SECRET}.", kind=DIARY).note
    book.go_on(ME, standing, text="We ate.", title="My own title")
    away = book.make(by(session), "Diary of Helmi, November 2026", f"No {SECRET}.", kind=DIARY).note
    book.delete(by(session), away)
    return pages.of(session).note, standing, away


def test_the_page_and_the_diary_go_with_every_version_and_nothing_else_does(kernel, book, helmi):
    other = kernel.resolve(SessionCrud).new_chat("another", "Mina").session_id
    Profiles(kernel).refresh(other)
    theirs = book.make(by(other), "Diary of Mina, December 2026", "It rained.", kind=DIARY).note
    shared = book.make(by(helmi), "Nele", "My sister. See [[Helmi]].").note
    ids = filled(kernel, book, helmi)
    before = (book.folder.root / book.folder.own / "Nele.md").read_bytes()
    assert left(book)

    assert set(notes_of(kernel, helmi)) == set(ids)
    assert erase_heinzel(kernel, helmi) == 3

    assert left(book) == []
    assert book.trash() == []
    assert set(erased(kernel)) == set(ids)
    with book.looking() as look:
        assert look.by_id(theirs) is not None
        assert look.by_id(shared) is not None
        assert look.page_of(other) is not None
        assert look.page_of(helmi) is None
        assert look.search(words_of(SECRET))[0] == 0
    assert (book.folder.root / book.folder.own / "Nele.md").read_bytes() == before
    assert erase_heinzel(kernel, helmi) == 0


def test_a_crash_halfway_is_finished_by_the_next_call(kernel, book, helmi, monkeypatch):
    ids = filled(kernel, book, helmi)
    took, real = [], _note_erase._remove

    def once(book_, path):
        if took:
            msg = "the power went"
            raise HeinzelError(msg)
        took.append(path)
        real(book_, path)

    monkeypatch.setattr(_note_erase, "_remove", once)
    with pytest.raises(HeinzelError, match="power"):
        erase_heinzel(kernel, helmi)
    assert erased(kernel) == {}
    monkeypatch.setattr(_note_erase, "_remove", real)
    assert erase_heinzel(kernel, helmi) == 3
    assert left(book) == []
    assert set(erased(kernel)) == set(ids)


def test_versions_that_can_not_be_deleted_are_said_and_tried_again(kernel, book, monkeypatch):
    note = book.make(ME, "Beans", f"In May, with {SECRET}.").note
    with monkeypatch.context() as patched:
        patched.setattr("heinzel.modules.heinzel._note_versions.shutil.rmtree", lambda *_, **__: None)
        with pytest.raises(HeinzelError, match="older versions"):
            erase(kernel, [note])
    assert erased(kernel) == {}
    assert erase(kernel, []) == 1
    assert left(book) == []


def dropped_while_the_index_is_read(kernel, book, monkeypatch) -> str:
    """A note of the trash whose person pressed Delete for good while somebody read the index for too long."""
    note = book.make(ME, "Beans", f"In May, with {SECRET}.").note
    with book.looking() as look:  # a note comes into the index with the next look at the notes
        assert look.search(words_of(SECRET))[0] == 1
    monkeypatch.setattr("heinzel.modules.heinzel._note_index._WAIT", 0.1)
    with closing(sqlite3.connect(book.own / "index.sqlite", isolation_level=None)) as reader:
        reader.execute("BEGIN")
        assert reader.execute("SELECT count(*) FROM notes").fetchone()[0]
        book.delete(ME, note)  # the reader still has it before it
        with pytest.raises(HeinzelError, match="index of the notes is in use"):
            drop(kernel, note)
    assert book.trash() == []
    assert erased(kernel) == {}
    return note


def test_an_index_in_use_is_said_and_the_next_press_goes_on(kernel, book, monkeypatch):
    note = dropped_while_the_index_is_read(kernel, book, monkeypatch)
    drop(kernel, note)
    assert set(erased(kernel)) == {note}
    assert left(book) == []
    with pytest.raises(HeinzelError, match="not in the trash"):
        drop(kernel, note)


def test_what_a_press_left_is_finished_without_another_one(kernel, book, monkeypatch):
    note = dropped_while_the_index_is_read(kernel, book, monkeypatch)
    kernel.resolve(HeinzelDeletion).sweep()
    assert set(erased(kernel)) == {note}
    assert left(book) == []
    assert erase_rest(kernel) == 0


def refused_and_still_there(kernel, book, monkeypatch) -> str:
    """A note with a version whose person pressed Delete for good, and whose file could not go: it is in the trash."""
    note = book.make(ME, "Beans", "In May.").note
    book.delete(ME, note)

    def refuses(*_):
        msg = "A note can't be deleted now"
        raise HeinzelError(msg)

    with monkeypatch.context() as patched:
        patched.setattr(_note_erase, "_remove", refuses)
        with pytest.raises(HeinzelError, match="can't be deleted now"):
            drop(kernel, note)
    assert _note_erase._erased(book).begun == [note]
    assert len(book.trash()) == 1
    return note


def back_by_hand(book: NoteBook, _note: str) -> None:
    """Out of the trash without hz, as in the Finder."""
    path, _ = book.trash()[0]
    (book.folder.root / path).rename(book.folder.root / book.folder.own / "Beans.md")


def back_in_hz(book: NoteBook, note: str) -> None:
    book.bring_back(ME, note)


def deletes_another_note(kernel, book) -> None:
    another = book.make(ME, "Peas", "In June.").note
    book.delete(ME, another)
    drop(kernel, another)
    assert set(erased(kernel)) == {another}


def deletes_a_heinzel(kernel, _book) -> None:
    ada = kernel.resolve(SessionCrud).new_chat("create-ada", "Ada").session_id
    Profiles(kernel).refresh(ada)
    assert kernel.resolve(HeinzelDeletion).delete_or_go_on(ada).deleted_at is not None
    assert len(erased(kernel)) == 1


def waits_a_minute(kernel, _book) -> None:
    kernel.resolve(HeinzelDeletion).sweep()
    assert erased(kernel) == {}


def is_whole(book: NoteBook, note: str) -> bool:
    with book.looking() as look:
        return look.by_id(note) is not None and [each.text for each in book.versions.all(note)] == ["In May."]


LATER = [deletes_another_note, deletes_a_heinzel, waits_a_minute]


@pytest.mark.parametrize("later", LATER)
@pytest.mark.parametrize("back", [back_in_hz, back_by_hand])
def test_a_note_that_still_has_its_file_waits_for_its_person(kernel, book, monkeypatch, back, later):
    note = refused_and_still_there(kernel, book, monkeypatch)
    assert erase_rest(kernel) == 0
    assert len(book.trash()) == 1
    back(book, note)
    assert is_whole(book, note)
    later(kernel, book)
    assert is_whole(book, note)
    assert note not in erased(kernel)


def test_a_note_brought_back_is_no_longer_on_the_way_out(kernel, book, monkeypatch):
    note = refused_and_still_there(kernel, book, monkeypatch)
    book.bring_back(ME, note)
    assert _note_erase._erased(book).begun == []
    (book.folder.root / book.folder.own / "Beans.md").write_text("Without its head, so nobody knows its id any more.")
    assert erase_rest(kernel) == 0
    assert len(book.versions.all(note)) == 1


@pytest.mark.parametrize("later", LATER)
def test_an_index_in_use_before_the_file_goes_begins_nothing(kernel, book, monkeypatch, later):
    note = book.make(ME, "Beans", "In May.").note
    book.delete(ME, note)
    with monkeypatch.context() as patched, closing(sqlite3.connect(book.own / "index.sqlite")) as writer:
        patched.setattr("heinzel.modules.heinzel._note_index._WAIT", 0.1)
        (book.folder.root / book.folder.own / "Fresh.md").write_text("Written in an editor.")
        writer.execute("BEGIN IMMEDIATE")
        with pytest.raises(HeinzelError, match="index of the notes is in use"):
            drop(kernel, note)
    assert _note_erase._erased(book).begun == []
    book.bring_back(ME, note)
    later(kernel, book)
    assert is_whole(book, note)


@pytest.mark.parametrize("away", ["all notes", "this workspace", "behind a link"])
def test_a_folder_that_is_away_is_not_an_empty_one(kernel, book, monkeypatch, away):
    note = refused_and_still_there(kernel, book, monkeypatch)
    back_by_hand(book, note)
    folder = book.folder.root if away == "all notes" else book.folder.root / book.folder.own
    elsewhere = folder.with_name("elsewhere")
    folder.rename(elsewhere)
    if away == "behind a link":
        folder.symlink_to(elsewhere)
    kernel.resolve(HeinzelDeletion).sweep()
    assert erase(kernel, []) == 0
    if away == "behind a link":
        folder.unlink()
    assert not folder.exists()
    elsewhere.rename(folder)
    assert is_whole(book, note)
    assert erased(kernel) == {}


def test_a_list_that_can_not_be_read_deletes_nothing(kernel, book):
    note = book.make(ME, "Beans", "In May.").note
    (book.own / "erased.json").write_text("{")
    with pytest.raises(HeinzelError):
        erase(kernel, [note])
    with book.looking() as look:
        assert look.by_id(note) is not None


def test_copies_go_from_their_own_folder_and_its_trash_only(kernel, book):
    note = book.make(ME, "Beans", f"In May, with {SECRET}.").note
    raw = (book.folder.root / book.folder.own / "Beans.md").read_bytes()
    trash = book.folder.root / ".trash" / "birch"
    for path in (book.folder.root / "birch", book.folder.root / "oak", trash / "2026-12-26 1200"):
        path.mkdir(parents=True)
        (path / "Beans.md").write_bytes(raw)
    (book.folder.root / "birch" / "Picture.md").write_bytes(b"\xff\xfe")
    assert erase_copies(kernel, "birch", ["n-0000000000"]) == 0
    assert erase_copies(kernel, "birch", [note]) == 2
    assert erase_copies(kernel, "birch", [note]) == 0
    assert erase_copies(kernel, "elm", [note]) == 0
    assert [each.name for each in (book.folder.root / "birch").iterdir()] == ["Picture.md"]
    assert not list(trash.rglob("*.md"))
    assert (book.folder.root / "oak" / "Beans.md").exists()
    with book.looking() as look:
        assert look.by_id(note).workspace == book.folder.own
    for wrong in (book.folder.own, "", "..", ".trash", "birch/../oak"):
        with pytest.raises(HeinzelError, match="another workspace"):
            erase_copies(kernel, wrong, [note])
    with pytest.raises(HeinzelError, match="not the id"):
        erase_copies(kernel, "birch", [note, "../oak/Beans"])


@pytest.mark.parametrize(("own", "spelled"), [("mini", "Mini"), ("m\u00fchle", "mu\u0308hle")])
def test_the_own_folder_by_another_spelling_is_refused(kernel, helmi, own, spelled):
    assert helmi  # somebody is signed in
    (kernel.settings.state_dir / "heinzel").mkdir(parents=True, exist_ok=True)
    (kernel.settings.state_dir / "heinzel" / "workspace-name").write_text(own, encoding="utf-8")
    book = NoteBook(kernel)
    assert book.folder.own == own
    note = book.make(ME, "Beans", "In May.")
    with pytest.raises(HeinzelError, match="another workspace"):
        erase_copies(kernel, spelled, [note.note])
    book.delete(ME, note.note)
    with pytest.raises(HeinzelError, match="another workspace"):
        erase_copies(kernel, spelled, [note.note])
    assert len(book.trash()) == 1


def test_every_file_with_the_id_goes(kernel, book, helmi):
    filled(kernel, book, helmi)
    for folder in (book.folder.root / book.folder.own, book.folder.root / ".trash" / book.folder.own):
        for file in [each for each in folder.glob("*.md") if each.name not in RESERVED]:
            file.with_name(f"{file.stem} copy.md").write_bytes(file.read_bytes())
    assert erase_heinzel(kernel, helmi) >= 3
    assert left(book) == []
    assert book.trash() == []
    files = list((book.folder.root / book.folder.own).glob("*.md"))
    assert {each.name for each in files} == RESERVED  # the lists, and nothing of a note is in them
    assert not any("](" in each.read_text() for each in files)


def test_a_copy_that_can_not_be_deleted_is_said(kernel, book, monkeypatch):
    note = book.make(ME, "Beans", "In May.").note
    (book.folder.root / "birch").mkdir()
    copy = book.folder.root / "birch" / "Beans.md"
    copy.write_bytes((book.folder.root / book.folder.own / "Beans.md").read_bytes())

    def refuses(*_, **__):
        raise PermissionError(1, "Operation not permitted")

    with monkeypatch.context() as patched:
        patched.setattr("pathlib.Path.unlink", refuses)
        with pytest.raises(HeinzelError, match="can't be deleted now"):
            erase_copies(kernel, "birch", [note])
    assert copy.exists()
    assert erase_copies(kernel, "birch", [note]) == 1


def test_a_trash_that_can_not_be_read_does_not_keep_the_others(book):
    for name in ("birch", "larch", "oak"):
        folder = book.folder.root / ".trash" / name
        folder.mkdir(parents=True)
        (folder / "Beans 2026-11-01 120000 ab12.md").write_text("In May.")
    closed = book.folder.root / ".trash" / "larch"
    closed.chmod(0)
    try:
        assert book.tidy() == 2
    finally:
        closed.chmod(0o700)


def test_copies_leave_the_trash_after_30_days_and_what_an_editor_put_there_stays(kernel, book):
    trash = book.folder.root / ".trash" / "birch"
    old, new, mine = "2026-11-01 120000 ab12", f"{datetime.now(UTC):%Y-%m-%d %H%M%S} ab12", "Written on 2026-11-01"
    for name in (old, new):
        (trash / name).mkdir(parents=True)
        (trash / name / "Beans.md").write_text("In May.")
        (trash / f"Beans {name}.md").write_text("In May.")
    (trash / f"{mine}.md").write_text("Mine.")
    (trash / "Beans 2026-02-31 120000 ab12.md").write_text("No such day.")
    assert book.tidy() == 2
    assert {each.name for each in trash.iterdir()} == {
        new,
        f"Beans {new}.md",
        f"{mine}.md",
        "Beans 2026-02-31 120000 ab12.md",
    }
