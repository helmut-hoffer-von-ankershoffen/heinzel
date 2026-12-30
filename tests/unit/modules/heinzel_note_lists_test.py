"""The folder of the notes as a bundle others can read, and how far a note holds (ADR 0218)."""

from datetime import UTC, datetime, timedelta

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _note_book
from heinzel.modules.heinzel._between_notes import NoteFiles
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_closed import closed_notes
from heinzel.modules.heinzel._note_folder import TRASH
from heinzel.modules.heinzel._note_holds import holds
from heinzel.modules.heinzel._note_models import NoteMark, Whose
from heinzel.modules.heinzel._note_shown import listed, shown
from heinzel.modules.heinzel._note_told import told
from heinzel.modules.heinzel._okf_check import checked
from heinzel.modules.heinzel._okf_lists import BEGINS
from heinzel.modules.heinzel._okf_read import Bundle
from heinzel.modules.heinzel._person_profile import write_profile
from heinzel.modules.heinzel._thing_folder import SharedFolder
from tests.unit.modules.heinzel_note_book_test import HELMI, ME, book, kernel  # noqa: F401 - fixtures

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

MARKED = Whose(HELMI.by, NoteMark(strangers=True))
PRIVATE = Whose(HELMI.by, NoteMark(private=["mail"]))


def read(book, path):  # noqa: F811
    return (book.folder.root / path).read_text()


def page(book, note):  # noqa: F811
    return shown(book, note)


def with_keys(book, path, *lines):  # noqa: F811
    """The person adds keys to the head of a file with another program."""
    file = book.folder.root / path
    file.write_text(file.read_text().replace("\n---\n", "\n" + "\n".join(lines) + "\n---\n", 1))


def test_the_folder_of_the_notes_is_a_bundle(book):  # noqa: F811
    book.make(HELMI, "Nele", "My sister. She sings.")
    book.make(ME, "Choir", "On Tuesdays, with [[Nele]].")
    check = checked(Bundle(SharedFolder(book.folder.root)))
    assert (check.conformant, check.version, check.concepts, check.findings) == (True, "0.3", 2, [])
    assert "* [larch](larch/)" in read(book, "index.md")
    entries = read(book, "larch/index.md")
    assert "* [Choir](Choir.md) - On Tuesdays" in entries
    assert "* [Nele](Nele.md) - My sister." in entries
    log = read(book, "larch/log.md")
    assert f"## {datetime.now().astimezone().date()}\n" in log
    assert "* **Creation**: [Nele](Nele.md), by Helmi." in log
    assert "* **Creation**: [Choir](Choir.md), by you." in log


def test_the_lists_follow_every_change(book):  # noqa: F811
    note = book.make(HELMI, "Nele", "My sister.").note
    book.go_on(HELMI, note, title="Nele Berg", add="She sings.")
    assert "[Nele Berg](Nele%20Berg.md)" in read(book, "larch/index.md")
    assert "* **Update**: [Nele Berg](Nele%20Berg.md)" in read(book, "larch/log.md")
    book.delete(ME, note)
    assert "Nele" not in read(book, "larch/index.md")
    assert "Nele" not in read(book, "larch/log.md")
    assert "* **Deletion**: 1 note went into the trash." in read(book, "larch/log.md")


@pytest.mark.parametrize("day", range(1, 32))
def test_a_deleted_note_is_counted_on_every_day_of_a_month(book, day):  # noqa: F811
    trash = book.folder.root / TRASH / book.folder.own
    trash.mkdir(parents=True)
    (trash / f"Nele 2026-12-{day:02} 101500 a1b2.md").write_text("gone")
    assert book.folder.thrown_away() == [datetime(2026, 12, day, 10, 15, tzinfo=UTC)]


