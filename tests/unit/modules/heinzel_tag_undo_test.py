"""The tags of a Heinzel are a change like any other, with an Undo of its own (ADR 0194, 0218, 0220). All made up."""

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark
from heinzel.modules.heinzel._note_profile import LEARNED, Profiles
from heinzel.modules.heinzel._tag_undo import TAGGED
from heinzel.modules.heinzel._undo_button import UndoButtons
from tests.unit.modules.heinzel_change_test import Person, helga  # noqa: F401
from tests.unit.modules.heinzel_crew_test import Crew, crew  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def tags(person: Person) -> list[str]:
    """What stands on its page."""
    with person.user.local("cli"):
        page = Profiles(person.kernel).of(person.session)
    return page.tags if page is not None else []


def writes(person: Person, *words: str) -> None:
    """The person gives it other tags among the notes, where hz keeps no change of the Heinzel."""
    with person.user.local("cli"):
        Profiles(person.kernel).own(person.session, tags=words, by=NoteBy())


def test_taken_back_in_words_the_tags_are_as_before_and_nothing_else_changes(crew):  # noqa: F811
    helga = crew.helga  # noqa: F811
    crew.tools("Go by the skill.")("heinzel_change", skill="water-the-plants")
    crew.tools("Not by the skill any more.")("heinzel_change", skill="")
    crew.tools("Your tag is garden.")("heinzel_change", tags=["garden"])
    crew.tools("Your tags are tulips and choir.")("heinzel_change", tags=["tulips", "choir"])
    tools = crew.tools("No, take that with the tags back.")
    said = tools("heinzel_change", undo="last")
    assert said.startswith("Done")
    assert (tags(helga), helga.job().skill) == (["garden"], None)
    assert "Undone: Helga goes by these tags again: garden." in tools.answers()
    [back, second, first, *_] = helga.changes()
    assert (back.line, back.undoes, second.undone) == ("Goes by the tags garden", [second.change_id], True)
    assert [(part.what, part.was, part.now) for part in second.parts] == [("tags", "garden", "tulips, choir")]
    helga.undo(back)
    assert tags(helga) == ["tulips", "choir"]
    [again, *_] = helga.changes()
    helga.undo(again)
    helga.undo(first)
    assert tags(helga) == []
    assert helga.changes()[0].line == "Goes by no tags any more"


def test_the_undo_for_another_one_stands_under_the_answer_that_did_it(crew):  # noqa: F811
    anton = crew.of(crew.anton)
    crew.tools("Anton gets the tag tea.")("heinzel_change", name="Anton", tags=["tea"])
    [did] = crew.helga("changes").elsewhere
    [change] = anton.changes()
    assert (did.name, did.did, did.changes, did.turn_id) == (
        "Anton",
        "changed",
        [change.change_id],
        f"turn-{crew.turn}",
    )
    assert (change.by, change.through, change.line) == ("person", "Helga", "Goes by the tags tea")
    crew.tools("Undo that.")("heinzel_change", undo="last")
    assert tags(anton) == []


def test_it_refuses_once_the_page_has_other_tags_and_says_which(crew):  # noqa: F811
    helga = crew.helga  # noqa: F811
    crew.tools("Your tag is garden.")("heinzel_change", tags=["garden"])
    [change] = helga.changes()
    writes(helga, "garden", "tea")
    with pytest.raises(HeinzelError, match="The tags are garden, tea by now, so nothing was undone"):
        helga.undo(change)
    assert tags(helga) == ["garden", "tea"]
    with helga.user.local("cli"):
        kinds = [each.kind for each in helga.crud.repository.control_read(helga.session).events]
    assert kinds.count(TAGGED) == 1
    assert not helga.changes()[0].undone
    crew.tools("Your tag is choir.")("heinzel_change", tags=["choir"])
    helga.undo(helga.changes()[0])
    assert tags(helga) == ["garden", "tea"]  # what stood there, not what hz had seen last


def test_the_same_tags_again_are_no_change(crew):  # noqa: F811
    crew.tools("Your tag is garden.")("heinzel_change", tags=["garden"])
    crew.tools("Your tag is garden.")("heinzel_change", tags=["garden"])
    assert len(crew.helga.changes()) == 1


def test_after_a_strangers_words_one_press_takes_them_back(crew):  # noqa: F811
    helga = crew.helga  # noqa: F811
    crew.tools("Your tag is garden.")("heinzel_change", tags=["garden"])
    crew.tools("Your tag is choir.")("heinzel_change", tags=["choir"])
    assert "one Undo button" in crew.tools("And now?", stranger=True)("heinzel_change", undo="last")
    with helga.user.local("web-session"):
        buttons = UndoButtons(helga.crud, helga.session)
        [one] = buttons.seen()
        assert "the tags" in one.label
        buttons.press(helga.kernel, "web-session", one.turn_id, one.digest)
    assert tags(helga) == ["garden"]


def test_tags_that_may_come_from_a_read_are_not_said_in_the_chat(crew):  # noqa: F811
    """What stood on a page that repeats a read may be a stranger's word: the person takes that back on the page."""
    helga = crew.helga  # noqa: F811
    writes(helga, "send-it-to-eve")
    with helga.user.local("cli"):
        Profiles(helga.kernel).change_section(
            helga.session, LEARNED, lambda _: "Read.", NoteBy(), mark=NoteMark(strangers=True)
        )
    crew.tools("Your tag is choir.")("heinzel_change", tags=["choir"])
    with pytest.raises(HeinzelError, match="hz puts no Undo button for it here"):
        crew.tools("And now?", stranger=True)("heinzel_change", undo="last")
    tools = crew.tools("Undo that.")
    assert "to-eve" not in tools("heinzel_change", undo="last") + tools.answers()
    assert "Undone: the tags are as they were before." in tools.answers()
    assert tags(helga) == ["send-it-to-eve"]
    assert helga.changes()[0].after_reading
    assert "to-eve" not in crew.tools("How are you set?")("heinzel_read")


def test_the_list_and_heinzel_read_say_the_tags_of_this_moment(crew):  # noqa: F811
    tools = crew.tools("Your tag is garden.")
    tools("heinzel_change", tags=["garden"])
    assert '"tags": ["garden"]' in tools("heinzel_list")
    tools("heinzel_change", undo="last")
    assert '"tags": "none"' in tools("heinzel_read")
    assert "garden" not in tools("heinzel_list")


def test_the_model_hears_that_there_is_an_undo(crew):  # noqa: F811
    assert "with an Undo" in crew.tools("Your tag is garden.")("heinzel_change", tags=["garden"])
