"""What a Heinzel that moves brings along, what it leaves, and that neither happens without a word (ADR 0225)."""

import ast
import re
from bisect import bisect_left, bisect_right
from datetime import UTC, datetime, timedelta
from fnmatch import fnmatch
from functools import cache
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules import heinzel
from heinzel.modules.heinzel import _move_home, _move_views, _skill_learn
from heinzel.modules.heinzel._alerts import Alerts
from heinzel.modules.heinzel._artifact_journal import ArtifactJournal
from heinzel.modules.heinzel._artifact_models import Artifact, Countdown
from heinzel.modules.heinzel._given_folders import folders_of
from heinzel.modules.heinzel._heinzel_delete import HeinzelDeletion
from heinzel.modules.heinzel._made_files import MadeThings, _back, _undo
from heinzel.modules.heinzel._move_forget import forget, moving
from heinzel.modules.heinzel._move_record import COMES, STAYS
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark, Whose
from heinzel.modules.heinzel._skill_back import SkillButtons
from heinzel.modules.heinzel._skill_learn import BY_ITSELF, WROTE, Ideas, learns
from heinzel.modules.heinzel._space_record import Change
from heinzel.modules.heinzel._thing_journal import ThingJournal
from heinzel.services.core._notifications import HeinzelNoticeRemoval
from heinzel.services.session._chat_services import DamagedChat, PersonalChatRemoval
from tests.unit.modules.heinzel_between_support import two  # noqa: F401
from tests.unit.modules.heinzel_moves_home_test import (  # noqa: F401
    FIRST,
    PowerOffError,
    Removal,
    helmi,
    person,
    view,
)


class _Chats(PersonalChatRemoval):
    """A runner without chats."""

    def remove_personal(self, session_id: str) -> int:
        return 0

    def damaged(self) -> list[DamagedChat]:
        return []

    def remove_damaged(self, name: str) -> None:
        raise AssertionError(name)

    def sweep(self) -> None:
        """There is nothing."""


class _Notices(HeinzelNoticeRemoval):
    """No notices."""

    def forget_heinzel(self, session_id: str) -> int:
        return 0


pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

PACKAGE = Path(heinzel.__file__).parent
OTHER_STORES = {
    *("_message_journal", "_key_total", "_session_repository"),
    *("_outside_agents", "_outside_journal", "_outside_room"),
}
"""These write into files of their own; the messages of a Heinzel come along as such (`_move_letters`), and what agents
on this computer gave it to do stays with them."""
CHOSEN = {
    ("_notification_delivery", "f'notification.{status}'"): ["notification.recorded", "notification.uncertain"],
    ("_session_crud", "f'schedule.{action}'"): ["schedule.activate", "schedule.pause", "schedule.resume"],
    ("_session_crud", "kind"): ["heinzel.retired", "heinzel.restored"],
    ("_job_journal", "kind"): ["job.paused", "job.resumed", "job.removed"],
    ("_data_journal", "what"): ["data.asked", "data.missed"],
    ("_thing_journal", "kind"): ["thing.came", "thing.noted", "thing.gone"],
    ("_key_limit", "kind"): ["ai.asked", "ai.billed"],
    ("_draft_workflow_journal", "kind"): ["draft.revoked"],
    ("_hands_journal", "kind"): ["hand.did", "hand.suggested"],
    ("_left_writer", "kind"): [],  # it only passes on what the others write
}
"""Where the kind is chosen as hz runs: what it can be."""

WRITES = re.compile(r"\.(append|_write)\((?:[^\n]*+\n(?!\n))*?[^\n]*?\b(key|data|turn)=")
"""Only a file that has this can write an entry; the others need no look. A formatted call has no empty line."""
A_WRITE = re.compile(r"\.(append|_write)\b")


