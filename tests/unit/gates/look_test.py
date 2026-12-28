"""The gate before a change of a Heinzel's look or name: only over the newest one that hz has."""

import pytest

from heinzel.modules.heinzel._profile_changed import ProfileChangedError, require_newest
from tests._fail_closed import Case, Gate, assert_fails_closed, ids

pytestmark = pytest.mark.unit


def ask_newest(evidence, _world):
    require_newest(evidence["seen"], 3, before="saving")
    return "passed"


GATES = [
    Gate(
        function=require_newest,
        ask=ask_newest,
        good=lambda: Case(seen=3),
        also={
            "an older one was seen": (("seen",), 2),
            "one that is not there yet": (("seen",), 4),
            "a number that is no whole one": (("seen",), 3.0),
        },
        refusal=ProfileChangedError,
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_the_look_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)
