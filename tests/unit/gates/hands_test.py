"""The gates of the hands in calendar and files: they look only where the person lets this Heinzel (ADR 0248)."""

from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._calendar_hands import refuse_long_lines
from heinzel.modules.heinzel._calendar_tools import CalendarKit
from heinzel.modules.heinzel._hands_kit import HandsKit
from tests._fail_closed import Case, Gate, assert_fails_closed, give, ids

pytestmark = pytest.mark.unit

NO_YES = "Not read for this message: hz now asks the person."


def kit(evidence):
    """The hands of a turn, whose rights answer what `evidence` says."""
    rights = SimpleNamespace(
        refusal=lambda _kind: give(evidence["refusal"]), note_read=lambda _what: give(evidence["note"])
    )
    return CalendarKit(None, SimpleNamespace(rights=rights if evidence["there"] else None))


def ask_read(evidence, _world):
    kit(evidence)._may_read("documents")
    return "passed"


def ask_look(evidence, _world):
    kit(evidence)._may_look()
    return "passed"


def ask_replace(evidence, _world):
    stands = SimpleNamespace(title=evidence["title"], location=evidence["place"])
    refuse_long_lines(stands, evidence["new title"], evidence["new place"])
    return "passed"


def short_lines():
    return Case({"title": "t" * 299, "place": "", "new title": "Larch", "new place": "Porto"})


def good():
    return Case(refusal=None, note=None, there=True)


COMMON = {
    "the person was not asked yet": (("refusal",), NO_YES),
    "a refusal without words": (("refusal",), ""),
    "the journal can't be read": (("refusal",), HeinzelError("needs repair")),
    "the chat has no rights": (("there",), False),
}

GATES = [
    Gate(function=HandsKit._may_read, ask=ask_read, good=good, also=COMMON, refusal=HeinzelError),
    Gate(
        function=CalendarKit._may_look,
        ask=ask_look,
        good=good,
        also=COMMON | {"that it is private can't be noted": (("note",), HeinzelError("needs repair"))},
        refusal=HeinzelError,
    ),
    Gate(
        function=refuse_long_lines,
        ask=ask_replace,
        good=short_lines,
        also={f"a {part} that may be cut": ((part,), "x" * 300) for part in short_lines()},
        refusal=HeinzelError,
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_the_hands_refuses_without_a_yes(gate):
    assert_fails_closed(gate)