class Package:
    """The files of the package; each is parsed only once somebody asks what a name in it says."""

    def __init__(self) -> None:
        self.texts = {path.stem: path.read_text(encoding="utf-8") for path in PACKAGE.glob("*.py")}
        self.tree, self.names = cache(self._tree), cache(self._names)  # kept as long as this object, no longer

    def _tree(self, file: str) -> ast.Module:
        return ast.parse(self.texts[file])

    def _names(self, file: str) -> tuple[dict[str, str], dict[str, tuple[str, str]]]:
        """The constants of a file, and what it has from other files: which file, and the name there."""
        constants, imports = {}, {}
        body = self.tree(file).body
        for each in [*body, *(inner for one in body if isinstance(one, ast.ClassDef) for inner in one.body)]:
            if isinstance(each, ast.Assign | ast.AnnAssign) and isinstance(each.value, ast.Constant):
                targets = [each.target] if isinstance(each, ast.AnnAssign) else each.targets
                constants |= {ast.unparse(name): each.value.value for name in targets}
            elif isinstance(each, ast.ImportFrom) and (each.module or "").startswith(heinzel.__name__):
                source = each.module.rpartition(".")[2]
                imports |= {name.asname or name.name: (source, name.name) for name in each.names}
        return constants, imports

    def says(self, file: str, name: str) -> str | None:
        """What a constant says, by the name it has in this file; a name may come through several files."""
        constants, imports = self.names(file)
        here, _, inner = name.partition(".")
        source, there = imports.get(here, ("", ""))
        if inner and there in self.texts:  # the file as a whole
            return self.says(there, inner)
        if not inner and source in self.texts and (said := self.says(source, there)) is not None:
            return said
        return constants.get(name)

    def kinds(self, file: str) -> list[ast.expr]:
        """Every kind this file writes. Only what holds a line with a write is looked into: most of a file has none."""
        lines = [at for at, line in enumerate(self.texts[file].split("\n"), 1) if A_WRITE.search(line)]
        kinds, inside = [], list[ast.AST](self.tree(file).body)
        while inside:
            node = inside.pop()
            first = getattr(node, "lineno", None)
            if first is None or bisect_left(lines, first) < bisect_right(lines, node.end_lineno):
                kinds += kinds_of(node)
                inside += ast.iter_child_nodes(node)
        return kinds


def kinds_of(call: ast.AST) -> list[ast.expr]:
    """What this call writes as the kind of an entry; nothing if it writes none."""
    if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
        return []
    at = {"append": 0, "_write": 1}.get(call.func.attr, len(call.args))
    if len(call.args) <= at or not {"key", "data", "turn"} & {each.arg for each in call.keywords}:
        return []
    kind = call.args[at]
    return [kind.body, kind.orelse] if isinstance(kind, ast.IfExp) else [kind]


def written() -> dict[str, set[str]]:
    """Every kind of entry hz writes into the record of a Heinzel, with the files that do."""
    package, found = Package(), dict[str, set[str]]()
    writers = {file for file, text in package.texts.items() if WRITES.search(text)}
    for file in writers - OTHER_STORES:
        for each in package.kinds(file):
            said = ast.unparse(each)
            known = each.value if isinstance(each, ast.Constant) else package.says(file, said)
            for kind in CHOSEN[file, said] if known is None else [known]:
                found.setdefault(kind, set()).add(file)
    return found


def test_every_kind_of_entry_comes_along_or_stays_for_a_reason():
    """Red for a new kind? Add it to `COMES`, or to `STAYS` when it is a yes or holds only on one computer."""
    kinds, stays = written(), [each for said in STAYS.values() for each in said.split()]
    assert len(kinds) > 100
    on_none = {
        kind: files
        for kind, files in kinds.items()
        if kind not in COMES and not any(fnmatch(kind, each) for each in stays)
    }
    assert on_none == {}
    assert not {each for each in stays if each in COMES}


def test_a_no_to_skills_of_its_own_and_what_it_wrote_today_hold_there_too(helmi: Removal, monkeypatch):  # noqa: F811
    """The Undo of a skill stays: which version it meant is counted on each computer for itself."""
    monkeypatch.setattr(_skill_learn, "switched_on", lambda: True)
    wrote = {"by": "heinzel", "skill": "s-1", "version": 1, "was": 0, "did": "new", "how": "own", "language": ""}
    with helmi.larch.user.local("cli"), helmi.larch.sessions.repository.control_writer(helmi.helmi) as writer:
        writer.append(WROTE, turn="t-1", data=wrote)
        writer.append(BY_ITSELF, turn="t-2", data={"says": "never"})

    def undone_here(side):
        return [each.turn for each in SkillButtons(side.sessions, None, helmi.helmi)._records]

    with helmi.larch.user.local("cli"):
        assert undone_here(helmi.larch) == ["t-1"]
    helmi.go()
    with helmi.birch.user.local("cli"):
        assert learns(helmi.birch.sessions, helmi.helmi) == "told"
        assert undone_here(helmi.birch) == []
        assert "one new skill a day" in Ideas._too_many(SimpleNamespace(did="new"), helmi.events(helmi.birch))


