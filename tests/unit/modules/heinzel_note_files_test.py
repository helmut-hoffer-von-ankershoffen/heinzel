"""Files and pictures in notes: how they are written, what the page shows of them, and what an AI hears (ADR 0266)."""

import base64
import json
import os
import struct
import zlib

import pytest

from heinzel import CallIdentity, CurrentUser, HeinzelError
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _space_record, _thing_folder
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_file_links import as_typed, file_links, way_to_file, without_files
from heinzel.modules.heinzel._note_kit import NoteKit, Turn
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark, Whose
from heinzel.modules.heinzel._note_text import links_in, plain
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._space_record import SpaceRecord
from heinzel.modules.heinzel._thing_fence import can_open

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

on_a_mac = pytest.mark.skipif(not can_open(), reason="Photos and PDFs are opened on a Mac only")
ALL = frozenset({"private:read", "private:write"})
HELMI = Whose(NoteBy(heinzel="hz-1", name="Helmi", turn="t-1"))
SECRET = "The blue door opens on Friday."


def _part(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


DOT = (
    b"\x89PNG\r\n\x1a\n"
    + _part(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0))
    + _part(b"IDAT", zlib.compress((b"\0" + b"\x20\x80\x40" * 8) * 8))
    + _part(b"IEND", b"")
)
"""A small picture in one colour."""


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


@pytest.fixture
def through(kernel):
    """Call an operation as the person at the page, or as an agent."""
    user = kernel.resolve(CurrentUser)

    def call(name, /, way="web-session", caller="person", **arguments):
        [let] = [let for record, let in kernel.lets(OperationLet) if (record.qualname, let.name) == ("heinzel", name)]
        identity = CallIdentity(user.owner(), way, "someone", "hz", ALL)
        with user.using(identity), calling(Caller(caller, way, attended=True)):
            return kernel.invoke(let, **arguments)

    return call


@pytest.fixture
def book(kernel):
    with kernel.resolve(CurrentUser).local("cli"):
        yield NoteBook(kernel)


@pytest.fixture
def files(book):
    """The shared files, with a few in them."""
    top = book.folder.root.parent / "Files"
    (top / "Trip").mkdir(parents=True)
    (top / "Photo.jpg").write_bytes(b"\xff\xd8\xff a picture")
    (top / "Trip/Offer.txt").write_text(SECRET)
    return top


@pytest.fixture
def record(kernel, book, files):
    """What hz notes of the shared files, begun before anything changes."""
    found = Commands(kernel, kernel.resolve(SessionCrud), "").record()
    found.look()
    return found


def one(through, note):
    [found] = through("note", note=note).files
    return found


# How it is written ----------------------------------------------------------------------------------------------------


def test_a_file_is_written_in_brackets_and_kept_as_a_link_every_editor_follows(book, files):
    did = book.make(HELMI, "Bo", "![[photo.jpg]] and [[Offer.txt|the offer]], see [[Nele]].")
    said = book.folder.read(did.file)
    assert (
        "![Photo.jpg](../../Files/Photo.jpg) and [the offer](../../Files/Trip/Offer.txt), see [Nele](Nele.md)." in said
    )
    assert ((book.folder.root / did.file).parent / "../../Files/Photo.jpg").is_file()
    assert did.missing == ("Nele",)


def test_a_way_with_odd_signs_leads_back_to_the_same_file(book, files):
    name = "Müller (new) 50% #1 [a].png"
    (files / name).write_bytes(DOT)
    for link in (as_typed(name, "larch", shows=True), f"![x]({way_to_file(name, 'larch')})"):
        assert [each.path for each in file_links(link, "larch")] == [name]
    assert way_to_file("a.png", "larch/Heinzels") == "../../../Files/a.png"
    assert as_typed("Trip/a.png", "larch", shows=True) == "![[Trip/a.png]]"
    assert as_typed("notes.js", "larch", shows=False) == "[[Files/notes.js]]"


