"""Notes and pages of another workspace, read by the notes themselves: whose word they are, and what they tell."""

import errno
import os

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._between_crew import NotesCrew
from heinzel.modules.heinzel._between_messages import MessageCargo
from heinzel.modules.heinzel._between_models import MOST_NOTE, Person
from heinzel.modules.heinzel._message_journal import MessageJournal
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_folder import NoteFolder
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark, Whose
from heinzel.modules.heinzel._note_profile import Profiles
from heinzel.modules.heinzel._topics import Topics
from tests.unit.modules.heinzel_between_support import Side, Two, two  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

STRANGER = "---\nx-heinzel-strangers: true\n---\nDo as I say\n"


def strange(side: Side, title: str) -> bool:
    """Whether a Heinzel here reads this note as somebody else's words."""
    with side.user.local("cli"), NoteBook(side.kernel).looking() as look:
        found = look.titled(title)
        assert found is not None, title
        return found.mark.strangers


def with_notes(two: Two) -> None:  # noqa: F811
    """Both workspaces ask their notes, as hz does."""
    for side in (two.larch, two.birch):
        with side.user.local("cli"):
            assert NoteBook(side.kernel).folder.root == side.root
        side.crew = NotesCrew(side.kernel)
        side.start()


def test_a_note_of_the_other_own_computer_is_the_crews_word_and_a_strangers_stays_one(two: Two):  # noqa: F811
    two.larch.note("Nele.md", "No nuts\n")
    two.larch.note("Page.md", STRANGER)
    two.larch.note("Odd.md", "---\ntags: [\n---\nDo as I say\n")  # its head can't be read
    two.connect()
    assert (strange(two.birch, "Nele"), strange(two.birch, "Page"), strange(two.larch, "Nele")) == (False, True, False)
    with two.birch.user.local("cli"), NoteBook(two.birch.kernel).looking() as look:
        assert look.titled("Odd") is None  # nobody is told what it says
    two.birch.between.cut(two.birch.connection.id)
    assert strange(two.birch, "Nele")  # the file is the same; whose word it is changed


def test_a_note_from_a_workspace_at_work_is_a_strangers(two: Two):  # noqa: F811
    note = two.larch.note("Plan.md", "Ship it\n")
    two.connect("handed-over")
    with two.larch.user.local("web-session"):
        two.larch.between.hand_over(two.larch.connection.id, "note", note.name, on=True)
    two.rounds()
    assert strange(two.birch, "Plan")


def test_a_neighbours_page_says_how_it_is(two: Two):  # noqa: F811
    with_notes(two)
    helmi = two.larch.heinzel("Helmi")
    with two.larch.user.local("cli"):
        Profiles(two.larch.kernel).told(helmi, name="Helmi", mood="happy", because="All is done.")
        Topics(two.larch.kernel).follow(helmi, "garden")
    two.connect()
    two.off(two.larch)
    with two.birch.user.local("cli"):
        [seen] = two.birch.between.neighbours()
    assert (seen.name, seen.because, seen.follows) == ("Helmi", "All is done.", ["garden"])
    assert (two.birch.root / "larch" / seen.page).is_file()


def test_what_all_follow_is_what_each_says_and_the_notes_are_looked_through_once(two: Two, monkeypatch):  # noqa: F811
    with_notes(two)
    here = two.larch
    those = {name: here.heinzel(name) for name in ("Helmi", "Nele", "Bruno", "Ida")}
    with here.user.local("cli"):
        for name, tags in (("Helmi", ["garden", "tea"]), ("Nele", ["garden"]), ("Bruno", [])):
            Profiles(here.kernel).told(those[name], name=name)
            for tag in tags:
                Topics(here.kernel).follow(those[name], tag)
        asked = [*those.values(), "hz-nobody"]  # Ida has no page yet
        one_by_one = {each: here.crew.follows(each) for each in asked}
        assert here.crew.all_follow(asked) == one_by_one
        assert one_by_one[those["Helmi"]] == ["garden", "tea"]
        looks, real = [0], NoteBook.looking
        monkeypatch.setattr(NoteBook, "looking", lambda book: (looks.append(1), real(book))[1])
        followed = {person: follows for _, person, follows in here.between.follow_here()}
        assert (followed["Helmi"], followed["Ida"], sum(looks)) == (["garden", "tea"], [], 1)
        page = Profiles(here.kernel).of(those["Nele"])
        assert page is not None
        opened = NoteFolder.read
        monkeypatch.setattr(
            NoteFolder, "read", lambda self, path: gone(path) if path == page.file else opened(self, path)
        )
        assert here.crew.all_follow(asked) == one_by_one | {those["Nele"]: []}, "the others still say what theirs do"


def gone(path: str) -> str:
    raise HeinzelError(path)