def given(helmi: Removal, folder: Path, *, change: bool) -> None:  # noqa: F811
    folder.mkdir()
    (folder / "a.txt").write_text("x")
    with helmi.larch.user.local("web-session"):
        ThingJournal(helmi.larch.sessions, helmi.helmi).give(str(folder), change=change)


def test_a_given_folder_stays_and_stands_in_the_list(person: Removal, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("HZ_FEATURES", "heinzel_things")
    letters, plans = tmp_path / "Letters", tmp_path / "Plans"
    given(person, letters, change=True)
    given(person, plans, change=False)
    with person.larch.user.local("cli"):
        assert [each.change for each in folders_of(person.larch.sessions, person.helmi)] == [True, False]
    person.go()
    assert person.places() == ["birch"]
    with person.birch.user.local("cli"):
        assert folders_of(person.birch.sessions, person.helmi) == ()
        with pytest.raises(HeinzelError, match="not given"):
            ThingJournal(person.birch.sessions, person.helmi).let_change(str(letters), change=True)
    again = view(person.birch, person.helmi).moved_in.again
    assert [each.says for each in again] == [
        "Look and change in the folder Letters",
        "Look in the folder Plans",
    ]
    assert all(each.needs for each in again)
    with person.birch.user.local("web-session"):  # given there, it is off the list
        ThingJournal(person.birch.sessions, person.helmi).give(str(letters))
        [there] = folders_of(person.birch.sessions, person.helmi)
        assert (str(there.path), there.change) == (str(letters), False)
    left = view(person.birch, person.helmi).moved_in
    assert [each.says for each in left.again] == ["Look in the folder Plans"]
    person.go(person.birch)
    assert person.places() == ["larch"]
    with person.larch.user.local("cli"):
        assert folders_of(person.larch.sessions, person.helmi) == ()
    back = view(person.larch, person.helmi).moved_in
    assert {each.says for each in back.again} == {"Look in the folder Letters", "Look in the folder Plans"}
    with person.larch.user.local("web-session"):
        _move_views.give_again(person.larch.kernel, person.larch.sessions, person.helmi, back.shown, yes=False)
    assert view(person.larch, person.helmi).moved_in.again == []


def test_an_alert_needs_the_persons_word_anew_and_stands_in_the_list(person: Removal):  # noqa: F811
    with person.larch.user.local("cli"):
        Alerts(person.larch.kernel, person.larch.sessions).allow(
            person.helmi, "topic:mood", "New in #mood", watched=True, stranger=False
        )
    person.go()
    with person.birch.user.local("cli"):
        there = Alerts(person.birch.kernel, person.birch.sessions)
        assert there.allowed(person.helmi) == []
        [listed] = view(person.birch, person.helmi).moved_in.again
        assert (listed.says, bool(listed.needs)) == ("Alert you: New in #mood", True)
    person.go(person.birch)
    with person.larch.user.local("cli"):  # the old yes stands in the record it goes on below, and holds no more
        assert Alerts(person.larch.kernel, person.larch.sessions).allowed(person.helmi) == []


def test_its_widgets_and_the_files_it_made_come_along_and_undo_stays(helmi: Removal):  # noqa: F811
    helmi.says(helmi.larch, 1, "Make a list.", "Done.")
    until = datetime.now(UTC) + timedelta(days=9)
    with helmi.larch.user.local("cli"):
        shows = Artifact(
            artifact_id="art-00000001", title="New Year", shows=Countdown(until=until), made_at=datetime.now(UTC)
        )
        ArtifactJournal(helmi.larch.sessions).make(helmi.helmi, shows)
        folder = helmi.two.larch.state_dir / "made"
        folder.mkdir()
        (folder / "list.bin").write_bytes(b"\0\1 as it was made")
        made = MadeThings(helmi.larch.sessions, helmi.helmi)
        change = Change(number=1, at=0.0, what="changed", path="list.bin", size=16, before=True, outside=0, whose=())
        made.made(FIRST, "command-1", [(folder, "", change)])
        [file] = made.beside_answers([FIRST], helmi.events(helmi.larch))[FIRST]
        assert file.can_undo
    helmi.go()
    with helmi.birch.user.local("cli"):
        crud = helmi.birch.sessions
        assert [each.artifact.title for each in ArtifactJournal(crud).kept(helmi.helmi)] == ["New Year"]
        there = MadeThings(crud, helmi.helmi)
        [came] = there.beside_answers([FIRST], helmi.events(helmi.birch))[FIRST]
        assert (came.name, came.can_undo, came.versions) == ("list.bin", False, [])
        assert there.whole(there.get(came.thing.id)) == b"\0\1 as it was made"
        with pytest.raises(HeinzelError, match="is not kept"):
            _undo(helmi.birch.kernel, crud, helmi.helmi, came.id)
        with pytest.raises(HeinzelError, match="lived before"):
            _back(helmi.birch.kernel, crud, helmi.helmi, came.id)


def test_deleted_for_good_there_nothing_of_its_page_and_diary_is_left_here(helmi: Removal):  # noqa: F811
    wrote = Whose(NoteBy(heinzel=helmi.helmi, name="Helmi", turn="t-1"))
    with helmi.larch.user.local("cli"):
        book = NoteBook(helmi.larch.kernel)
        diary = book.make(wrote, "Diary of Helmi", "The secret of Monday", kind="Diary")
        list_ = book.make(wrote, "Shopping", "Milk")
    helmi.go()
    helmi.two.rounds(2)
    with helmi.larch.user.local("cli"):
        assert book.trash() == []
        assert book.versions.all(diary.note) == []
        with book.looking() as look:
            assert [each.note for each in look.all() if each.workspace == "larch"] == [list_.note]
    with helmi.birch.user.local("cli"):
        assert len(NoteBook(helmi.birch.kernel).versions.all(diary.note)) == 1


def test_the_power_goes_off_before_the_list_of_its_things_is_on_the_disk(helmi: Removal, monkeypatch):  # noqa: F811
    real, seen = _move_home._head_of, []

    def lost(folder: Path):
        if not seen:
            seen.append(folder)
            (folder / "head.json").unlink()
            raise PowerOffError
        return real(folder)

    monkeypatch.setattr(_move_home, "_head_of", lost)
    with pytest.raises(PowerOffError):
        helmi.go()
    assert helmi.places() == []
    helmi.two.rounds(3)
    assert seen
    assert helmi.places() == ["birch"]


@pytest.mark.parametrize("how", ["in hz", "in an editor", "into the trash"])
def test_what_is_written_into_its_diary_on_the_way_is_kept_and_told(person: Removal, how):  # noqa: F811
    larch = person.larch
    mark = NoteMark(private=["mail"], strangers=True)
    wrote = Whose(NoteBy(heinzel=person.helmi, name="Helmi", turn="t-1"), mark)
    with larch.user.local("cli"):
        book = NoteBook(larch.kernel)
        diary = book.make(wrote, "Diary of Helmi", "Monday", kind="Diary")
    person.go(rounds=0)
    larch.round()
    person.two.off(person.birch)
    person.two.rounds(2)
    assert view(larch, person.helmi).way == "packs"
    with larch.user.local("cli"):
        if how == "in an editor":
            file = larch.root / "larch" / "Diary of Helmi.md"
            file.write_text(file.read_text() + "\nThe roses came")
        else:
            book.go_on(Whose(NoteBy()), diary.note, add="The roses came")
        if how == "into the trash":
            book.delete(Whose(NoteBy()), diary.note)
    person.two.on(person.birch)
    person.two.rounds(4)
    assert person.places() == ["birch"]
    title = "Diary of Helmi, before the move to birch"
    with larch.user.local("cli"), book.looking() as look:
        [kept] = [each for each in look.all() if each.workspace == "larch"]
        assert (kept.title, kept.kind) == (title, "Note")
        assert "The roses came" in book.open(look, kept.note).text
        assert kept.mark == mark  # it still has what Helmi wrote after the mail and a stranger's page
        assert book.versions.all(diary.note) == []
        assert book.trash() == []
    assert view(larch, person.helmi).says == (
        f"It lives on birch now. What was written into its notes while it moved is here, in “{title}”"
    )
    with person.birch.user.local("cli"), NoteBook(person.birch.kernel).looking() as look:
        assert [each.title for each in look.all() if each.workspace == "birch"] == ["Diary of Helmi"]


def test_deleted_for_good_nothing_of_it_is_left_by_its_moves(person: Removal):  # noqa: F811
    person.says(person.larch, 1, "Nele is allergic to nuts.", "I keep that in mind.")
    person.go(rounds=1)
    folders = {side.name: person.moves[side.name].store.folder for side in (person.larch, person.birch)}
    assert "moving" in moving(person.larch.sessions, person.helmi)
    with pytest.raises(HeinzelError, match="moving"):
        forget(person.larch.sessions, person.helmi)
    person.two.rounds(4)
    assert person.places() == ["birch"]
    assert any((folders["birch"] / "closed").iterdir())
    for side in (person.larch, person.birch):
        assert not moving(side.sessions, person.helmi)
        for _ in range(2):  # a crash brings it back
            forget(side.sessions, person.helmi)
        left = [each for each in folders[side.name].rglob("*") if each.is_file() and each.suffix != ".lock"]
        assert {each.name for each in left} == {"moves.db"}
        assert not any(word in each.read_bytes() for each in left for word in (b"Helmi", b"allergic"))
    [gone] = person.moves["larch"].store.all_leaving()
    assert person.moves["birch"].store.coming(gone.move).state == "here"  # who asks again hears the same


def test_a_move_asked_for_while_it_is_deleted_never_begins(person: Removal):  # noqa: F811
    person.two.off(person.birch)
    person.go(rounds=0)
    assert "Let it stay here first" in moving(person.larch.sessions, person.helmi)
    forget(person.larch.sessions, person.helmi)
    assert not moving(person.larch.sessions, person.helmi)
    person.two.on(person.birch)
    person.two.rounds(3)
    [one] = person.moves["larch"].store.all_leaving()
    assert (one.state, one.name) == ("stays", "")
    assert person.places() == ["larch"]


def deletion_at(side) -> HeinzelDeletion:
    """As hz builds it for that workspace, with everybody who has a word in it."""
    return HeinzelDeletion(side.sessions, _Chats(), _Notices(), side.kernel)


def test_one_on_its_way_is_not_deleted_for_good_and_goes_on(person: Removal):  # noqa: F811
    person.go(rounds=1)
    with person.larch.user.local("cli"), pytest.raises(HeinzelError, match="Nothing was deleted: It is moving"):
        deletion_at(person.larch).delete(person.helmi)
    person.two.rounds(4)
    assert person.places() == ["birch"]


def test_deleted_for_good_at_the_old_home_it_lives_on_and_never_comes_back_there(person: Removal):  # noqa: F811
    person.says(person.larch, 1, "Nele is allergic to nuts.", "I keep that in mind.")
    person.go()
    with person.birch.user.local("cli"):
        asked = deletion_at(person.birch).preview(person.helmi)
        assert (asked.came_from, asked.lives_on) == ("larch", "")
    with person.larch.user.local("cli"):
        old = deletion_at(person.larch)
        asked = old.preview(person.helmi)
        assert (asked.came_from, asked.lives_on, asked.jobs) == ("", "birch", [])
        assert old.delete(person.helmi).deleted_at
        assert person.larch.sessions.repository.was_deleted(person.helmi)
    person.two.rounds(2)
    assert person.places() == ["birch"]
    assert person.chat(person.birch) == ["Nele is allergic to nuts.", "I keep that in mind."]

    person.go(person.birch, rounds=6)

    assert person.places() == ["birch"], "it stays where it is, and works there"
    assert "deleted for good there" in view(person.birch, person.helmi).says
    with person.larch.user.local("cli"):
        assert person.larch.sessions.repository.deletion_state(person.helmi) == "deleted"
        with pytest.raises(HeinzelError, match="deleted for good here"):
            person.larch.sessions.repository.take_in(person.helmi, "move-again")


def test_deleting_one_that_never_moved_makes_no_list_of_moves(person: Removal):  # noqa: F811
    forget(person.larch.sessions, person.helmi)
    assert not person.moves["larch"].store.begun


def test_a_diary_whose_head_was_broken_on_the_way_stays_as_it_is(person: Removal):  # noqa: F811
    """hz can't tell what such a file is, so it is the person's: nothing of it goes."""
    larch, wrote = person.larch, Whose(NoteBy(heinzel=person.helmi, name="Helmi", turn="t-1"))
    with larch.user.local("cli"):
        NoteBook(larch.kernel).make(wrote, "Diary of Helmi", "Monday", kind="Diary")
    person.go(rounds=0)
    larch.round()
    file = larch.root / "larch" / "Diary of Helmi.md"
    head, text = file.read_text().split("\n---\n", 1)
    file.write_text(broken := f"{head}\nx: [\n---\n{text}\nThe roses came")
    person.two.rounds(4)
    assert person.places() == ["birch"]
    assert file.read_text() == broken


def test_while_the_other_one_is_off_it_works_here_and_its_page_says_what_it_waits_for(person: Removal):  # noqa: F811
    person.two.off(person.birch)
    person.two.rounds(1)
    person.go(rounds=1)
    assert person.places() == ["larch"]
    assert view(person.larch, person.helmi).says == (
        "It moves to birch once birch is there again, and works here until then"
    )
    person.two.on(person.birch)
    person.two.rounds(4)
    assert person.places() == ["birch"]