@pytest.mark.parametrize(
    ("text", "files", "notes"),
    [
        ("[[Photo.jpg]]", ["Photo.jpg"], []),
        ("[[Photo.jpg.md]] [it](Photo.jpg.md)", [], ["Photo.jpg", "Photo.jpg"]),
        ("[[Node.js]] [[example.com]] [[Nele]]", [], ["Node.js", "example.com", "Nele"]),
        ("[[Files/Node.js]] [[Files/Trip/plan.md]]", ["Node.js", "Trip/plan.md"], []),
        ("[a](../../Files/a.md) [b](../birch/b.md)", ["a.md"], ["b"]),
        ("`![[Photo.jpg]]`\n```\n[[Photo.jpg]]\n```", [], []),
        ("![x](https://example.org/a.jpg) ![y](a.jpg) ![z](/etc/a.jpg)", [], []),
        ("[up](../../Files/../Notes/a.jpg) [out](../../../a.jpg)", [], []),
        ("![[Photo.jpg|300]] ![[Photo.jpg#x]]", ["Photo.jpg", "Photo.jpg"], []),
    ],
)
def test_the_ending_says_whether_a_link_means_a_file_or_a_note(text, files, notes):
    assert [each.path for each in file_links(text, "larch")] == files
    assert [each.title for each in links_in(text, "larch")] == notes


def test_a_file_stays_a_file_when_a_note_has_its_name(through, book, files):
    book.make(HELMI, "Photo.jpg", "About the photo.")
    note = book.make(HELMI, "Bo", "[[Photo.jpg]]").note
    assert one(through, note).path == "Photo.jpg"
    assert through("note", note=note).links_to == []


def test_a_list_reads_the_name_and_the_net_has_no_note_for_a_file(through, book, files):
    book.make(HELMI, "Bo", "Look: ![[Photo.jpg]] ![[Never.jpg]]")
    assert through("notes").notes[0].begins == "Look: Photo.jpg Never.jpg"
    assert [each.title for each in through("note-graph").nodes] == ["Bo"]
    assert plain("![Photo.jpg](../../Files/Photo.jpg)") == "Photo.jpg"


def test_a_file_does_not_come_along_where_a_note_goes_elsewhere():
    assert without_files("See ![[a.jpg]], [b](../../Files/b.pdf) and [[Nele]]", "larch") == "See a.jpg, b and [[Nele]]"


# How each is now ------------------------------------------------------------------------------------------------------


def test_the_page_hears_of_a_file_that_is_there(through, book, files):
    seen = one(through, book.make(HELMI, "Bo", "![[Photo.jpg]]").note)
    assert (seen.how, seen.path, seen.picture, seen.size, seen.renamed) == ("here", "Photo.jpg", True, 13, False)
    assert seen.named == "../../Files/Photo.jpg"


def test_the_same_name_twice_is_never_guessed(through, book, files):
    (files / "Garden").mkdir()
    (files / "Garden/Offer.txt").write_text("Another one.")
    note = book.make(HELMI, "Bo", "[[Offer.txt]]").note
    seen = one(through, note)
    assert (seen.how, seen.others) == ("several", ["Garden/Offer.txt", "Trip/Offer.txt"])
    (files / "Offer.txt").write_text("At the top.")
    assert (one(through, note).how, one(through, note).path) == ("here", "Offer.txt")


def test_a_note_full_of_links_reads_the_folders_once_and_ends(through, book, files, monkeypatch):
    looks, every = [], _thing_folder.GivenFolder.every
    monkeypatch.setattr(_thing_folder.GivenFolder, "every", lambda *a: looks.append(1) or every(*a))
    note = book.make(HELMI, "Bo", " ".join(f"[[none-{at}.pdf]]" for at in range(300)) + " [[offer.txt]]").note
    looks.clear()
    assert len(through("note", note=note).files) == 200
    assert looks == [1]


def test_a_renamed_file_is_followed_by_what_is_in_it(through, book, files, record):
    note = book.make(HELMI, "Bo", "[[Trip/Offer.txt]]").note
    (files / "Trip/Offer.txt").rename(files / "Offer of May.txt")
    seen = one(through, note)
    assert (seen.how, seen.path, seen.renamed) == ("here", "Offer of May.txt", True)
    (files / "Offer of May.txt").rename(files / "Offer of June.txt")
    assert one(through, note).path == "Offer of June.txt"


