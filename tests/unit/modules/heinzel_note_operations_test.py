"""The notes in the app and at a terminal: what a person sees and does, and who else may not (ADR 0218)."""

import pytest

from heinzel import CallIdentity, CurrentUser, HeinzelError
from heinzel.heads._exposure import exposed
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark, Whose
from heinzel.modules.heinzel._note_profile import BY_HZ, HEADINGS
from heinzel.modules.heinzel._session_crud import SessionCrud

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ALL = frozenset({"private:read", "private:write"})
HELMI = Whose(NoteBy(heinzel="hz-1", name="Helmi", turn="t-1"))


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


@pytest.fixture
def through(kernel):
    """Call an operation as the person at the page, or as somebody else."""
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
def nele(book) -> str:
    book.make(HELMI, "Visit", "[[Nele]] comes with [[Bo]] on 2 January 2027.", ["family"])
    return book.make(HELMI, "Nele", "My sister. Allergic to nuts.", ["family", "health"]).note


def test_the_list_says_where_the_notes_are_and_who_wrote_them(through, book, nele):
    seen = through("notes")
    assert (seen.folder, seen.workspace, seen.kept, seen.found) == (str(book.folder.root), book.folder.own, 2, 2)
    first = seen.notes[0]
    assert (first.title, first.by.name, first.mine, first.links, first.begins) == (
        "Nele",
        "Helmi",
        True,
        1,
        "My sister. Allergic to nuts.",
    )
    assert [(each.tag, each.notes, each.by) for each in seen.tags] == [
        ("family", 2, ["Helmi"]),
        ("health", 1, ["Helmi"]),
    ]
    assert [each.title for each in through("notes", words="nut allergy").notes] == ["Nele"]
    assert [each.title for each in through("notes", tag="health").notes] == ["Nele"]
    assert through("notes", turn="t-1").found == 2
    assert through("notes", turn="t-2").found == 0


def test_one_note_has_its_links_both_ways(through, book, nele):
    visit = through("notes", words="visit").notes[0].note
    seen = through("note", note=visit)
    assert [(each.title, each.note) for each in seen.links_to] == [("Nele", nele), ("Bo", None)]
    back = through("note", note=nele).linked_from
    assert [(each.title, each.around) for each in back] == [("Visit", "Nele comes with Bo on 2 January 2027.")]
    through("note-delete", note=nele)
    [gone, never] = through("note", note=visit).links_to
    assert gone.deleted is not None
    assert never.deleted is None


def test_a_person_writes_corrects_and_takes_back(through, book, nele):
    seen = through("note", note=nele)
    saved = through("note-save", note=nele, text="My sister. She can eat nuts again.", version=seen.version)
    assert (saved.text, saved.row.by.name, len(saved.versions)) == ("My sister. She can eat nuts again.", "", 2)
    with pytest.raises(HeinzelError, match="in the meantime"):
        through("note-save", note=nele, text="Over it", version=seen.version)
    assert through("note", note=nele, number=1).text == "My sister. Allergic to nuts."
    assert through("note-undo", note=nele).text == "My sister. Allergic to nuts."
    made = through("note-save", title="Bo", text="Plays chess.")
    assert through("notes", words="chess").notes[0].note == made.row.note


def test_deleted_lies_in_the_trash_until_the_person_decides(through, book, nele):
    assert through("note-delete", note=nele).row.away is not None
    assert [each.title for each in through("notes").notes] == ["Visit"]
    assert [each.title for each in through("notes", away=True).notes] == ["Nele"]
    assert through("note-bring-back", note=nele).row.away is None
    with pytest.raises(HeinzelError, match="not in the trash"):
        through("note-drop", note=nele)
    through("note-delete", note=nele)
    assert through("note-drop", note=nele).notes == []
    with pytest.raises(HeinzelError, match="no such note"):
        through("note", note=nele)


def test_a_person_can_say_that_a_marked_note_is_fine(through, book):
    marked = Whose(HELMI.by, NoteMark(strangers=True))
    note = book.make(marked, "Offer", "900 euros.").note
    assert through("note", note=note).row.mark.strangers
    assert not through("note-save", note=note, text="900 euros.", checked=True).row.mark


def test_the_page_of_a_heinzel_is_found_by_the_heinzel_and_saved_in_parts(through, book, kernel):
    crud = kernel.resolve(SessionCrud)
    first, second = (crud.new_chat(f"create-{number}", "Helmi").session_id for number in (1, 2))
    page = through("note", heinzel=second)
    assert (page.row.heinzel, page.row.kind, page.row.by.name) == (second, "Heinzel", "hz")
    assert through("note", heinzel=first).row.note != page.row.note
    assert [(each.heading, each.by_hz) for each in page.sections] == [(each, each in BY_HZ) for each in HEADINGS]
    saved = through("note-section-save", heinzel=second, heading="What I learned", text="Ask first.", before="")
    assert [each.text for each in saved.sections if each.heading == "What I learned"] == ["Ask first."]
    with pytest.raises(HeinzelError, match="changed in the meantime"):
        through("note-section-save", heinzel=second, heading="What I learned", text="Never ask.", before="")
    with pytest.raises(HeinzelError, match="hz writes"):
        through("note-section-save", heinzel=second, heading="When I work", text="Never.", before="")


def test_a_heinzel_nobody_knows_gets_no_page(through, book):
    with pytest.raises(HeinzelError):
        through("note", heinzel="hz-01MARYM0W2C7QDTHBXKWNKNBD8")
    with pytest.raises(HeinzelError, match="either a note or a Heinzel"):
        through("note")
    assert through("notes").kept == 0


def test_the_graph_has_every_note_and_every_link(through, book, nele):
    seen = through("note-graph")
    names = {each.id: each.title for each in seen.nodes}
    assert sorted((names[each.source], names[each.target]) for each in seen.edges) == [
        ("Visit", "Bo"),
        ("Visit", "Nele"),
    ]
    assert [each.title for each in seen.nodes if each.missing] == ["Bo"]
    assert (seen.kept, seen.left_out) == (2, 0)
    near = through("note-graph", note=nele, steps=1)
    assert {each.title: each.steps for each in near.nodes} == {"Nele": 0, "Visit": 1, "Bo": None}
    small = through("note-graph", limit=1)
    assert ([each.title for each in small.nodes if not each.missing], small.left_out) == (["Visit"], 1)


@pytest.mark.parametrize("way", ["mcp-stdio", "daemon"])
def test_nobody_but_the_person_sees_or_writes_them(through, nele, way):
    for name, more in (("notes", {}), ("note", {"note": nele}), ("note-save", {"text": "x", "note": nele})):
        with pytest.raises(HeinzelError):
            through(name, way=way, caller="agent", **more)


def test_no_agent_is_offered_them_over_mcp(kernel):
    assert not [each.name for each in exposed(kernel, "mcp") if each.name.startswith("heinzel_note")]