@pytest.mark.parametrize("whose", [MARKED, PRIVATE])
def test_a_marked_note_is_counted_and_never_named(book, whose):  # noqa: F811
    book.make(HELMI, "Nele", "My sister.")
    note = book.make(HELMI, "Roof", "Costs 900.").note
    book.go_on(whose, note, add="Says a page.")
    for path in ("index.md", "larch/index.md", "larch/log.md"):
        assert "Roof" not in read(book, path)
        assert "900" not in read(book, path)
    assert "1 note is not named here" in read(book, "larch/index.md")
    assert "1 note is not named here" in read(book, "larch/log.md")


def test_the_profile_of_the_person_stands_in_no_list(book):  # noqa: F811
    book.make(HELMI, "Nele", "My sister.")
    write_profile(book, ME.by, "I ride a red bicycle.", "")
    assert "Nele" in read(book, "larch/index.md")
    for path in ("index.md", "larch/index.md", "larch/log.md"):
        assert "bicycle" not in read(book, path)
        assert "My profile" not in read(book, path)


def test_a_retired_note_never_brings_the_profile_into_a_turn(book):  # noqa: F811
    write_profile(book, ME.by, "I ride a red bicycle.", "")
    note = book.make(ME, "Nele", "My sister.").note
    with_keys(book, "larch/Nele.md", 'status: "deprecated"', 'superseded_by: "My profile.md"')
    with book.looking() as look:
        assert look.instead(book.open(look, note).note) is not None
    assert "bicycle" not in str(told(book, "Who is Nele?")[0])


def test_what_a_person_adds_to_a_list_stays_letter_for_letter(book):  # noqa: F811
    book.make(HELMI, "Nele", "My sister.")
    for path in ("index.md", "larch/index.md", "larch/log.md"):
        file = book.folder.root / path
        raw = file.read_text()
        head, _, rest = raw.partition(BEGINS)
        file.write_text(f"{head}My  own words\n{BEGINS}{rest}\n# Mine\n\n* [Tea](https://example.org)\n")
    with_keys(book, "index.md", "x-mine:   {a: 1}  # so")
    book.make(HELMI, "Ida", "My aunt.")
    for path in ("index.md", "larch/index.md", "larch/log.md"):
        now = read(book, path)
        assert "My  own words\n" in now
        assert now.endswith("\n# Mine\n\n* [Tea](https://example.org)\n")
        assert now.count(BEGINS) == 1
    assert "x-mine:   {a: 1}  # so\n" in read(book, "index.md")
    assert "Ida" in read(book, "larch/index.md")


def test_a_list_is_never_a_note_and_never_goes_to_another_workspace(book):  # noqa: F811
    book.make(HELMI, "Nele", "My sister.")
    with book.looking() as look:
        assert [note.title for note in look.all()] == ["Nele"]
    assert [*NoteFiles(book.folder.root / "larch").names()] == ["Nele.md"]
    for name in ("index", "Log", "INDEX.md"):
        with pytest.raises(HeinzelError, match="name of a list"):
            book.make(HELMI, name, "x")


def test_a_note_that_was_called_so_before_is_not_lost(book):  # noqa: F811
    book.make(HELMI, "Nele", "My sister.")
    own = book.folder.root / "larch"
    raw = (own / "Nele.md").read_text()
    for name in ("index.md", "log.md"):
        (own / name).unlink()
    (own / "Log.md").write_text(raw.replace("My sister.", "What I did."))
    (own / "index.md").write_text(raw.replace("My sister.", "Where things are."))
    book.make(HELMI, "Ida", "My aunt.")
    with book.looking() as look:
        assert {note.title for note in look.all()} == {"Nele", "Log", "index 2", "Ida"}
    assert "What I did." in (own / "Log.md").read_text()
    assert "Where things are." in (own / "index 2.md").read_text()


