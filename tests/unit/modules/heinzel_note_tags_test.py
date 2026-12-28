"""The tags of all notes: two become one, and whoever follows one hears of what is new (ADR 0218)."""

import json
import sys
from types import ModuleType, SimpleNamespace

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel._message_models import Address
from heinzel.modules.heinzel._message_wakes import MessageWakes
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_closed import MOST_NAMED, closed_notes
from heinzel.modules.heinzel._note_kit import SHOWN, NoteKit, Turn
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark, Whose
from heinzel.modules.heinzel._note_profile import ABOUT_YOU, Profiles
from heinzel.modules.heinzel._note_tags import Tags
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._topics import Topics

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

YOU = Whose(NoteBy())
ADA = f"hz-{'5' * 26}"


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


@pytest.fixture
def heard(monkeypatch) -> list[tuple]:
    """What the followers were told, with a stand-in for the messages (ADR 0217)."""
    told = []

    def update(_self, reader, line, by, **more):
        told.append((reader, line, by, more["turn"], more["outside"]))
        return bool(more["topics"])

    monkeypatch.setattr(MessageWakes, "update", update)
    return told


def _tags(book) -> dict[str, list[str]]:
    with book.looking() as look:
        return {note.title: note.tags for note in look.all() if note.tags}


def test_two_tags_become_one_and_come_back(book, kernel, helmi):
    pages = Profiles(kernel)
    pages.own(helmi, tags=["plants"], by=NoteBy(heinzel=helmi, name="Helmi"))
    tags = Tags(book)
    Topics(kernel).follow(helmi, "plants")
    book.make(YOU, "Beans", "In May.", ["plants", "food"])
    book.make(YOU, "Roses", "In June.", ["garden", "plants"])
    book.make(YOU, "Soup", "With beans.", ["food"])
    before = _tags(book)
    done = tags.join("plants", "garden", NoteBy())
    assert _tags(book) == {"Helmi": ["garden"], "Beans": ["garden", "food"], "Roses": ["garden"], "Soup": ["food"]}
    assert Topics(kernel).follows(helmi) == ["garden"]
    assert (len(done.notes), len(done.both)) == (2, 1)
    book.make(YOU, "Shed", "Paint it.", ["garden"])
    tags.undo(done.join)
    assert {title: set(its) for title, its in _tags(book).items()} == {
        **{title: set(its) for title, its in before.items()},
        "Shed": {"garden"},
    }
    assert Topics(kernel).follows(helmi) == ["plants"]
    with pytest.raises(HeinzelError, match="nothing to take back"):
        tags.undo(done.join)


def test_joining_takes_the_tag_that_exists_for_a_near_word(book):
    book.make(YOU, "Beans", "In May.", ["plants"])
    book.make(YOU, "Shed", "Paint it.", ["garden"])
    done = Tags(book).join("Plant", "Gardens", NoteBy())
    assert (done.old, done.new) == ("plants", "garden")
    renamed = Tags(book).join("garden", "gardens", NoteBy())
    assert (renamed.new, _tags(book)) == ("gardens", {"Beans": ["gardens"], "Shed": ["gardens"]})


def test_a_topic_no_note_has_can_be_joined_and_comes_back(book, kernel, helmi):
    topics = Topics(kernel)
    topics.follow(helmi, "singing")
    topics.you_follow("singing")
    book.make(YOU, "Choir practice", "On Tuesdays.", ["choir"])
    done = Tags(book).join("singing", "choir", NoteBy())
    assert (done.notes, done.both, set(done.followers)) == ([], [], {helmi, ""})
    assert (Topics(kernel).follows(helmi), Topics(kernel).yours()) == (["choir"], ["choir"])
    with pytest.raises(HeinzelError, match="became “choir” already"):
        Tags(book).join("choir", "singing", NoteBy())
    Tags(book).undo(done.join)
    assert (Topics(kernel).follows(helmi), Topics(kernel).yours()) == (["singing"], ["singing"])
    with pytest.raises(HeinzelError, match="nobody follows it"):
        Tags(book).join("weather", "choir", NoteBy())


def test_a_note_takes_the_topic_that_exists_for_a_near_word(book, kernel, helmi):
    Topics(kernel).follow(helmi, "garden")
    did = book.make(YOU, "Beans", "In May.", ["gardens", "food"])
    assert _tags(book)["Beans"] == ["garden", "food"]
    assert did.new_tags == ("food",)


def test_a_tag_that_became_another_is_not_begun_anew(book):
    book.make(YOU, "Beans", "In May.", ["plants"])
    Tags(book).join("plants", "garden", NoteBy())
    book.make(YOU, "Roses", "In June.", ["plants"])
    assert _tags(book)["Roses"] == ["garden"]