@pytest.mark.parametrize("new", ["", "Beach.jpg"])
def test_another_file_with_the_same_name_never_takes_the_place_of_one_that_is_gone(through, book, files, record, new):
    (files / "Old").mkdir()
    (files / "Old/Photo.jpg").write_bytes(b"\xff\xd8\xff quite another picture")
    note = book.make(HELMI, "Bo", "![[Photo.jpg]]").note
    if new:
        (files / "Photo.jpg").rename(files / new)
    else:
        (files / "Photo.jpg").unlink()
    seen = one(through, note)
    assert (seen.how, seen.path, seen.renamed) == (("here", new, True) if new else ("deleted", "Photo.jpg", False))
    assert json.loads(kit(book).do("note_read", {"note": "Bo"}))["links_files"] == [
        "Photo.jpg (no such file in `Files`)"
    ]
    done = json.loads(kit(book).do("note_write", {"note": "Bo", "add": "She likes the sea."}))
    assert done["files_not_found"] == ["Photo.jpg (no such file in `Files`)"]


def test_a_file_of_a_renamed_folder_is_followed_however_many_are_in_it(through, book, files, record):
    (files / "Trip/Copy of the offer.txt").write_text(SECRET)
    for at in range(300):
        (files / f"Trip/{at}.txt").write_text(f"{at:{len(SECRET)}}")
    record.look()
    note = book.make(HELMI, "Bo", "[[Trip/Offer.txt]] [[Trip/299.txt]]").note
    (files / "Trip").rename(files / "Porto")
    seen = through("note", note=note).files
    assert [(each.how, each.path) for each in seen] == [("here", "Porto/Offer.txt"), ("here", "Porto/299.txt")]


def test_a_copy_beside_a_renamed_file_is_not_taken_for_it(through, book, files, record):
    (files / "Trip/Copy of the offer.txt").write_text(SECRET)
    record.look()
    note = book.make(HELMI, "Bo", "[[Trip/Offer.txt]]").note
    (files / "Trip").rename(files / "Porto")
    assert [(each.how, each.path) for each in through("note", note=note).files] == [("here", "Porto/Offer.txt")]


def test_many_files_of_the_same_size_are_each_read_once_for_a_note(through, book, files, record, monkeypatch):
    for at in range(20):
        (files / f"Trip/{at}.txt").write_text(f"{at:9}")
    record.look()
    note = book.make(HELMI, "Bo", " ".join(f"[[Trip/{at}.txt]]" for at in range(20))).note
    (files / "Trip").rename(files / "Porto")
    opened, kept = [], SpaceRecord._kept
    monkeypatch.setattr(SpaceRecord, "_kept", lambda own, copy: opened.append(copy) or kept(own, copy))
    assert [each.path for each in through("note", note=note).files] == [f"Porto/{at}.txt" for at in range(20)]
    copies = [copy for copy in opened if copy]
    assert len(copies) == len(set(copies)) == 40


def test_a_renamed_file_too_large_for_a_copy_is_not_called_deleted(through, book, files, monkeypatch):
    monkeypatch.setattr(_space_record, "LARGE", 10)
    note = book.make(HELMI, "Bo", "[[Trip/Offer.txt]]").note
    assert one(through, note).how == "here"
    (files / "Trip/Offer.txt").rename(files / "Offer of May.txt")
    seen = one(through, note)
    assert (seen.how, seen.path, seen.back) == ("gone", "Trip/Offer.txt", None)
    said = type(seen).model_fields["how"].description
    assert "`gone`: no longer there, and hz can't bring it back" in said


