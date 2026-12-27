"""When a command of a Heinzel may see what is marked: only while somebody watches the answer (ADR 0220)."""

from types import SimpleNamespace

import pytest

from heinzel.modules.heinzel import _command_may
from tests._fail_closed import Case, Gate, assert_fails_closed, give, ids

pytestmark = pytest.mark.unit


def ask_may_see(evidence, _world):
    """A command that asks for private and marked things, in a turn that is watched or not."""
    _command_may.may_see(SimpleNamespace(marked=True), _command_may.Turn(watched=give(evidence["watched"])))
    return True


GATES = [
    Gate(
        function=_command_may.may_see,
        ask=ask_may_see,
        good=lambda: Case(watched=True),
        also={"nobody watches": (("watched",), False), "nobody can say": (("watched",), None)},
        refusal=_command_may.NeedsYesError,
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_the_commands_refuses_what_nobody_watches(gate):
    assert_fails_closed(gate)
