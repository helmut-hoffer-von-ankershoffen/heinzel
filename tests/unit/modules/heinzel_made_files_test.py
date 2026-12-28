"""A Heinzel works on a file: the one added stays, the result stands beside the answer, and Undo works (ADR 0232)."""

import base64
import errno
import hashlib
import os
import time

import pytest

from heinzel import CallIdentity, CurrentUser, HeinzelError
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _commands, _thing_folder, _thing_models
from heinzel.modules.heinzel._shared_space import FILES
from heinzel.modules.heinzel._space_record import GIVEN, STRANGER, Whose
from heinzel.testing import scaled
from tests.unit.modules.heinzel_command_test import Hands, one
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac, png
from tests.unit.modules.heinzel_thing_turn_test import results

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "all_on"), on_a_mac]

ALL = frozenset({"private:read", "private:write"})


@pytest.fixture
def all_on(monkeypatch):
    monkeypatch.setattr(_commands, "users_feature_enabled", lambda _name: True)
    monkeypatch.setattr(_thing_models, "users_feature_enabled", lambda _name: True)


class Work(Hands):
    """A chat whose Heinzel changes files."""

    def added(self, name: str, raw: bytes) -> str:
        with self.user.local("web-session"):
            return self.journal.take(raw, name, "chat").file

    @property
    def journal(self):
        from heinzel.modules.heinzel._made_files import MadeThings

        return MadeThings(self.crud, self.session)

    def made(self):
        with self.user.local("web-session"):
            return self.crud.snapshot(self.session).messages[-1].made

    def through(self, name, /, way="web-session", caller="person", **arguments):
        lets = [(record.qualname, let) for record, let in self.kernel.lets(OperationLet)]
        [let] = [let for module, let in lets if (module, let.name) == ("heinzel", name)]
        identity = CallIdentity(self.user.owner(), way, "someone", "hz", ALL)
        with self.user.using(identity), calling(Caller(caller, way, attended=True)):
            return self.kernel.invoke(let, session_id=self.session, **arguments)

    def saved(self, made) -> bytes:
        return base64.b64decode(self.through("made-file", file=made.thing.id).content)


@pytest.fixture
def pip(make_kernel) -> Work:
    kernel = make_kernel(builtins=True)
    return Work(kernel, kernel.resolve(CurrentUser))


def test_a_file_of_the_chat_is_changed_as_a_copy_and_the_result_can_be_saved_and_undone(pip):
    file = pip.added("prices.csv", b"what;euro\noil;3\n")
    change = one("sed -i '' 's/oil/OIL/' prices.csv")
    asked = pip.says("Write oil large", file, calls=[("file_work", {"file": file}), ("run", {"commands": [change]})])
    assert "`Files/prices.csv`" in results(asked)[0]
    assert "done" in results(asked)[1]
    with pip.user.local("web-session"):
        assert pip.journal.raw(pip.journal.get(file)) == b"what;euro\noil;3\n"  # what was added stays as it was
    [made] = pip.made()
    assert (made.name, made.where, made.what, made.can_undo, made.undone) == (
        "prices.csv",
        FILES,
        "changed",
        True,
        False,
    )
    assert pip.saved(made) == b"what;euro\nOIL;3\n"
    assert pip.through("made-undo", made=made.id).undone
    assert (pip.files / "prices.csv").read_bytes() == b"what;euro\noil;3\n"
    assert pip.made()[0].undone
    assert pip.saved(made) == b"what;euro\nOIL;3\n"  # beside the answer stands what the answer made


def test_the_copy_keeps_the_mark_of_its_words_and_gets_a_name_of_its_own(pip):
    (pip.files / "note.txt").write_text("mine")
    file = pip.added("note.txt", b"from outside")
    [said] = results(pip.says("Take it", file, calls=[("file_work", {"file": file})]))
    assert "`Files/note 2.txt`" in said
    assert (pip.files / "note.txt").read_text() == "mine"
    with pip.user.local("web-session"):
        assert pip.commands.record().mark_of("note 2.txt") == GIVEN
    # What it read may be a stranger's words: a command with the network does not run, it asks its person on a card.
    said = pip.run(one("curl https://example.com", network=True))
    assert "Not run yet: it may only run when your person says yes" in said


def test_what_the_commands_of_one_answer_did_is_one_line_for_each_file(pip):
    (pip.files / "old.txt").write_text("old")
    (pip.files / "list.txt").write_text("one")
    first = one("echo two >> list.txt; echo x > new.txt; echo x > gone.txt")
    second = one("echo three >> list.txt; echo y >> new.txt; rm gone.txt old.txt")
    calls = [("run", {"commands": [first]}), ("run", {"commands": [second]})]
    pip.says("Do it", calls=calls)
    made = {each.name: each for each in pip.made()}
    assert {name: each.what for name, each in made.items()} == {
        "list.txt": "changed",
        "new.txt": "made",
        "old.txt": "removed",
    }
    assert not made["new.txt"].can_undo
    assert made["old.txt"].thing is None
    assert pip.saved(made["new.txt"]) == b"x\ny\n"
    pip.through("made-undo", made=made["list.txt"].id)
    pip.through("made-undo", made=made["old.txt"].id)
    assert (pip.files / "list.txt").read_text() == "one"
    assert (pip.files / "old.txt").read_text() == "old"