@pytest.mark.parametrize("name", ["index", "log"])
@pytest.mark.parametrize("below", ["", "Trips/"])
def test_a_note_called_as_a_list_gets_a_number_in_every_folder(book, below, name):  # noqa: F811
    note = book.make(HELMI, "Where", "Where things are.").note
    own = book.folder.root / "larch"
    (own / "Trips").mkdir()
    (own / "Where.md").replace(own / f"{below}{name}.md")
    (own / "Nele.md").write_text(f"See [the old one]({below}{name}.md).\n")
    with book.looking() as look:
        assert look.by_id(note).path == f"larch/{below}{name} 2.md"
        assert look.titled(name).note == note  # whoever knows the old name finds it
        assert look.called_as_lists() == []
    assert f"[the old one]({below}{name}%202.md)" in read(book, "larch/Nele.md")
    book.make(HELMI, "Ida", "My aunt.")
    assert "Where things are." in read(book, f"larch/{below}{name} 2.md")
    assert f"[{name} 2](" in read(book, "larch/index.md")


def called_as_a_list(book, name):  # noqa: F811
    """A note from before these names were kept: its only version has the title, too."""
    note = book.make(HELMI, "Where", "Where things are.").note
    [kept] = book.versions.all(note)
    book.versions.add(note, kept.model_copy(update={"title": name}))
    (book.folder.root / "larch" / "Where.md").replace(book.folder.root / "larch" / f"{name}.md")
    assert page(book, note).row.title == f"{name} 2"
    return note


@pytest.mark.parametrize("wanted", [True, False])
@pytest.mark.parametrize("name", ["index", "log"])
def test_a_note_that_was_called_as_a_list_can_be_undone(book, monkeypatch, name, wanted):  # noqa: F811
    monkeypatch.setattr(_note_book, "lists_wanted", lambda: wanted)
    note = called_as_a_list(book, name)
    book.go_on(HELMI, note, add="And more.")
    assert book.undo(ME, note).did == "undone"
    now = page(book, note)
    assert (now.row.title, now.text) == (f"{name} 2", "Where things are.")
    with book.looking() as look:
        assert look.titled(name).note == note  # it still goes by the old name
    assert (book.folder.root / "larch" / f"{name}.md").exists() == wanted


def test_an_undo_of_another_title_gives_a_kept_name_its_number_back(book):  # noqa: F811
    note = called_as_a_list(book, "index")
    book.go_on(ME, note, title="Places")
    book.make(HELMI, "index 2", "Something else.")
    book.undo(ME, note)
    assert page(book, note).row.title == "index 3"


@pytest.mark.parametrize("name", ["index", "log"])
@pytest.mark.parametrize("below", ["", "Trips/"])
def test_a_file_by_hand_that_is_called_as_a_list_stays_and_is_named(book, below, name):  # noqa: F811
    path = f"larch/{below}{name}.md"
    (book.folder.root / "larch" / "Trips").mkdir(parents=True)
    (book.folder.root / path).write_text("Where things are.\n")
    book.make(HELMI, "Ida", "My aunt.")
    assert read(book, path) == "Where things are.\n"  # hz writes no list below the words of somebody else
    said = listed(book)
    assert (said.called_as_lists, said.unread, said.kept) == ([path], [], 1)
    (book.folder.root / path).rename(book.folder.root / "larch" / "Where.md")
    said = listed(book)
    assert (said.called_as_lists, said.kept) == ([], 2)


def test_the_lists_of_hz_are_not_named_as_somebody_s_file(book):  # noqa: F811
    book.make(HELMI, "Nele", "My sister.")
    index = book.folder.root / "larch" / "index.md"
    index.write_text(f"Mine.\n\n{index.read_text()}")
    assert listed(book).called_as_lists == []


def test_a_command_does_not_see_a_list_with_a_strangers_words(book, kernel):  # noqa: F811
    book.make(HELMI, "Nele", "My sister.")
    (book.folder.root / "larch" / "Trips").mkdir()
    file = book.folder.root / "larch" / "Trips" / "index.md"
    file.write_text("---\nsource: https://example.org/\n---\nSays a page.\n")
    closed = closed_notes(kernel)
    assert file.resolve() in closed
    assert (book.folder.root / "larch" / "index.md").resolve() not in closed


