"""When a Heinzel's skill counts at once, and when it is only a card (ADR 0237).

hz decides it from who wrote the message and whose words the turn holds. What it can't read is a card.
"""

from types import SimpleNamespace

import pytest

from heinzel.modules.heinzel._skill_tools import SkillTools
from tests._fail_closed import Case, Gate, assert_fails_closed, give, ids

pytestmark = pytest.mark.unit

GREET = SimpleNamespace(id="s-greet")


def tools_of(evidence):
    """A turn by what the person wrote in it, what it opened and whose words it holds."""
    rights = SimpleNamespace(
        heard_a_stranger=lambda: give(evidence["heard"]),
        has_read=lambda: give(evidence["read"]),
        reads_now=lambda: give(evidence["heard"]),
        strangers=lambda: give(evidence["where"]),
    )
    tools = object.__new__(SkillTools)
    tools._message, tools._stranger, tools._rights = evidence["message"], evidence["stranger"], rights
    tools._reads_now, tools._from_elsewhere = evidence["stranger"], evidence["opened"]
    tools._was_clean = evidence["clean"]
    tools.unread = SimpleNamespace(read=lambda: give(evidence["unread"]))
    return tools


def clean(**more):
    said = {"message": "Greet them.", "stranger": False, "heard": False, "read": False, "unread": [], "clean": False}
    return Case(**said | {"opened": set(), "where": frozenset()} | more)


def after_opening():
    """The answer that opened a skill of others, which is then changed."""
    return clean(opened={"s-greet"}, where=frozenset({"skill"}), heard=True, clean=True)


MORE = {
    "nothing the person wrote": (("message",), " "),
    "a stranger in what it hears": (("stranger",), True),
    "private data read": (("read",), True),
    "a place that was read": (("unread",), ["mail"]),
}
GATES = [
    Gate(
        function=SkillTools._may_ask,
        ask=lambda evidence, _world: tools_of(evidence)._may_ask(),
        good=clean,
        parts=[("heard",)],
        also={"a skill of others is open": (("opened",), {"s-greet"}), "a page came in": (("stranger",), True)},
        refused=lambda passed: passed is False,
    ),
    Gate(
        function=SkillTools._counts_now,
        ask=lambda evidence, _world: tools_of(evidence)._counts_now(GREET),
        good=clean,
        parts=[],
        also=MORE | {"a stranger in this turn": (("heard",), True), "another one is open": (("opened",), {"s-other"})},
        refused=lambda passed: passed is False,
    ),
    Gate(
        function=SkillTools._counts_now,
        ask=lambda evidence, _world: tools_of(evidence)._counts_now(GREET),
        good=after_opening,
        parts=[],
        also=MORE
        | {
            "another one is open too": (("opened",), {"s-greet", "s-other"}),
            "a page came in after it": (("where",), frozenset({"skill", "web"})),
            "somebody else's words were there before": (("clean",), False),
        },
        refused=lambda passed: passed is False,
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_the_skills_fails_closed(gate):
    assert_fails_closed(gate)