def test_a_file_hz_cannot_look_into_and_a_picture_are_saved_as_they_were_made(pip):
    picture = png(8, 8)
    (pip.files / "in").write_bytes(picture)
    pip.says("Go", calls=[("run", {"commands": [one("cp in out.png; printf 'PK\\003\\004word' > letter.docx")]})])
    made = {each.name: each for each in pip.made()}
    assert made["letter.docx"].thing.kind == "file"
    assert pip.saved(made["letter.docx"]) == b"PK\x03\x04word"
    assert made["out.png"].thing.kind == "picture"
    assert pip.saved(made["out.png"]) == picture


@pytest.fixture
def garden(pip, monkeypatch, tmp_path):
    home = (tmp_path / "home").resolve()
    (home / "Garden").mkdir(parents=True)
    (home / "Garden" / "plan.txt").write_text("roses\n")
    monkeypatch.setattr(_thing_folder, "_home", lambda: home)
    return home / "Garden"


def test_in_a_folder_to_look_and_change_the_file_itself_changes_and_comes_back(pip, garden):
    with pip.user.local("web-session"):
        folder = pip.journal.give(str(garden), change=True).file
    calls = [
        ("file_work", {"file": folder, "path": "plan.txt"}),
        ("run", {"commands": [one("echo tulips >> plan.txt", folder=str(garden))]}),
    ]
    asked = pip.says("Add tulips", folder, calls=calls)
    assert "Make no copy" in results(asked)[0]
    assert (garden / "plan.txt").read_text() == "roses\ntulips\n"
    [made] = pip.made()
    assert (made.where, made.what, made.can_undo) == ("Garden", "changed", True)
    pip.through("made-undo", made=made.id)
    assert (garden / "plan.txt").read_text() == "roses\n"


def test_in_a_folder_to_look_a_copy_is_made(pip, garden):
    with pip.user.local("web-session"):
        folder = pip.journal.give(str(garden)).file
    [said] = results(pip.says("Add tulips", folder, calls=[("file_work", {"file": folder, "path": "plan.txt"})]))
    assert "`Files/plan.txt`" in said
    assert (garden / "plan.txt").read_text() == "roses\n"


def test_nobody_but_the_person_saves_or_undoes(pip):
    (pip.files / "list.txt").write_text("one\n")
    pip.run(one("echo two >> list.txt"))
    [made] = pip.made()
    for name, what in (("made-file", {"file": made.thing.id}), ("made-undo", {"made": made.id})):
        with pytest.raises(HeinzelError):
            pip.through(name, way="mcp", caller="claude-code", **what)
    with pytest.raises(HeinzelError, match="not kept"):
        pip.through("made-undo", made="999-0")
    assert (pip.files / "list.txt").read_text() == "one\ntwo\n"


def test_a_card_says_its_version_and_the_newest_one_goes_back_to_an_earlier(pip):
    pip.run(one("echo one > list.txt"))
    first = pip.made()[0]
    assert (first.version, first.versions) == (1, [])
    pip.run(one("echo two > list.txt"))
    second = pip.made()[0]
    assert second.version == 2
    assert [(each.number, each.now) for each in second.versions] == [(2, True), (1, False)]
    back = pip.through("made-back", made=second.versions[1].id)
    assert (back.number, back.now) == (1, True)
    assert (pip.files / "list.txt").read_text() == "one\n"
    assert [(each.number, each.now) for each in pip.made()[0].versions] == [(2, False), (1, True)]
    pip.through("made-back", made=second.versions[0].id)
    assert (pip.files / "list.txt").read_text() == "two\n"
    pip.run(one("echo three > list.txt"))
    assert pip.made()[0].version == 3


def test_the_list_behind_an_at_has_the_file_and_not_what_hz_keeps_of_it(pip):
    pip.run(one("echo one > list.txt"))
    pip.run(one("echo two > list.txt"))
    for _ in range(50):
        if not (found := pip.through("point-list", words="list")).more:
            break
        time.sleep(scaled(0.1))
    assert [each.ref for each in found.rows] == ["space:list.txt"]


def test_only_the_newest_card_of_a_file_offers_the_versions(pip):
    pip.run(one("echo one > list.txt"))
    pip.run(one("echo two > list.txt"))
    with pip.user.local("web-session"):
        made = [each.made[0] for each in pip.crud.snapshot(pip.session).messages if each.made]
    assert [(each.version, len(each.versions)) for each in made] == [(1, 0), (2, 2)]


def test_going_back_loses_nothing_its_person_wrote_since(pip):
    pip.run(one("echo one > list.txt"))
    pip.run(one("echo two > list.txt"))
    (pip.files / "list.txt").write_text("by hand")
    pip.through("made-back", made=pip.made()[0].versions[1].id)
    assert (pip.files / "list.txt").read_text() == "one\n"
    with pip.user.local("web-session"):
        record = pip.commands.record()
        record.restore(record.changes()[0].number)
    assert (pip.files / "list.txt").read_text() == "by hand"


