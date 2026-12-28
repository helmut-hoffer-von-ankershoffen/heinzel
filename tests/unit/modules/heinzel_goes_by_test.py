"""All that a Heinzel goes by, as its person sees it, and what only they decide (ADR 0242)."""

from datetime import datetime
from pathlib import Path

import pytest

from heinzel import CallIdentity, CurrentUser, HeinzelError
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _thing_folder
from heinzel.modules.heinzel._instruction_kept import InstructionBook, Stands
from heinzel.modules.heinzel._instructions import InstructionFiles
from heinzel.modules.heinzel._thing_folder import GivenFolder
from heinzel.modules.heinzel._thing_journal import ThingJournal
from tests.unit.modules.heinzel_thing_operations_test import switched_on  # noqa: F401 - a fixture
from tests.unit.modules.heinzel_thing_turn_test import Chat

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "switched_on")]

ALL = frozenset({"private:read", "private:write"})


@pytest.fixture
def pip(make_kernel, monkeypatch, tmp_path):
    """Pip, to whom Ada gave the folder of her shop."""
    home = tmp_path.resolve() / "home"
    top = home / "shop"
    (top / "web").mkdir(parents=True)
    (top / "AGENTS.md").write_text("Use tabs.")
    (top / "CLAUDE.md").write_text("@AGENTS.md\n")
    (top / "web" / "CLAUDE.md").write_text("Count twice.\n@~/mine.md\n@../docs.md")
    (top / "docs.md").write_text("The docs.")
    monkeypatch.setattr(_thing_folder, "_home", lambda: home)
    kernel = make_kernel(builtins=True)
    chat = Chat(kernel, kernel.resolve(CurrentUser))
    chat.kernel, chat.top = kernel, top
    with chat.user.local("web-session"):
        chat.given = ThingJournal(chat.crud, chat.session).give(str(top)).file
    return chat


@pytest.fixture
def through(pip):
    """Call an operation as the person at the page, or as somebody else."""

    def call(name, /, way="web-session", caller="person", **arguments):
        lets = pip.kernel.lets(OperationLet)
        [let] = [let for record, let in lets if (record.qualname, let.name) == ("heinzel", name)]
        identity = CallIdentity(pip.user.owner(), way, "someone", "hz", ALL)
        with pip.user.using(identity), calling(Caller(caller, way, attended=True)):
            return pip.kernel.invoke(let, session_id=pip.session, **arguments)

    return call


def files(found) -> list[tuple[str, str, str]]:
    return [(each.path, each.state, each.why) for each in found.rows if each.kind == "file"]


def one(found, path: str):
    [row] = [each for each in found.rows if (each.kind, each.path) == ("file", path)]
    return row


def test_all_of_it_stands_in_the_order_it_counts(pip, through):
    found = through("goes-by")
    assert [each.kind for each in found.rows if each.kind != "file"] == [
        "profile",
        "rules",
        "role",
        "learned",
        "skills",
    ]
    assert [each.kind for each in found.rows][-1] == "file"
    assert files(found) == [
        ("AGENTS.md", "on", ""),
        ("CLAUDE.md", "not-taken", "same-as"),
        ("web/CLAUDE.md", "on", ""),
        ("~/mine.md", "not-taken", "link-out"),
    ]
    assert (found.folders, found.whole, found.closed, found.turn_id) == (1, True, [], None)
    assert one(found, "CLAUDE.md").same_as == "AGENTS.md"
    assert one(found, "~/mine.md").named_in == "web/CLAUDE.md"
    top = one(found, "AGENTS.md")
    assert (top.name, top.folder, top.folder_name) == ("AGENTS.md", str(pip.top), "shop")
    assert (top.letters, top.by, top.by_name, top.last) == (len("Use tabs."), "unknown", "", "unknown")
    assert isinstance(top.at, datetime)
    assert top.ref == f"instructions:{top.digest}"
    assert "The docs." not in str(found)  # what stands in a file is read one by one


def test_looking_takes_nothing(pip, through):
    def written() -> int:
        with pip.user.local("web-session"):
            return len(pip.crud.repository.control_read(pip.session).events)

    before = written()
    through("goes-by")
    through("instructions-changes", folder=str(pip.top), path="AGENTS.md")
    assert written() == before


