"""The gate before a run on a trigger: nothing begins without a change that still counts (ADR 0264)."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from heinzel.kernel import HeinzelError
from heinzel.modules.heinzel import _rules
from heinzel.modules.heinzel._rule_memory import Change, SessionSeen, TaskSeen
from heinzel.modules.heinzel._rule_models import Rule
from heinzel.modules.heinzel._rules import Ruled, Rules
from tests._fail_closed import Case, Gate, assert_fails_closed, ids
from tests.unit.gates.job_test import NOW, PIP

pytestmark = pytest.mark.unit

RULE = Rule(when={"of": "network", "is": True})


def seen(**more):
    """What hz remembers of the one task: a change that waits."""
    waits = [Change(number=1, at=NOW, became=True)]
    return SessionSeen(tasks={"own-1": TaskSeen(**{"of": RULE.digest, "began": NOW, "waits": waits} | more)})


def ask(evidence, _world):
    tasks = [Ruled("own-1", "looks", RULE, "since", rests=evidence["rests"])]
    rules = Rules.__new__(Rules)
    crud = SimpleNamespace(repository=SimpleNamespace(control_read=lambda _: SimpleNamespace(events=[])))
    rules._crud, rules._session = crud, PIP
    rules.memory = SimpleNamespace(read=lambda: evidence["seen"])
    with patch.object(_rules, "ruled", lambda *_: tasks):
        found = rules.ready(NOW)
        assert Rules._ready(evidence["seen"], tasks, [], NOW) == found
    return found


GATES = [
    Gate(
        function=function,
        ask=ask,
        good=lambda: Case(rests=False, seen=seen()),
        also={
            "the task is paused or over": (("rests",), True),
            "nothing turned": (("seen",), seen(waits=[])),
            "hz has never looked": (("seen",), SessionSeen()),
            "the rule was changed since": (("seen",), seen(of="another")),
            "a run for it goes on": (("seen",), seen(run="run-1")),
            "a run for it just failed": (("seen",), seen(again=NOW + timedelta(minutes=1))),
            "it failed twice": (("seen",), seen(rests=True)),
            "it woke twelve times today": (("seen",), seen(woken=[NOW] * 12)),
        },
        refused=lambda found: found == [],
        refusal=HeinzelError,
        crash="hz reads its own file through a strict model, and the look that met something odd begins nothing",
    )
    for function in (Rules.ready, Rules._ready)
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_no_run_begins_on_a_trigger_without_a_change_that_counts(gate):
    assert_fails_closed(gate)