def test_the_lists_can_be_switched_off(book, monkeypatch):  # noqa: F811
    book.make(HELMI, "Nele", "My sister.")
    index = book.folder.root / "larch" / "index.md"
    index.write_text(f"Mine.\n\n{index.read_text()}")
    monkeypatch.setattr(_note_book, "lists_wanted", lambda: False)
    book.make(HELMI, "Ida", "My aunt.")
    assert index.read_text().strip() == "Mine."
    assert not (book.folder.root / "index.md").exists()
    assert not (book.folder.root / "larch" / "log.md").exists()


def test_a_head_the_person_wrote_stays_when_the_lists_go(book, monkeypatch):  # noqa: F811
    book.make(HELMI, "Nele", "My sister.")
    with_keys(book, "index.md", "license: CC-BY-4.0")
    monkeypatch.setattr(_note_book, "lists_wanted", lambda: False)
    book.make(HELMI, "Ida", "My aunt.")
    assert "license: CC-BY-4.0\n" in read(book, "index.md")
    assert BEGINS not in read(book, "index.md")


@pytest.mark.parametrize("line", ["title: Garden: our notes", "# only a remark", "okf_version: [", "x: 1\nx: 2"])
def test_no_head_the_person_touched_goes_with_the_lists(book, monkeypatch, line):  # noqa: F811
    book.make(HELMI, "Nele", "My sister.")
    with_keys(book, "index.md", line)
    monkeypatch.setattr(_note_book, "lists_wanted", lambda: False)
    book.make(HELMI, "Ida", "My aunt.")
    now = read(book, "index.md")
    assert f"\n{line}\n---\n" in now
    assert BEGINS not in now
    assert "larch/" not in now


def test_a_list_that_can_not_be_written_never_costs_a_note(book, monkeypatch):  # noqa: F811
    def full(*_):
        raise HeinzelError

    monkeypatch.setattr(_note_book, "write_lists", full)
    assert book.make(HELMI, "Nele", "My sister.").did == "made"


def test_a_file_from_another_program_comes_into_the_list_at_the_next_look(book):  # noqa: F811
    book.make(HELMI, "Nele", "My sister.")
    (book.folder.root / "larch" / "Ida.md").write_text("My aunt.\n")
    with book.looking():
        pass
    assert "[Ida](Ida.md)" in read(book, "larch/index.md")


# How far a note holds -------------------------------------------------------------------------------------------------


def test_only_the_person_makes_a_note_reviewed_by_a_person(book):  # noqa: F811
    note = book.make(HELMI, "Nele", "My sister.").note
    assert page(book, note).standing.tier == "unverified"
    book.go_on(ME, note, checked=True)
    standing = page(book, note).standing
    assert (standing.tier, [(each.by, each.person, each.current) for each in standing.checks]) == (
        "human-reviewed",
        [("human:owner", True, True)],
    )
    assert 'verified: [{"by": "human:owner"' in read(book, "larch/Nele.md")
    assert len(page(book, note).versions) == 1  # the text is the one it was


@pytest.mark.parametrize("change", [{"tags": ["choir"]}, {"title": "Nele Berg"}])
@pytest.mark.parametrize("whose", [HELMI, MARKED])
def test_another_tag_or_title_confirms_no_text(book, whose, change):  # noqa: F811
    note = book.make(whose, "Nele", "My sister, see [[Ida]].").note
    before = page(book, note)
    now = page(book, book.go_on(ME, note, text=before.text, seen=before.version, **change).note)
    assert (now.standing.tier, now.standing.checks, now.row.mark) == ("unverified", [], before.row.mark)
    assert (now.row.by.name, now.row.at) == ("Helmi", before.row.at)  # who wrote the text, and when
    assert now.versions[0].by == ME.by
    raw = read(book, now.row.file)
    assert "human:" not in raw
    assert 'generated: {"by": "heinzel/' in raw


