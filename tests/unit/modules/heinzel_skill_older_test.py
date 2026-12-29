"""The page Skills and a card about a skill in an hz whose files were replaced beneath it (ADR 0180, 0237).

An hz of 0.9.99rc88 to rc91 holds its older shelf, records and models of the skills from its start. What shows them and
what answers a card it loads only when its person looks: from the new files.
"""

import ast
from pathlib import Path
from types import SimpleNamespace
from typing import Final

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel import _skill_shown
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._skill_ask import carry_out
from heinzel.modules.heinzel._skill_between import SkillsBetween
from heinzel.modules.heinzel._skill_models import SkillAsk
from heinzel.modules.heinzel._skill_reason import Reason
from heinzel.modules.heinzel._skill_shelf import SkillShelf
from heinzel.modules.heinzel._skill_shown import listed, shown

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

FILES: Final = Path(__file__).resolve().parents[3] / "src/heinzel/modules/heinzel"
HELD: Final = {
    "_skill_folder": {"Contents", "SkillFolder", "from_place", "given"},
    "_skill_models": {
        *("MAX_WHY", "PAGE", "HeinzelSkills", "SkillAsk", "SkillNeed", "SkillRow", "SkillShown", "SkillState"),
        *("SkillUse", "SkillUser", "SkillVersion", "Went"),
    },
    "_skill_records": {
        *("ChangedMeanwhileError", "Kept", "Known", "Opened", "ThereAlreadyError", "about_of", "checked", "known_of"),
        *("opened_of", "print_of", "written"),
    },
    "_skill_shelf": {
        *(
            "IN_TRASH",
            "ChangedMeanwhileError",
            "Kept",
            "Known",
            "Opened",
            "SkillShelf",
            "ThereAlreadyError",
            "print_of",
        ),
    },
    "_skill_text": {"SkillText", "as_file", "cleaned", "name_for", "needs_in", "taken_apart", "title_of", "with_needs"},
}
"""What the files such an hz has in memory from its start have for others, by the tag v0.9.99rc91."""
LOADED_LATER: Final = (
    *("_skill_shown", "_skill_ask", "_skill_learn", "_skill_made", "_skill_words", "_skill_reason", "_skill_between"),
    *("_skill_plain", "_skill_wish"),
)


@pytest.mark.parametrize("name", LOADED_LATER)
def test_a_file_that_is_loaded_later_asks_only_for_what_is_there(name):
    tree = ast.parse((FILES / f"{name}.py").read_text(encoding="utf-8"))
    asked = {
        (module, alias.name)
        for node in tree.body  # what stands under TYPE_CHECKING is never asked for
        if isinstance(node, ast.ImportFrom) and (module := (node.module or "").rpartition(".")[2]) in HELD
        for alias in node.names
    }
    assert {each for each in asked if each[1] not in HELD[each[0]]} == set()


def _no_such_table(_self):
    msg = "The list of the skills can't be used: no such table: leaves"
    raise HeinzelError(msg)


@pytest.fixture
def older(make_kernel, monkeypatch):
    """The skills of such an hz: its shelf can't say who made one, and its versions and its writing know no reason."""
    kernel = make_kernel(builtins=True)
    make, change, versions = SkillShelf.make, SkillShelf.change, SkillShelf.versions

    def without_a_reason(real):
        def call(self, *what, **more):
            assert "reason" not in more
            return real(self, *what, **more)

        return call

    monkeypatch.setattr(SkillShelf, "make", without_a_reason(make))
    monkeypatch.setattr(SkillShelf, "change", without_a_reason(change))
    monkeypatch.setattr(
        SkillShelf, "versions", lambda self, known: [SimpleNamespace(seen=each.seen) for each in versions(self, known)]
    )
    monkeypatch.delattr(SkillShelf, "first_and_last")
    monkeypatch.setattr(_skill_shown, "Known", SimpleNamespace)  # its records know no other Mac, and its list neither
    monkeypatch.setattr(SkillsBetween, "leaving", _no_such_table)
    with kernel.resolve(CurrentUser).local("cli"):
        yield kernel


def test_the_page_shows_what_it_did(older):
    shelf, crud = SkillShelf(older), older.resolve(SessionCrud)
    known = shelf.make(NoteBy(), "water-the-plants", "Water the plants.", "1. Water.", why="It is dry.")
    [row] = listed(older, crud, shelf, away=False, heinzel="").skills
    assert (row.name, row.made, row.now) == ("water-the-plants", None, None)
    one = shown(crud, shelf, known)
    assert (one.text.strip(), one.made, [each.why for each in one.versions]) == ("1. Water.", None, ["It is dry."])


def test_a_yes_on_a_card_still_counts(older):
    shelf, by, whose = SkillShelf(older), NoteBy(heinzel="hz-1", name="Helmi"), Reason("own", yes=True)
    new = SkillAsk(did="new", name="water-the-plants", description="Water the plants.", text="1. Water.")
    known = carry_out(shelf, new, by, "It is dry.", reason=whose)
    then = new.model_copy(update={"did": "change", "text": "1. Water twice.", "saw": known.print})
    assert carry_out(shelf, then, by, "It is very dry.", reason=whose).version == 2