def test_what_the_last_answer_had_is_said_and_what_changed_since(pip, through):
    pip.says("Look", pip.given, calls=[("file_find", {"file": pip.given})])
    found = through("goes-by")
    assert found.recorded
    assert [(each.path, each.last) for each in found.rows if each.kind == "file" and each.ref] == [
        ("AGENTS.md", "yes"),
        ("web/CLAUDE.md", "no"),
    ]
    assert not one(found, "AGENTS.md").changed
    (pip.top / "AGENTS.md").write_text("Use spaces.")
    row = one(through("goes-by"), "AGENTS.md")
    assert (row.changed, row.state) == (True, "on")
    changes = through("instructions-changes", folder=str(pip.top), path="AGENTS.md")
    assert (changes.before, changes.after, changes.waits) == ("Use tabs.", "Use spaces.", False)


def test_the_switch_and_a_yes_to_the_very_text(pip, through, monkeypatch):
    where = {"folder": str(pip.top), "path": "AGENTS.md"}
    assert one(through("instructions-switch", **where, on=False), "AGENTS.md").state == "off"
    assert one(through("instructions-switch", **where, on=True), "AGENTS.md").state == "on"
    monkeypatch.setattr(InstructionBook, "_doubt", lambda *_: (True, None))
    row = one(through("goes-by"), "AGENTS.md")
    assert (row.state, row.goes_on) == ("waits", False)
    with pytest.raises(HeinzelError, match="has changed since you looked"):
        through("instructions-yes", **where, digest="0" * 24)
    (pip.top / "AGENTS.md").write_text("Another text.")
    with pytest.raises(HeinzelError, match="has changed since you looked"):
        through("instructions-yes", **where, digest=row.digest)
    row = one(through("goes-by"), "AGENTS.md")
    assert one(through("instructions-yes", **where, digest=row.digest), "AGENTS.md").state == "on"


@pytest.mark.parametrize(("way", "caller"), [("web-session", "agent"), ("mcp", "agent")])
def test_nobody_but_the_person_sees_or_decides_it(pip, through, way, caller):
    where = {"folder": str(pip.top), "path": "AGENTS.md"}
    asks = [
        ("goes-by", {}),
        ("instructions-changes", where),
        ("instructions-switch", where | {"on": False}),
        ("instructions-yes", where | {"digest": "0" * 24}),
    ]
    for name, more in asks:
        with pytest.raises(HeinzelError):
            through(name, way=way, caller=caller, **more)
    assert one(through("goes-by"), "AGENTS.md").state == "on"


def test_only_a_file_in_a_folder_it_has_can_be_named(pip, through):
    (pip.top.parent / "AGENTS.md").write_text("Above.")
    for folder, path in (
        (str(pip.top.parent), "AGENTS.md"),
        (str(pip.top), "../AGENTS.md"),
        (str(pip.top), "docs.md"),
        (str(pip.top / "web"), "CLAUDE.md"),
    ):
        with pytest.raises(HeinzelError):
            through("instructions-switch", folder=folder, path=path, on=False)


def test_a_folder_that_was_taken_back_is_neither_read_nor_listed(pip, through, monkeypatch):
    with pip.user.local("web-session"):
        ThingJournal(pip.crud, pip.session).take_back(str(pip.top))
    monkeypatch.setattr(InstructionFiles, "everywhere", lambda *_: pytest.fail("it was read"))
    monkeypatch.setattr(InstructionFiles, "on_the_way", lambda *_: pytest.fail("it was read"))
    found = through("goes-by")
    assert (found.folders, files(found)) == (0, [])


def test_a_folder_that_is_gone_says_so(pip, through):
    pip.top.rename(pip.top.parent / "elsewhere")
    found = through("goes-by")
    assert (found.folders, files(found)) == (1, [])
    [closed] = found.closed
    assert closed.name == "shop"
    assert closed.why


def test_a_folder_in_another_given_one_counts_once(pip, through):
    with pip.user.local("web-session"):
        ThingJournal(pip.crud, pip.session).give(str(pip.top / "web"))
    assert [each[0] for each in files(through("goes-by"))].count("web/CLAUDE.md") == 1


def test_what_counts_stands_without_a_kernel_too(pip):
    with pip.user.local("web-session"):
        files_ = InstructionFiles(GivenFolder(str(pip.top))).on_the_way()
        found = InstructionBook(pip.crud, pip.session).stands(Path(pip.top), files_)
    assert [type(each) for each in found] == [Stands, Stands]