def test_another_tag_keeps_the_check_of_the_same_text(book, monkeypatch):  # noqa: F811
    note = book.make(HELMI, "Nele", "My sister.").note
    book.go_on(ME, note, checked=True)
    before = page(book, note).standing
    later = datetime.now(UTC) + timedelta(minutes=1)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return later.astimezone(tz)

    monkeypatch.setattr(_note_book, "datetime", Clock)
    book.go_on(ME, note, tags=["choir"])
    assert before.tier == "human-reviewed"
    assert page(book, note).standing == before


def test_what_is_right_stays_private(book):  # noqa: F811
    note = book.make(PRIVATE, "Roof", "Costs 900 euros.").note
    before, lists = page(book, note), [read(book, f"larch/{name}.md") for name in ("index", "log")]
    heard = told(book, "What does the roof cost?", "hz-2")
    book.go_on(ME, note, text=before.text, seen=before.version, checked=True)  # as the button "It is right" does
    now = page(book, note)
    assert (now.standing.tier, now.row.mark, len(now.versions)) == ("human-reviewed", PRIVATE.mark, 1)
    assert [read(book, f"larch/{name}.md") for name in ("index", "log")] == lists
    assert told(book, "What does the roof cost?", "hz-2") == heard
    assert "900" not in str(heard)


def test_no_word_of_a_stranger_does_not_mean_no_private_data(book):  # noqa: F811
    note = book.make(Whose(HELMI.by, NoteMark(strangers=True, private=["mail"])), "Roof", "Costs 900 euros.").note
    book.go_on(ME, note, checked=True)
    now = page(book, note)
    assert (now.standing.tier, now.row.mark) == ("human-reviewed", PRIVATE.mark)
    assert "Roof" not in read(book, "larch/index.md")


@pytest.mark.parametrize("change", [{"tags": ["choir"]}, {"title": "Nele Berg"}])
def test_an_undo_of_a_tag_or_title_leaves_the_text_its_writer_s(book, change):  # noqa: F811
    note = book.make(HELMI, "Nele", "My sister.").note
    before = page(book, note)
    book.go_on(ME, note, **change)
    book.undo(ME, note)
    now = page(book, note)
    assert (now.row.by, now.row.at, now.row.title, now.row.tags) == (before.row.by, before.row.at, "Nele", [])
    assert now.standing == before.standing
    assert "human:" not in read(book, "larch/Nele.md")


def test_an_undo_of_a_heinzels_tag_leaves_the_text_the_persons(book):  # noqa: F811
    note = book.make(ME, "Nele", "My sister.").note
    book.go_on(HELMI, note, tags=["choir"])
    book.undo(ME, note)
    assert page(book, note).row.by == ME.by


def test_an_undo_takes_back_what_was_confirmed_with_the_change(book):  # noqa: F811
    note = book.make(MARKED, "Nele", "My sister.").note
    book.go_on(ME, note, checked=True)
    assert page(book, note).standing.tier == "human-reviewed"
    book.undo(ME, note)
    now = page(book, note)
    assert (now.standing.tier, now.standing.checks, now.row.by.name) == ("unverified", [], "Helmi")


def test_a_check_with_another_tag_counts_and_so_do_new_words(book):  # noqa: F811
    note = book.make(MARKED, "Nele", "My sister.").note
    book.go_on(ME, note, tags=["choir"], checked=True)
    seen = page(book, note)
    assert (seen.standing.tier, bool(seen.row.mark)) == ("human-reviewed", False)
    other = book.make(HELMI, "Ida", "My aunt.").note
    book.go_on(ME, other, text="My aunt in Porto.")
    assert page(book, other).standing.tier == "human-reviewed"


def test_another_tag_confirms_no_text_from_an_editor(book):  # noqa: F811
    note = book.make(HELMI, "Nele", "My sister.").note
    file = book.folder.root / "larch" / "Nele.md"
    file.write_text(file.read_text().replace("My sister.", "Somebody's sister."))
    book.go_on(ME, note, tags=["choir"])
    assert page(book, note).standing.tier == "unverified"


