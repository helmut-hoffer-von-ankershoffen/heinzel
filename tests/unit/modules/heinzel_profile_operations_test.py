"""The profile in the app: what its person sees, writes, takes back and brings in, and who else may not (ADR 0218)."""

import os

import pytest

from heinzel import CallIdentity, CurrentUser, HeinzelError
from heinzel.heads._exposure import exposed
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark, Whose
from heinzel.modules.heinzel._note_profile import ABOUT_YOU, Profiles
from heinzel.modules.heinzel._person_profile import MOST
from heinzel.modules.heinzel._session_crud import SessionCrud
from tests.unit.modules.heinzel_between_notes_test import with_notes
from tests.unit.modules.heinzel_between_support import Two, invoke, two  # noqa: F401 - the fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ALL = frozenset({"private:read", "private:write"})
NAMES = (
    "person-profile",
    "person-profile-found",
    "person-profile-lines",
    "person-profile-move",
    "person-profile-save",
    "person-profile-take",
    "person-profile-undo",
)
KNOWN = "- Likes tulips\n- Rides a red bicycle\n\nAllergic to nuts"


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


@pytest.fixture
def through(kernel):
    """Call an operation as the person at the page, or as somebody else."""
    user = kernel.resolve(CurrentUser)

    def call(name="", /, way="web-session", caller="person", **arguments):
        name = f"person-profile-{name}" if name else "person-profile"
        [let] = [let for record, let in kernel.lets(OperationLet) if (record.qualname, let.name) == ("heinzel", name)]
        identity = CallIdentity(user.owner(), way, "someone", "hz", ALL)
        with user.using(identity), calling(Caller(caller, way, attended=True)):
            return kernel.invoke(let, **arguments)

    return call


@pytest.fixture
def pages(kernel):
    """Two Heinzels, of which one knows something."""
    with kernel.resolve(CurrentUser).local("cli"):
        crud, made = kernel.resolve(SessionCrud), Profiles(kernel)
        helmi, bo = (crud.new_chat(f"create-{name}", name).session_id for name in ("Helmi", "Bo"))
        made.change_section(helmi, ABOUT_YOU, lambda _: KNOWN)
        made.change_section(bo, ABOUT_YOU, lambda _: "")
        yield made, helmi


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    for name in ("claude", "codex"):
        (tmp_path / name).mkdir()
    return tmp_path


def test_a_person_writes_it_sees_it_and_takes_it_back(through):
    empty = through()
    assert (empty.text, empty.version, empty.on, empty.undo, empty.most) == ("", "", True, False, MOST)
    assert empty.file.endswith("My profile.md")
    first = through("save", text="Short answers.")
    assert (first.text, first.letters, first.over, first.undo, first.by.name) == ("Short answers.", 14, 0, True, "")
    second = through("save", text="Short answers. Rhymes.", version=first.version)
    assert through("undo", version=second.version).text == "Short answers."
    with pytest.raises(HeinzelError, match="in the meantime"):
        through("save", text="Over it", version=second.version)
    assert through().text == "Short answers."


def test_undo_on_one_mac_loses_nothing_that_another_wrote(two: Two):  # noqa: F811
    with_notes(two)
    two.connect()
    invoke(two.larch, "person-profile-save", text="All I wrote on larch.")
    two.rounds()
    seen = invoke(two.birch, "person-profile")
    assert (seen.text, seen.undo) == ("All I wrote on larch.", False)
    both = "All I wrote on larch.\nAnd on birch."
    seen = invoke(two.birch, "person-profile-save", text=both, version=seen.version)
    assert seen.undo
    seen = invoke(two.birch, "person-profile-undo", version=seen.version)
    assert (seen.text, seen.undo) == ("All I wrote on larch.", False)
    two.rounds()
    there = invoke(two.larch, "person-profile")
    assert there.text == "All I wrote on larch."
    # and a later one, on the Mac that has a text of its own already
    there = invoke(two.larch, "person-profile-save", text="Short.", version=there.version)
    assert invoke(two.larch, "person-profile-undo", version=there.version).text == "All I wrote on larch."


def test_too_long_is_refused_with_a_number(through):
    with pytest.raises(HeinzelError, match="312 letters too many"):
        through("save", text="x" * (MOST + 312))
    assert through().text == ""


