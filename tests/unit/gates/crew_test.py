"""When a Heinzel changes another one or makes a new one at once, and when only a card does (ADR 0220).

hz decides it from how the message came in and what the turn has heard. What it can't read is a card.
"""

from types import SimpleNamespace

import pytest

from heinzel.modules.heinzel import _crew_tools
from heinzel.modules.heinzel._crew_tools import CrewTools
from tests._fail_closed import Case, Gate, assert_fails_closed, give, ids

pytestmark = pytest.mark.unit


def ask_own_words(evidence, _world):
    """The words of the message, when the person wrote it themselves."""
    data = {"origin": give(evidence["origin"])} | ({"sent_by": evidence["sent_by"]} if evidence["sent_by"] else {})
    return _crew_tools.own_words(SimpleNamespace(key=evidence["key"], data=data), "Make Pia.") == "Make Pia."


def ask_at_once(evidence, _world):
    """A turn by what the person wrote in it, whose words it holds and what it has read."""
    rights = SimpleNamespace(heard_a_stranger=lambda: give(evidence["heard"]), has_read=lambda: give(evidence["read"]))
    tools = object.__new__(CrewTools)
    tools._message, tools._stranger, tools._rights = evidence["message"], evidence["stranger"], rights
    tools.unread = SimpleNamespace(read=lambda: give(evidence["unread"]))
    return tools._at_once()


GATES = [
    Gate(
        function=_crew_tools.own_words,
        ask=ask_own_words,
        good=lambda: Case(origin="web-session", key="message-abc", sent_by=""),
        parts=[("origin",)],
        also={
            f"by {way}": (("origin",), way)
            for way in ("mcp-stdio", "mcp-http", "api-bearer", "daemon", "unknown", "WEB-SESSION")
        }
        | {f"as {key}": (("key",), f"message-{key}-1") for key in ("run", "data-answer", "link")}
        | {f"sent by a {kind}": (("sent_by",), kind) for kind in ("heinzel", "local-agent", "token")},
        refused=lambda passed: passed is False,
    ),
    Gate(
        function=CrewTools._at_once,
        ask=ask_at_once,
        good=lambda: Case(message="Make Pia.", stranger=False, heard=False, read=False, unread=[]),
        parts=[],
        also={
            "nothing the person wrote": (("message",), ""),
            "only white space": (("message",), " \n"),
            "a stranger in what it hears": (("stranger",), True),
            "a stranger in this turn": (("heard",), True),
            "private data read": (("read",), True),
            "a place that was read": (("unread",), ["mail"]),
        },
        refused=lambda passed: passed is False,
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_the_crew_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)