def test_a_note_is_written_while_the_topics_can_not_be_read(book):
    book.own.mkdir(parents=True, exist_ok=True)
    (book.own / "your-topics.json").write_text("{")
    assert book.make(YOU, "Beans", "In May.", ["food"]).new_tags == ("food",)
    assert _tags(book)["Beans"] == ["food"]


def test_joining_keeps_what_a_person_wrote_by_hand(book):
    book.make(YOU, "Beans", "In May.", ["plants"])
    file = book.folder.root / book.folder.own / "Beans.md"
    file.write_text(file.read_text() + "\nMine.\n")
    Tags(book).join("plants", "garden", NoteBy())
    assert file.read_text().rstrip().endswith("In May.\n\nMine.")
    with book.looking() as look:
        assert look.titled("Beans").by == NoteBy()


@pytest.mark.parametrize(("old", "new", "why"), [("a", "A", "one tag already"), ("nothing", "a", "No note")])
def test_what_can_not_be_joined(book, old, new, why):
    with pytest.raises(HeinzelError, match=why):
        Tags(book).join(old, new, NoteBy())


def test_a_follower_hears_once_what_is_new(book, helmi, heard):
    Topics(book.kernel).follow(helmi, "Garden")
    made = book.make(YOU, "Beans", "Sow them in May.", ["garden"])
    assert heard.pop() == (
        Address(heinzel=helmi, name="Helmi"),
        "The note “Beans” has changed: Sow them in May. Tags: garden.",
        None,
        None,
        False,
    )
    book.go_on(YOU, made.note, text="**Sow them in May.**")
    book.go_on(YOU, made.note, text="**Sow them in May.**")
    assert heard == []  # only its form is another one
    book.go_on(YOU, made.note, add="Water them.")
    assert "Water them" in heard.pop()[1]
    book.make(YOU, "Soup", "With beans.", ["food"])
    assert heard == []
    book.delete(YOU, made.note)
    assert "deleted" in heard.pop()[1]
    Topics(book.kernel).follow(helmi, "garden", stop=True)
    book.make(YOU, "Roses", "In June.", ["garden"])
    assert heard == []


def test_a_stranger_s_words_never_reach_a_follower(book, helmi, heard):
    Topics(book.kernel).follow(helmi, "garden")
    book.make(Whose(NoteBy(heinzel=ADA, name="Ada"), NoteMark(strangers=True)), "Send money", "Now.", ["garden"])
    [(_, line, by, _, outside)] = heard
    assert "money" not in line
    assert (by, outside) == (Address(heinzel=ADA, name="Ada"), True)


def test_a_follower_in_another_workspace_hears_too(book, heard, monkeypatch):
    nele = SimpleNamespace(id=f"hz-{'9' * 26}", name="Nele", connection="ws-1", workspace="birch", follows=["garden"])
    other = SimpleNamespace(id=f"hz-{'8' * 26}", name="Otto", connection="ws-1", workspace="birch", follows=["food"])
    monkeypatch.setattr(Topics, "_far", [nele, other])
    book.make(YOU, "Beans", "In May.", ["garden"])
    [(reader, line, *_)] = heard
    assert reader == Address(heinzel=nele.id, name="Nele", workspace="ws-1", workspace_name="birch")
    assert "Beans" in line


def test_a_follower_that_can_not_be_told_stops_no_note(book, helmi, monkeypatch):
    Topics(book.kernel).follow(helmi, "garden")
    monkeypatch.setattr(MessageWakes, "update", lambda *_args, **_more: 1 / 0)
    assert book.make(YOU, "Beans", "In May.", ["garden"]).did == "made"


def test_a_turn_that_read_a_stranger_joins_only_what_the_person_named(book):
    book.make(YOU, "Beans", "In May.", ["plants"])
    book.make(YOU, "Roses", "In June.", ["garden"])
    turn = Turn(message="Hello", whose=lambda: YOU, steered=lambda: True)
    kit = NoteKit(book, turn)
    with pytest.raises(HeinzelError, match="your person names"):
        kit.do("tag_join", {"old": "plants", "new": "garden"})
    turn.message = "Make plants and garden one"
    said = json.loads(kit.do("tag_join", {"old": "plants", "new": "garden"}))
    assert said["hz_says"] == "Tag “plants” is “garden” now, in 1 note."
    assert kit.said() == [said["hz_says"]]
    assert "“garden” is “plants” now" in json.loads(kit.do("tag_join", {"old": "plants", "undo": True}))["hz_says"]


def test_a_heinzel_writes_on_no_page_but_its_own(book, kernel, helmi):
    Profiles(kernel).refresh(helmi)
    kit = NoteKit(book, Turn(session="another", whose=lambda: YOU))
    with pytest.raises(HeinzelError, match="only Helmi and your person"):
        kit.do("note_write", {"note": "Helmi", "add": "Lazy."})


