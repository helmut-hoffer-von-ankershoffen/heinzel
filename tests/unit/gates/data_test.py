"""The gates of the person's data: a Heinzel reads a kind only by a press that still holds (ADR 0193)."""

import contextlib
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from heinzel import SessionEvent
from heinzel.kernel import HeinzelError
from heinzel.modules.heinzel import _data_operations
from heinzel.modules.heinzel._data_journal import ANSWERED, TAKEN_BACK
from heinzel.modules.heinzel._data_rights import TurnDataRights
from heinzel.services.core._identity import Principal
from tests._fail_closed import Case, Gate, assert_fails_closed, give, ids

pytestmark = pytest.mark.unit

TURN, OTHER_TURN = "interactive-now", "interactive-before"
OWNER, STRANGER = Principal("u-" + "a" * 32), Principal("u-" + "b" * 32)
WRITES = frozenset({"private:read", "private:write"})


def event(seq, kind, data, turn=TURN):
    return SessionEvent.model_construct(
        seq=seq, ts=datetime(2026, 12, 24, tzinfo=UTC), kind=kind, key=turn, turn=turn, data=data
    )


def ask_right(evidence, _world):
    """What a turn hears about work items, when the journal holds this one answer."""
    said = SimpleNamespace(
        events=[
            event(1, "interactive.started", {}),
            event(2, evidence["what"], evidence["said"], evidence["turn"]),
            *([event(3, TAKEN_BACK, {"kind": "work-items"})] if evidence["taken"] else []),
        ]
    )

    @contextlib.contextmanager
    def writer(_session):
        yield SimpleNamespace(append=lambda *_args, **_kwargs: None)

    repository = SimpleNamespace(control_read=lambda _session: give(evidence["journal"]) or said, control_writer=writer)
    current = SimpleNamespace(local_read=lambda _head: contextlib.nullcontext())
    return TurnDataRights(current, repository, "hz-1", TURN, attended=evidence["there"]).refusal("work-items")


def right(answer, turn=TURN):
    return lambda: Case(
        what=ANSWERED, said={"kind": "work-items", "answer": answer}, turn=turn, taken=False, there=True, journal=None
    )


def ask_press(evidence, world):
    caller = evidence["caller"]
    world.patch.setattr(_data_operations, "caller_or_none", lambda: caller and SimpleNamespace(kind=caller))
    context = SimpleNamespace(
        authentication=evidence["way"], principal=evidence["who"], permissions=evidence["permissions"]
    )
    _data_operations._pressed(SimpleNamespace(context=lambda: give(context), owner=lambda: OWNER))
    return "passed"


COMMON = {
    "it was taken back": (("taken",), True),
    "it is about other data": (("said", "kind"), "mail"),
    "the Heinzel only asked": (("what",), "data.asked"),
    "somebody wrote that they agreed": (("said", "answer"), "yes, always"),
    "they said no": (("said", "answer"), "no"),
    "the journal can't be read": (("journal",), HeinzelError("needs repair")),
}
GATES = [
    Gate(
        function=TurnDataRights.refusal,
        ask=ask_right,
        good=right("always", OTHER_TURN),
        parts=[("said", "kind"), ("said", "answer")],
        also=COMMON,
        refusal=HeinzelError,
        refused=lambda said: isinstance(said, str) and said.startswith("Not read"),
    ),
    Gate(
        function=TurnDataRights.refusal,
        ask=ask_right,
        good=right("once"),
        parts=[("said", "kind"), ("said", "answer")],
        also=COMMON | {"it was for another answer": (("turn",), OTHER_TURN), "nobody is there": (("there",), False)},
        refusal=HeinzelError,
        refused=lambda said: isinstance(said, str) and said.startswith("Not read"),
    ),
    Gate(
        function=_data_operations._pressed,
        ask=ask_press,
        good=lambda: Case(way="web-session", who=OWNER, permissions=WRITES, caller="person"),
        parts=[("way",), ("who",)],
        also={f"by {way}": (("way",), way) for way in ("cli", "api-bearer", "mcp-stdio", "daemon", "self-chat")}
        | {f"by a {kind}": (("caller",), kind) for kind in ("heinzel", "local-agent", "token", "daemon")}
        | {
            "another account": (("who",), STRANGER),
            "a call that may only read": (("permissions",), frozenset({"private:read"})),
        },
        refusal=HeinzelError,
        crash="how a call came in is a word the head sets itself, never text from outside",
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_private_data_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)
