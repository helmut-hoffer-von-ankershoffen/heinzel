"""The gate of a night: which notes a Heinzel may touch while nobody watches (ADR 0223)."""

from types import SimpleNamespace

import pytest

from heinzel.modules.heinzel._dream_write import _may
from heinzel.modules.heinzel._note_index import PERSON
from heinzel.modules.heinzel._note_models import NoteMark
from tests._fail_closed import Case, Gate, assert_fails_closed, ids

pytestmark = pytest.mark.unit

BOOK = SimpleNamespace(folder=SimpleNamespace(own="Garden"))


def ask_may(evidence, _world):
    return _may(SimpleNamespace(**{part: evidence[part] for part in evidence}), BOOK)


GATES = [
    Gate(
        function=_may,
        ask=ask_may,
        good=lambda: Case(workspace="Garden", kind="Note", about="", mark=NoteMark()),
        parts=[("workspace",), ("kind",), ("mark",)],
        also={
            "a copy from another workspace": (("workspace",), "Office"),
            "the page of a Heinzel": (("kind",), "Heinzel"),
            "a diary": (("kind",), "Diary"),
            "the profile of the person": (("about",), PERSON),
            "it may repeat private data": (("mark",), NoteMark(private=["mail"])),
            "it may repeat a stranger": (("mark",), NoteMark(strangers=True)),
        },
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_night_leaves_alone_what_it_cannot_read(gate):
    assert_fails_closed(gate)