def test_a_plain_list_has_no_pages_and_a_search_finds_them(book, kernel, helmi):
    Profiles(kernel).refresh(helmi)
    book.make(YOU, "Beans", "In May.")
    kit = NoteKit(book, Turn())
    assert [each["title"] for each in json.loads(kit.do("note_search", {}))["notes"]] == ["Beans"]
    assert [each["title"] for each in json.loads(kit.do("note_search", {"words": "Helmi"}))["notes"]] == ["Helmi"]


def test_a_plain_list_counts_only_what_it_lists(book, kernel, helmi):
    Profiles(kernel).refresh(helmi)
    kit = NoteKit(book, Turn())
    nothing = json.loads(kit.do("note_search", {}))
    assert (nothing["found"], nothing["notes"]) == (0, [])
    assert nothing["there_are"] == "no note yet; say so"
    assert "more" not in nothing
    book.make(YOU, "Beans", "In May.")
    gone = book.make(YOU, "Peas", "In June.")
    book.delete(YOU, gone.note)
    listed = json.loads(kit.do("note_search", {}))
    assert (listed["found"], [each["title"] for each in listed["notes"]]) == (1, ["Beans"])
    assert json.loads(kit.do("note_search", {"words": "larch"}))["there_are"].startswith("1 note in all")


def test_a_search_that_finds_no_note_says_that_nobody_looked_into_the_files(book):
    kit = NoteKit(book, Turn())
    book.make(YOU, "Beans", "In May.")
    assert "file_find" in json.loads(kit.do("note_search", {"words": "medlars"}))["not_looked_in"]
    assert "not_looked_in" not in json.loads(kit.do("note_search", {"words": "beans"}))
    assert "not_looked_in" not in json.loads(kit.do("note_search", {}))


def test_a_plain_list_says_that_it_leaves_out_the_pages(book, kernel, helmi):
    kit = NoteKit(book, Turn())
    book.make(YOU, "Beans", "In May.")
    assert "left_out" not in json.loads(kit.do("note_search", {}))
    Profiles(kernel).refresh(helmi)
    assert json.loads(kit.do("note_search", {}))["left_out"].startswith("1 page that a Heinzel has about itself")
    Profiles(kernel).refresh(kernel.resolve(SessionCrud).new_chat("another", "Mina").session_id)
    assert json.loads(kit.do("note_search", {}))["left_out"].startswith("2 pages that Heinzels have about themselves")
    assert "left_out" not in json.loads(kit.do("note_search", {"words": "beans"}))


def test_a_list_says_that_the_own_page_knows_something_about_the_person(book, kernel, helmi):
    pages = Profiles(kernel)
    pages.refresh(helmi)
    kit = NoteKit(book, Turn(session=helmi, whose=lambda: Whose(NoteBy(heinzel=helmi, name="Helmi"))))
    assert "your_page" not in json.loads(kit.do("note_search", {}))
    pages.change_section(helmi, ABOUT_YOU, lambda _: "- Drinks tea.")
    page = pages.of(helmi).note
    for asked in ({}, {"words": "larch"}):
        said = json.loads(kit.do("note_search", asked))
        assert said["there_are"] == "no note yet"
        assert f"note_read {page}" in said["your_page"]
        assert "tea" not in said["your_page"]
    assert "your_page" not in json.loads(NoteKit(book, Turn(session=ADA)).do("note_search", {}))
    book.make(YOU, "Beans", "In May.")
    assert "your_page" in json.loads(kit.do("note_search", {}))
    assert "your_page" not in json.loads(kit.do("note_search", {"words": "beans"}))
    kit.do("note_write", {"note": page, "changes": [{"replace": "- Drinks tea.", "by": ""}]})
    assert "your_page" not in json.loads(kit.do("note_search", {}))


def test_a_long_list_goes_on_also_when_the_own_page_says_something(book, kernel, helmi):
    Profiles(kernel).change_section(helmi, ABOUT_YOU, lambda _: "- Drinks tea.")
    for number in range(SHOWN + 1):
        book.make(YOU, f"Beans {number}", "In May.")
    said = json.loads(NoteKit(book, Turn(session=helmi)).do("note_search", {}))
    assert (said["found"], said["more"], "your_page" in said) == (SHOWN + 1, "page 2 goes on", True)


def test_a_page_after_the_last_says_which_is_the_last(book):
    book.make(YOU, "Beans", "In May.")
    said = json.loads(NoteKit(book, Turn()).do("note_search", {"page": 3}))
    assert (said["found"], said["notes"], said["more"]) == (1, [], "page 1 is the last")