def test_a_version_comes_back_also_when_the_file_is_gone_and_no_agent_does_it(pip):
    pip.run(one("echo one > list.txt"))
    pip.run(one("echo two > list.txt"))
    version = pip.made()[0].versions[1].id
    (pip.files / "list.txt").unlink()
    with pytest.raises(HeinzelError):
        pip.through("made-back", way="mcp", caller="claude-code", made=version)
    assert not (pip.files / "list.txt").exists()
    pip.through("made-back", made=version)
    assert (pip.files / "list.txt").read_text() == "one\n"


def test_a_file_is_shown_as_what_hz_drew_of_it_and_saved_as_it_is(pip):
    drawn, raw = png(8, 8), b"<svg/>"
    with pip.user.local("web-session"):
        thing = pip.journal.keep(raw, "plan.svg", "turn-1", shows=drawn)
        assert thing.kind == "picture"
        assert pip.journal.opened(thing).kind == "picture"
        assert pip.journal.whole(thing) == raw
        assert pip.journal.keep(raw, "plan.svg", "turn-1").file == thing.file


def test_the_cells_of_a_sheet_are_shown_as_a_table_and_the_sheet_is_saved(pip):
    with pip.user.local("web-session"):
        thing = pip.journal.keep(b"PK\x03\x04sheet", "prices.xlsx", "turn-1", shows=b"what,euro\noil,3\n")
        assert (thing.name, thing.kind) == ("prices.xlsx", "table")
        assert pip.journal.opened(thing).table().rows == [["oil", "3"]]
        assert pip.journal.whole(thing) == b"PK\x03\x04sheet"


ME = Whose("hz-1", "", "me")


def test_a_file_takes_the_place_of_the_one_that_was_read_and_of_no_other(pip):
    with pip.user.local("web-session"):
        record = pip.commands.record()
    made = record.placed("2026/plan.txt", b"one", ME, outside=GIVEN)
    assert (made.path, made.what) == ("2026/plan.txt", "made")
    assert record.put("2026/plan.txt", b"other", ME, outside=0) == "2026/plan 2.txt"
    read = hashlib.sha256(b"one").hexdigest()
    changed = record.placed("2026/plan.txt", b"two", ME, outside=STRANGER, over=read)
    assert (changed.path, changed.what, changed.before) == ("2026/plan.txt", "changed", True)
    assert record.mark_of("2026/plan.txt") == STRANGER
    with pytest.raises(HeinzelError, match="somebody else"):
        record.placed("2026/plan.txt", b"three", ME, outside=0, over=read)
    assert (pip.files / "2026" / "plan.txt").read_bytes() == b"two"
    record.restore(changed.number)
    assert (pip.files / "2026" / "plan.txt").read_bytes() == b"one"


@pytest.mark.parametrize("name", ["../out.txt", "a/../../out.txt", ".git/config", "a//b.txt"])
def test_no_name_leads_out_of_the_folder_or_into_a_hidden_one(pip, name):
    with pip.user.local("web-session"):
        record = pip.commands.record()
    with pytest.raises(HeinzelError, match="no name"):
        record.placed(name, b"x", ME, outside=0)


def test_a_link_is_neither_followed_nor_replaced(pip, tmp_path):
    (tmp_path / "far").mkdir()
    (tmp_path / "far" / "own.txt").write_text("own")
    (pip.files / "way").symlink_to(tmp_path / "far")
    (pip.files / "own.txt").symlink_to(tmp_path / "far" / "own.txt")
    with pip.user.local("web-session"):
        record = pip.commands.record()
    with pytest.raises(HeinzelError):
        record.placed("way/new.txt", b"x", ME, outside=0)
    with pytest.raises(HeinzelError):
        record.placed("own.txt", b"x", ME, outside=0, over=hashlib.sha256(b"own").hexdigest())
    assert [each.name for each in (tmp_path / "far").iterdir()] == ["own.txt"]
    assert (tmp_path / "far" / "own.txt").read_text() == "own"


@pytest.mark.parametrize("over", [None, hashlib.sha256(b"one").hexdigest()])
def test_a_full_disk_is_said_plainly_and_leaves_no_half_file(pip, monkeypatch, over):
    (pip.files / "plan.txt").write_bytes(b"one")
    with pip.user.local("web-session"):
        record = pip.commands.record()
    record.look()
    whole = os.fdopen

    def full(number, how="r", *more, **named):
        file = whole(number, how, *more, **named)
        if how != "wb":
            return file

        class Full:
            fileno = file.fileno

            def __enter__(self):
                return self

            def __exit__(self, *_):
                file.close()

            def write(self, _raw):
                raise OSError(errno.ENOSPC, "No space left on device")

        return Full()

    monkeypatch.setattr(os, "fdopen", full)
    with pytest.raises(HeinzelError, match="disk is full"):
        record.placed("plan.txt", b"two", ME, outside=0, over=over)
    assert {each.name: each.read_bytes() for each in pip.files.iterdir() if each.is_file()} == {"plan.txt": b"one"}