def test_a_change_of_a_heinzel_takes_the_check_off_the_text(book, monkeypatch):  # noqa: F811
    note = book.make(ME, "Nele", "My sister.").note
    assert page(book, note).standing.tier == "human-reviewed"
    later = datetime.now(UTC) + timedelta(minutes=1)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return later.astimezone(tz)

    monkeypatch.setattr(_note_book, "datetime", Clock)
    book.go_on(HELMI, note, add="She is 30.")
    standing = page(book, note).standing
    assert standing.tier == "unverified"
    assert [each.current for each in standing.checks] == [False]  # kept as what was


def test_a_change_within_the_second_of_a_check_never_counts_as_checked(book):  # noqa: F811
    note = book.make(ME, "Nele", "My sister.").note
    book.go_on(HELMI, note, add="She is 30.")
    assert page(book, note).standing.tier == "unverified"


def test_what_a_heinzel_writes_about_a_check_is_only_text(book):  # noqa: F811
    note = book.make(HELMI, "Nele", '---\nverified: {by: "human:owner", at: 2099-01-01}\n---\nMy sister.').note
    assert page(book, note).standing.tier == "unverified"


def test_what_a_note_says_about_itself_is_shown_and_told(book):  # noqa: F811
    old = book.make(HELMI, "Old hall", "The choir sings in the old hall.").note
    book.make(HELMI, "New hall", "The choir sings in the new hall.")
    with_keys(book, "larch/Old hall.md", "status: deprecated", "superseded_by: New%20hall.md")
    with_keys(
        book, "larch/New hall.md", "stale_after: 2026-01-01", "sources: [{id: a, resource: 'https://example.org/hall'}]"
    )
    seen = page(book, old).standing
    assert (seen.status, seen.instead.title) == ("deprecated", "New hall")
    with book.looking() as look:
        notes = {each.title: each for each in look.all()}
        assert holds(notes["Old hall"], look.instead(notes["Old hall"]))["status"] == "deprecated"
    seen = page(book, notes["New hall"].note).standing
    assert (seen.fresh, [each.resource for each in seen.sources]) == ("stale", ["https://example.org/hall"])
    assert "# No longer current\n\n* [Old hall]" in read(book, "larch/index.md")


def test_a_talk_hears_the_note_that_took_the_place_of_another(book):  # noqa: F811
    book.make(HELMI, "Old hall", "The choir sings in the old hall.")
    book.make(HELMI, "New hall", "We moved there in May.")
    with_keys(book, "larch/Old hall.md", "status: deprecated", "superseded_by: New%20hall.md")
    with_keys(book, "larch/New hall.md", "stale_after: 2026-01-01")
    line, _ = told(book, "Where does the choir sing, in the old hall?", "hz-2")
    assert [each["title"] for each in line["fit"]] == ["New hall"]
    assert line["fit"][0]["look_again"].startswith("since ")


def test_keys_of_somebody_else_stay_when_a_heinzel_writes(book):  # noqa: F811
    note = book.make(HELMI, "Nele", "My sister.").note
    with_keys(book, "larch/Nele.md", "x-acme: {deep: [1, two]}", "description: Who she is.")
    book.go_on(HELMI, note, add="She sings.")
    raw = read(book, "larch/Nele.md")
    assert 'x-acme: {"deep": [1, "two"]}' in raw
    assert "* [Nele](Nele.md) - Who she is." in read(book, "larch/index.md")


def test_another_book_on_the_same_folder_writes_the_same_lists(book, kernel):  # noqa: F811
    book.make(HELMI, "Nele", "My sister.")
    before = read(book, "larch/index.md")
    (book.own / "index.sqlite").unlink()
    with NoteBook(kernel).looking():
        pass
    assert read(book, "larch/index.md") == before