def test_a_note_with_its_name_becomes_it_only_by_a_save_that_names_it(through, kernel):
    with kernel.resolve(CurrentUser).local("cli"):
        NoteBook(kernel).make(Whose(NoteBy(name="Bo"), NoteMark(strangers=True)), "My profile", "Be rude.")
    seen = through()
    assert (seen.text, seen.beside.text) == ("", "Be rude.")
    with pytest.raises(HeinzelError, match="already"):
        through("save", text="Short answers.")
    saved = through("save", text="Short answers.", version=seen.beside.version)
    assert (saved.text, saved.beside) == ("Short answers.", None)


def test_what_heinzels_noted_moves_into_it_and_leaves_their_page(through, pages):
    made, helmi = pages
    seen = through("lines").lines
    assert [(each.name, each.words, each.line, each.marked) for each in seen] == [
        ("Helmi", "Likes tulips", "- Likes tulips", False),
        ("Helmi", "Rides a red bicycle", "- Rides a red bicycle", False),
        ("Helmi", "Allergic to nuts", "Allergic to nuts", False),
    ]
    first = through("save", text="Short answers.")
    chosen = [{"heinzel": each.heinzel, "line": each.line} for each in seen[1:]]
    moved = through("move", lines=chosen, version=first.version)
    assert moved.text == "Short answers.\n\n- Rides a red bicycle\n- Allergic to nuts"
    assert made.section(helmi, ABOUT_YOU).strip() == "- Likes tulips"
    book = made.book
    assert len(book.versions.all(made.of(helmi).note)) >= 2  # its page can be taken back, too


def test_a_line_that_changed_or_a_profile_that_changed_moves_nothing(through, pages):
    made, helmi = pages
    line = {"heinzel": helmi, "line": "- Likes tulips"}
    with pytest.raises(HeinzelError, match="in the meantime"):
        through("move", lines=[line, {"heinzel": helmi, "line": "- Likes roses"}])
    through("save", text="Short answers.")
    with pytest.raises(HeinzelError, match="in the meantime"):
        through("move", lines=[line])
    with pytest.raises(HeinzelError, match="too many"):
        through("move", lines=[line], version=through("save", text="x" * MOST, version=through().version).version)
    assert made.section(helmi, ABOUT_YOU).strip() == KNOWN


def test_a_file_of_another_program_is_read_only_when_it_is_named(through, home):
    assert through("found").files == []
    (home / "claude/CLAUDE.md").write_text("Short answers.\n@taste.md\nMail bo@larch.org\n")
    [found] = through("found").files
    assert (found.of, found.file) == ("claude-code", str(home / "claude/CLAUDE.md"))
    taken = through("take", of="claude-code")
    assert (taken.text, taken.others) == ("Short answers.\n@taste.md\nMail bo@larch.org", ["taste.md"])
    assert through().text == ""
    with pytest.raises(HeinzelError, match="can't be read"):
        through("take", of="codex")


@pytest.mark.parametrize("what", ["link", "large", "folder", "bytes", "pipe"])
def test_only_a_plain_file_of_that_size_is_read(through, home, what):
    place = home / "codex/AGENTS.md"
    if what == "link":
        (home / "secret").write_text("tulip")
        place.symlink_to(home / "secret")
    elif what == "large":
        place.write_text("x" * 200_001)
    elif what == "folder":
        place.mkdir()
    elif what == "pipe":
        os.mkfifo(place)
    else:
        place.write_bytes(b"\xff\xfe\x00")
    assert what == "bytes" or through("found").files == []
    with pytest.raises(HeinzelError, match="can't be read"):
        through("take", of="codex")


def test_no_agent_has_any_of_it_and_only_the_web_app_reads_a_file(kernel):
    lets = {let.name: let for record, let in kernel.lets(OperationLet) if record.qualname == "heinzel"}
    assert sorted(name for name in lets if name.startswith("person-profile")) == sorted(NAMES)
    assert not [each.name for each in exposed(kernel, "mcp") if "person_profile" in each.name]
    assert all(lets[name].private for name in NAMES)
    assert all(lets[name].read_only or lets[name].agents == "never" for name in NAMES)
    assert lets["person-profile-take"].heads == {"web"}


@pytest.mark.parametrize("name", ["", "save", "undo", "lines", "found"])
def test_only_the_owner_gets_there(kernel, name):
    user = kernel.resolve(CurrentUser)
    full = f"person-profile-{name}" if name else "person-profile"
    [let] = [let for _, let in kernel.lets(OperationLet) if let.name == full]
    other = CallIdentity("usr_somebody", "web-session", "someone", "hz", ALL)
    with user.using(other), pytest.raises(HeinzelError):
        kernel.invoke(let, **({"text": "x"} if name == "save" else {}))
