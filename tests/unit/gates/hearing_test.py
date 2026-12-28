"""The gate before the microphone: the person whose hz it is, no agent, and only while it is switched on (ADR 0230)."""

import pytest

from heinzel.kernel import CallIdentity, CurrentUser, HeinzelError
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _hearing_operations
from tests._fail_closed import Case, Gate, assert_fails_closed, ids

pytestmark = pytest.mark.unit


def ask_allowed(evidence, world):
    world.patch.setattr(_hearing_operations, "switched_on", lambda: evidence["on"])
    user = CurrentUser(world.tmp / "identity")
    who = CallIdentity(
        evidence["who"] or user.owner(),
        evidence["surface"],
        "someone",
        "hz",
        frozenset({"private:read", "private:write"}),
    )
    with user.using(who), calling(Caller(evidence["caller"], "web-session", attended=True)):
        _hearing_operations._allowed(user)
    return "passed"


GATES = [
    Gate(
        function=_hearing_operations._allowed,
        ask=ask_allowed,
        good=lambda: Case(on=True, who=None, surface="web-session", caller="person"),
        also={
            "it is switched off": (("on",), False),
            "somebody else asks": (("who",), "somebody-else"),
            "an agent asks": (("caller",), "agent"),
        },
        refusal=HeinzelError,
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_the_gate_before_the_microphone_refuses_everybody_else(gate):
    assert_fails_closed(gate)