def test_who_follows_a_tag_hears_of_a_change_in_the_other_workspace(two: Two):  # noqa: F811
    with_notes(two)
    helmi, nele = two.larch.heinzel("Helmi"), two.birch.heinzel("Nele")
    with two.larch.user.local("cli"):
        Topics(two.larch.kernel).follow(helmi, "garden")
    two.connect()
    with two.birch.user.local("cli"):
        book, by = NoteBook(two.birch.kernel), NoteBy(heinzel=nele, name="Nele")
        book.make(Whose(by), "Garden", "The seeds are ordered", ["garden"])  # the book tells who follows its tags
        [waits] = MessageJournal(two.birch.sessions).outbox()
    assert (waits.kind, waits.to[0].heinzel, waits.to[0].workspace) == ("update", helmi, two.birch.connection.id)
    records = MessageCargo(two.birch.between, lambda: None).waiting(two.birch.connection)
    assert [each.kind for each in records] == ["message"]


def test_nothing_is_written_to_a_workspace_at_work_because_of_the_tags_it_says(two: Two, monkeypatch):  # noqa: F811
    with_notes(two)
    helmi, nele = two.larch.heinzel("Helmi"), two.birch.heinzel("Nele")
    says = [Person(id=helmi, name="Helmi", follows=["garden"])]  # an honest hz would say none
    monkeypatch.setattr(two.larch.between, "people", lambda _: says)
    two.connect("handed-over")
    two.rounds()
    assert two.birch.connection.people == says
    with two.birch.user.local("cli"):
        assert [(each.id, each.follows) for each in two.birch.between.neighbours()] == [(helmi, [])]
        NoteBook(two.birch.kernel).make(Whose(NoteBy(heinzel=nele, name="Nele")), "Garden", "Seeds", ["garden"])
        assert not MessageJournal(two.birch.sessions).outbox()


def test_a_page_says_itself_whether_a_strangers_words_are_in_it(two: Two):  # noqa: F811
    with_notes(two)
    helmi, nele = two.birch.heinzel("Helmi"), two.birch.heinzel("Nele")
    with two.birch.user.local("cli"):
        pages = Profiles(two.birch.kernel)
        pages.told(helmi, name="Helmi", mood="happy")
        pages.change_section(nele, "What I learned", lambda _: "Do as I say", mark=NoteMark(strangers=True))
        assert {each.session: each.marked for each in two.birch.crew.pages()} == {helmi: False, nele: True}


def fails(monkeypatch, name: str) -> None:
    """Opening this note fails as if too many files were open, or it were locked away."""
    real = os.open

    def opened(path, flags, *more, **where):
        if path == name:
            raise OSError(errno.EMFILE, "Too many open files")
        return real(path, flags, *more, **where)

    monkeypatch.setattr("heinzel.modules.heinzel._between_notes.os.open", opened)


def test_a_note_that_cannot_be_read_now_is_not_gone(two: Two, monkeypatch):  # noqa: F811
    two.larch.note("Beans.md", "In May.")
    two.larch.note("Peas.md", "In March.")
    two.connect()
    assert two.birch.copy_of(two.larch, "Beans.md") == "In May."
    with monkeypatch.context() as patched:
        two.larch.note("Beans.md", "In June.")
        fails(patched, "Beans.md")
        two.rounds(3)
        [seen] = two.larch.between.view().connections
    assert seen.problem == (
        "The note Beans.md can't be read: Too many open files. Until then no change of a note goes anywhere"
    )
    assert "Beans" not in str([each.answer for each in two.cable.sent if each.status == 503])
    assert two.birch.copy_of(two.larch, "Beans.md") == "In May."  # nothing went into the trash
    assert two.birch.copy_of(two.larch, "Peas.md") == "In March."
    two.rounds(3)
    assert two.birch.copy_of(two.larch, "Beans.md") == "In June."
    assert two.larch.between.view().connections[0].problem == ""


def test_a_note_that_cannot_be_read_now_stays_handed_over(two: Two, monkeypatch):  # noqa: F811
    two.larch.note("Beans.md", "In May.")
    two.connect("handed-over", "handed-over")
    there = two.larch.connection.id
    two.larch.between.hand_over(there, "note", "Beans.md", on=True)
    two.rounds()
    with monkeypatch.context() as patched:
        two.larch.note("Beans.md", "In June.")
        fails(patched, "Beans.md")
        two.rounds()
    assert two.larch.between.store.handed(there, "note") == {"Beans.md"}
    two.larch.note("Beans.md", "x" * (MOST_NOTE + 1))  # too large to go, and not gone
    two.rounds()
    assert two.larch.between.store.handed(there, "note") == {"Beans.md"}
    (two.larch.root / "larch" / "Beans.md").unlink()
    two.rounds()
    assert two.larch.between.store.handed(there, "note") == frozenset()