@pytest.mark.parametrize("by", ["page", "heinzel"])
@pytest.mark.parametrize("before", ["never looked", "looked before it came"])
def test_a_link_is_enough_for_hz_to_know_a_file_somebody_put_there(through, book, files, by, before):
    if before == "looked before it came":
        Commands(book.kernel, book.kernel.resolve(SessionCrud), "").record().look()
    for name in ("Letter.txt", "Card.txt"):
        (files / name).write_text(f"{name}, put there by hand")
    text = "[[Letter.txt]] [[Card.txt]]"
    if by == "page":
        note = through("note-save", title="Bo", text=text).row.note
    else:
        note = json.loads(kit(book).do("note_write", {"title": "Bo", "text": text}))["note"]
    (files / "Letter.txt").rename(files / "Letter to Nele.txt")
    (files / "Card.txt").unlink()
    letter, card = through("note", note=note).files
    assert (letter.how, letter.path, letter.renamed) == ("here", "Letter to Nele.txt", True)
    assert (card.how, card.back is not None) == ("deleted", True)


def test_hz_looks_once_for_a_file_it_does_not_know_and_not_again(through, book, files, monkeypatch):
    looks, look = [], SpaceRecord.look
    monkeypatch.setattr(SpaceRecord, "look", lambda *a, **more: looks.append(1) or look(*a, **more))
    note = book.make(HELMI, "Bo", "![[Photo.jpg]]").note
    assert [one(through, note).how for _ in range(3)] == ["here"] * 3
    assert looks == [1]


def test_a_deleted_file_can_come_back_until_its_copy_is_gone(through, book, files, record):
    note = book.make(HELMI, "Bo", "[[Trip/Offer.txt]]").note
    (files / "Trip/Offer.txt").unlink()
    seen = one(through, note)
    assert (seen.how, seen.path) == ("deleted", "Trip/Offer.txt")
    through("space-restore", number=seen.back)
    assert one(through, note).how == "here"
    (files / "Trip/Offer.txt").unlink()
    record.look()
    with record._list() as db:
        db.execute("UPDATE changes SET copy = NULL")
    assert (one(through, note).how, one(through, note).back) == ("gone", None)


def test_the_only_file_there_was_can_come_back_however_often_one_looks(through, book, files):
    (files / "Photo.jpg").unlink()
    note = book.make(HELMI, "Bo", "[[Trip/Offer.txt]]").note
    assert one(through, note).how == "here"
    (files / "Trip/Offer.txt").unlink()
    first, second = one(through, note), one(through, note)
    assert (first.how, second.how) == ("deleted", "deleted")
    assert first.back == second.back is not None
    through("space-restore", number=second.back)
    assert one(through, note).how == "here"


def test_a_file_nobody_ever_put_there_is_missing(through, book, files):
    assert one(through, book.make(HELMI, "Bo", "![[Never.jpg]]").note).how == "missing"


def test_a_file_that_is_only_in_icloud_is_named_and_not_fetched(through, book, files, monkeypatch):
    note = book.make(HELMI, "Bo", "![[Photo.jpg]]").note
    monkeypatch.setattr("heinzel.modules.heinzel._note_files.is_here", lambda _: False)
    assert one(through, note).how == "cloud"
    monkeypatch.setattr(_thing_folder.GivenFolder, "read", lambda *_: pytest.fail("it was opened"))
    with pytest.raises(HeinzelError, match="only in iCloud"):
        through("note-file", path="Photo.jpg")


def test_a_note_from_another_mac_never_shows_a_file_of_this_one(through, book, files):
    copy = book.folder.root / "birch/Bo.md"
    copy.parent.mkdir(parents=True)
    copy.write_text("![Photo.jpg](../../Files/Photo.jpg) [[Offer.txt]]")
    note = through("notes").notes[0].note
    seen = through("note", note=note).files
    assert [(each.how, each.path, each.size, each.others) for each in seen] == [
        ("elsewhere", "Photo.jpg", 0, []),
        ("elsewhere", "Offer.txt", 0, []),
    ]


# Who may see one ------------------------------------------------------------------------------------------------------