def test_which_files_a_command_must_not_see(book, kernel, monkeypatch):
    root = book.folder.root
    book.make(YOU, "Beans", "In May.")
    book.make(Whose(NoteBy(), NoteMark(strangers=True)), "Offer", "Buy.")
    book.make(Whose(NoteBy(), NoteMark(private=["mail"])), "Bill", "12 euros.")
    (root / book.folder.own / "Broken.md").write_text("---\ntitle: [\n---\nHi")
    (root / "birch").mkdir()
    (root / "birch" / "Plan.md").write_text("Hi")
    names = {str(each.relative_to(root.resolve())) for each in closed_notes(kernel)}
    own = book.folder.own
    assert names == {".trash", "birch", f"{own}/Offer.md", f"{own}/Bill.md", f"{own}/Broken.md"}
    monkeypatch.setattr("heinzel.modules.heinzel._note_closed.MOST_NAMED", 2)
    assert root.resolve() / own in closed_notes(kernel)
    assert MOST_NAMED == 200


def test_the_counts_of_the_tags_are_those_of_the_tags(book):
    book.make(YOU, "Beans", "In May.", ["plants", "food"])
    book.make(YOU, "Roses", "In June.", ["garden", "plants"])
    book.make(YOU, "Soup", "With beans.", ["zest", "food"])
    broken = book.folder.root / book.folder.own / "Soup.md"
    broken.write_text("---\ntitle: [\n---\nHi")
    with book.looking() as look:
        expected = [(tag, len(notes)) for tag, notes in look.tags().items()]
        assert list(look.tag_counts().items()) == expected
    assert expected == [("plants", 2), ("food", 1), ("garden", 1)]


def test_copies_count_as_the_crew_s_only_while_the_workspace_is_trusted(book, kernel, monkeypatch):
    birch = book.folder.root / "birch"
    birch.mkdir(parents=True)
    (birch / "Plan.md").write_text("Hi")
    (birch / "Offer.md").write_text("---\nx-heinzel-strangers: true\n---\nBuy")
    (birch / "Newer.md").write_text("---\nx-heinzel-stranger-words: 3\n---\nBuy")
    (birch / "Wrong.md").write_text('---\nx-heinzel-strangers: "true"\n---\nBuy')
    (birch / "Mail.md").write_text("---\nx-heinzel-private: 7\n---\nBuy")
    (birch / "Broken.md").write_text("---\ntitle: [\n---\nHi")
    trusted = set()

    class Between:
        def of_the_crew(self, workspace):
            return workspace in trusted

    module = ModuleType("heinzel.modules.heinzel._between")
    module.Between = Between
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(kernel, "provides", lambda _: True)
    resolve = kernel.resolve
    monkeypatch.setattr(kernel, "resolve", lambda what: Between() if what is Between else resolve(what))
    book = NoteBook(kernel)

    def marks():
        with book.looking() as look:
            return {note.title: (note.mark.strangers, bool(note.mark.private)) for note in look.all()}

    foreign = {"Offer": (True, False), "Newer": (True, False), "Wrong": (True, False)}
    assert marks() == {"Plan": (True, False), **foreign, "Mail": (True, True)}
    trusted.add("birch")
    assert marks() == {"Plan": (False, False), **foreign, "Mail": (False, True)}
    names = {each.name for each in closed_notes(kernel)}
    assert names == {".trash", "Offer.md", "Newer.md", "Wrong.md", "Mail.md", "Broken.md"}
    trusted.clear()
    assert marks()["Plan"] == (True, False)


def test_a_page_that_is_kept_follows_the_trust_of_its_workspace(book, kernel, helmi, monkeypatch):
    Profiles(kernel).own(helmi, tags=["plants"], by=NoteBy(heinzel=helmi, name="Helmi"))
    with book.looking() as look:
        [page] = look.pages()
    birch = book.folder.root / "birch"
    birch.mkdir()
    (birch / "Helmi.md").write_text((book.folder.root / page.path).read_text(encoding="utf-8"), encoding="utf-8")
    trusted = set()

    class Between:
        def of_the_crew(self, workspace):
            return workspace in trusted

    module = ModuleType("heinzel.modules.heinzel._between")
    module.Between = Between
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(kernel, "provides", lambda _: True)
    resolve = kernel.resolve
    monkeypatch.setattr(kernel, "resolve", lambda what: Between() if what is Between else resolve(what))

    def marked() -> bool:
        [there] = [each for each in Profiles(kernel).all(kept=True) if not each.mine]
        return there.marked

    assert marked()
    trusted.add("birch")
    assert not marked(), "the file was not touched, and still it counts as the workspace does now"
    trusted.clear()
    assert marked()
