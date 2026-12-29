"""Undo of one part of a look leaves the others, and under it stands the way back. Everything in here is made up."""

import pytest

from heinzel.modules.heinzel._about_itself import about_itself
from heinzel.modules.heinzel._job_records import with_runs
from tests.unit.modules.heinzel_card_done_test import told, wears
from tests.unit.modules.heinzel_change_test import helga  # noqa: F401
from tests.unit.modules.heinzel_crew_test import crew  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def wear(crew, message="please", **look):  # noqa: F811
    tools = crew.tools(message)
    tools("heinzel_change", look=look)
    return tools


def undo(crew, words, message):  # noqa: F811
    tools = crew.tools(message)
    tools("heinzel_change", undo=words)
    return tools.answers()


def test_undo_the_glasses_keeps_the_blue_shirt_that_came_later(crew):  # noqa: F811
    before = crew.look(crew.helga)
    wear(crew, "Put glasses on.", accessories={"glasses": True})
    wear(crew, "A blue shirt, please.", shirt="blue")
    said = undo(crew, "glasses", "Undo the glasses.")
    assert crew.look(crew.helga) == before.model_copy(update={"shirt": "blue"})
    assert "without glasses" in said
    assert "shirt" not in said
    back, shirt, glasses = crew.helga.changes()
    assert (back.undoes, shirt.undone, glasses.undone) == ([glasses.change_id], False, True)


@pytest.mark.parametrize(
    ("first", "then"),
    [
        ({"accessories": {"glasses": True}}, {"accessories": {"scarf": True}}),
        ({"hat": "purple"}, {"hat_kind": "straw"}),
        ({"trousers": "blue"}, {"boots": "red"}),
        ({"hair": "ginger"}, {"beard": "long"}),
        ({"age": "old"}, {"build": "round"}),
        ({"pattern": "dots"}, {"shirt": "purple"}),
    ],
    ids=str,
)
def test_each_part_goes_alone_in_either_order(crew, first, then):  # noqa: F811
    before = crew.look(crew.helga)
    wear(crew, **first)
    only_first = crew.look(crew.helga)
    wear(crew, **then)
    both = crew.look(crew.helga)
    later, earlier = crew.helga.changes()
    assert (later.undo.also, earlier.undo.also) == ([], [])
    crew.helga.undo(later)
    assert crew.look(crew.helga) == only_first
    crew.helga.undo(earlier)
    assert crew.look(crew.helga) == before
    crew.helga.undo(next(each for each in crew.helga.changes() if each.undoes == [earlier.change_id]))
    crew.helga.undo(next(each for each in crew.helga.changes() if each.undoes == [later.change_id]))
    assert crew.look(crew.helga) == both


def test_a_later_change_of_the_same_part_goes_along_whole_and_is_named(crew):  # noqa: F811
    before = crew.look(crew.helga)
    wear(crew, hat="purple")
    wear(crew, boots="red")
    wear(crew, hat="blue", shirt="purple")
    last, boots, first = crew.helga.changes()
    assert [each.change_id for each in first.undo.also] == [last.change_id]
    crew.helga.undo(first)
    assert crew.look(crew.helga) == before.model_copy(update={"boots": "red"})
    assert boots.change_id not in crew.helga.changes()[0].undoes


def test_the_chat_hears_which_part_was_taken_back(crew):  # noqa: F811
    wear(crew, accessories={"glasses": True})
    wear(crew, shirt="blue")
    crew.helga.undo(crew.helga.changes()[1])
    with crew.helga.user.local("cli"):
        said = about_itself(crew.helga.crud, crew.helga.session)
    assert "lasses" in said
    crew.helga.undo(crew.helga.changes()[1])  # and the shirt
    with crew.helga.user.local("cli"):
        said = about_itself(crew.helga.crud, crew.helga.session)
    assert "lasses" in said
    assert "blue shirt" in said


def test_a_result_of_a_card_still_counts_beside_something_else_it_carries(crew):  # noqa: F811
    wears(crew, accessories={"glasses": True})
    wear(crew, accessories={"scarf": True})
    assert told(crew) == ("changed", "glasses", "so")
    wear(crew, accessories={"glasses": False})
    assert told(crew)[2] == "changed"


def test_the_answer_that_took_something_back_has_its_undo_below_it(crew):  # noqa: F811
    from datetime import UTC, datetime

    from heinzel.modules.heinzel._session_models import SessionMessage

    wear(crew, hat="purple")
    undo(crew, "last", "undo that")
    turn = crew.helga.changes()[0].turn_id
    assert turn == f"turn-{crew.turn}"
    with crew.helga.user.local("cli"):
        events = crew.helga.crud.repository.control_read(crew.helga.session).events
    now = datetime.now(UTC)
    answer = SessionMessage(id="m2", seq=2, role="assistant", text="Done.", status="completed", at=now, turn_id=turn)
    [seen] = with_runs([answer], events, now)
    assert seen.changed
    assert crew.helga.changes()[0].undo is not None