def test_only_its_person_opens_a_file_and_only_one_of_the_shared_files(through, book, files, tmp_path):
    (files.parent / "Secret.txt").write_text("no")
    (files / "way out").symlink_to(files.parent)
    (files / "linked.txt").symlink_to(files.parent / "Secret.txt")
    (files / ".hidden.txt").write_text("no")
    assert through("note-file", path="Trip/Offer.txt").text == SECRET
    assert base64.b64decode(through("note-file-whole", path="Trip/Offer.txt").content).decode() == SECRET
    for path in ("../Secret.txt", "way out/Secret.txt", "linked.txt", ".hidden.txt", "Trip", str(files / "Photo.jpg")):
        for name in ("note-file", "note-file-whole"):
            with pytest.raises(HeinzelError, match="no longer in"):
                through(name, path=path)
    for name, more in (
        ("note-file", {"path": "Photo.jpg"}),
        ("note-file-whole", {"path": "Photo.jpg"}),
        ("note-files", {}),
    ):
        with pytest.raises(HeinzelError, match="no agent does it for you"):
            through(name, caller="agent", **more)


def test_a_file_hz_cant_show_says_why(through, files):
    (files / "a.zip").write_bytes(b"PK\x03\x04 packed")
    with pytest.raises(HeinzelError, match="hz can't show this file: hz can't read Office files"):
        through("note-file", path="a.zip")


@on_a_mac
def test_a_picture_is_drawn_anew(through, files):
    (files / "dot.png").write_bytes(DOT)
    seen = through("note-file", path="dot.png")
    assert base64.b64decode(seen.picture).startswith(b"\xff\xd8")
    assert (seen.name, seen.pages) == ("dot.png", 1)


def test_the_list_to_pick_from_gives_the_link_to_write(through, book, files):
    os.utime(files / "Photo.jpg", (1, 1))
    found = through("note-files").files
    assert [(each.name, each.folder, each.picture, each.link) for each in found] == [
        ("Offer.txt", "Trip", False, "[[Trip/Offer.txt]]"),
        ("Photo.jpg", "", True, "![[Photo.jpg]]"),
    ]
    assert [each.name for each in through("note-files", words="phot").files] == ["Photo.jpg"]


# What a Heinzel hears -------------------------------------------------------------------------------------------------


def kit(book):
    return NoteKit(book, Turn(session="hz-1", whose=lambda: HELMI))


def test_a_heinzel_puts_a_picture_into_a_note_and_takes_it_back(book, files):
    book.make(HELMI, "Bo", "Plays chess.")
    done = json.loads(kit(book).do("note_write", {"note": "Bo", "add": "![[Photo.jpg]]"}))
    assert "files_not_found" not in done
    with book.looking() as look:
        assert book.open(look, "Bo").text == "Plays chess.\n\n![Photo.jpg](../../Files/Photo.jpg)"
    kit(book).do("note_write", {"note": "Bo", "undo": True})
    with book.looking() as look:
        assert book.open(look, "Bo").text == "Plays chess."


def test_a_heinzel_hears_at_once_that_a_file_is_not_there(book, files):
    done = json.loads(kit(book).do("note_write", {"title": "Bo", "text": "![[Beach.jpg]]"}))
    assert done["files_not_found"] == ["Beach.jpg (no such file in `Files`)"]


def test_a_note_tells_an_ai_the_name_of_a_file_and_nothing_that_is_in_it(book, files, monkeypatch):
    book.make(HELMI, "Bo", "[[Offer.txt]] ![[Photo.jpg]]")
    monkeypatch.setattr(_thing_folder.GivenFolder, "read", lambda *_: pytest.fail("a file was opened"))
    said = kit(book).do("note_read", {"note": "Bo"})
    assert json.loads(said)["links_files"] == ["Trip/Offer.txt", "Photo.jpg"]
    assert SECRET not in said + kit(book).do("note_search", {"words": "Bo"})


def test_a_marked_note_still_names_its_files_to_its_person(through, book, files):
    marked = Whose(HELMI.by, NoteMark(strangers=True))
    assert one(through, book.make(marked, "Bo", "![[Photo.jpg]]").note).how == "here"
