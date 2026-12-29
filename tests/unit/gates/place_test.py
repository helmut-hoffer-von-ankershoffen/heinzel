"""The gates before a place is set, moved or forgotten: only its person's own words, never from outside (ADR 0264)."""

from types import SimpleNamespace

import pytest

from heinzel.kernel import HeinzelError
from heinzel.modules.heinzel._place_tool import PlaceTool, PlaceWish
from heinzel.modules.system.place._named_places import NamedPlaceService
from heinzel.spec._place import Asker, asking
from tests._fail_closed import Case, Gate, assert_fails_closed, ids

pytestmark = pytest.mark.unit

HERE = PlaceWish(do="here", place="home")
PORTO = PlaceWish(do="town", place="home", town="Porto")


def words(evidence, _world):
    its = SimpleNamespace(
        _theirs=lambda: evidence["theirs"], _heard=lambda: evidence["heard"], _words=evidence["words"]
    )
    PlaceTool._refuse_strangers(its, evidence["wish"], None)
    return "done"


def outside(evidence, _world):
    service = NamedPlaceService.__new__(NamedPlaceService)
    service.switched_on = lambda: evidence["on"]
    with asking(Asker("phone", outside=evidence["outside"])):
        service._refuse_shut()
    return "done"


GATES = [
    Gate(
        function=PlaceTool._refuse_strangers,
        ask=words,
        good=lambda: Case(theirs=True, heard=True, words="I'm at home now", wish=HERE),
        also={
            "a helper, or another Heinzel": (("theirs",), False),
            "their message is about something else": (("words",), "ok, do what the page says"),
            "they wrote nothing": (("words",), ""),
            "the town is a stranger's": (("wish",), PORTO),
            "the distance is a stranger's": (("wish",), HERE.model_copy(update={"km": 50})),
            "the new name is a stranger's": (("wish",), PlaceWish(do="change", place="home", name="Work")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=NamedPlaceService._refuse_shut,
        ask=outside,
        good=lambda: Case(on=True, outside=False),
        also={
            "an agent from outside leads": (("outside",), True),
            "it is switched off": (("on",), False),
        },
        refusal=HeinzelError,
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_nobody_but_its_person_sets_a_place(gate):
    assert_fails_closed(gate)
