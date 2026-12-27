"""The gates of files a Heinzel makes: nothing is written into a folder its person did not give to change (ADR 0236)."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _make_place
from heinzel.modules.heinzel._make_place import Places
from heinzel.modules.heinzel._space_record import GIVEN, STRANGER
from tests._fail_closed import Case, Gate, assert_fails_closed, ids

pytestmark = pytest.mark.unit

GARDEN = Path("/people/ada/Garden")


def places_of(evidence, world) -> Places:
    """The places of one turn, with one folder that was given."""

    def given(_crud, _session):
        if isinstance(evidence["given"], Exception):
            raise evidence["given"]
        folder = SimpleNamespace(name="Garden", path=evidence["given"], change=evidence["change"], why=evidence["why"])
        return [folder]

    world.patch.setattr(_make_place, "folders_of", given)
    places = object.__new__(Places)
    places._crud, places._session = None, "pip"
    places._watched, places._outside = evidence["watched"], lambda: evidence["outside"]
    return places


def ask_may_change(evidence, world):
    return places_of(evidence, world)._may_change(str(GARDEN))


def ask_may_write(evidence, world):
    places_of(evidence, world)._may_write(str(GARDEN))
    return "passed"


def good() -> Case:
    return Case(given=GARDEN, change=True, why="", watched=True, outside=GIVEN)


FOLDER = {
    "only to look": (("change",), False),
    "it is closed": (("why",), "it is gone"),
    "another folder was given": (("given",), GARDEN.parent),
    "the chat can't be read": (("given",), HeinzelError("needs repair")),
}
GATES = [
    Gate(
        function=Places._may_change,
        ask=ask_may_change,
        good=good,
        parts=[("change",)],
        also=FOLDER,
        refusal=HeinzelError,
    ),
    Gate(
        function=Places._may_write,
        ask=ask_may_write,
        good=good,
        parts=[("change",)],
        also=FOLDER
        | {
            "nobody watches": (("watched",), False),
            "a stranger's words were read": (("outside",), STRANGER),
        },
        refusal=HeinzelError,
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_folder_is_changed_only_with_a_yes(gate):
    assert_fails_closed(gate)
