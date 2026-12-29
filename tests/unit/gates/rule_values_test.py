"""The gates before hz looks at a value for a rule: a closed note, a key, a retired Heinzel (ADR 0264)."""

from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.kernel import HeinzelError
from heinzel.modules.heinzel import _rule_files, _rule_process
from heinzel.modules.heinzel._artifact_reading import NotReadError, Reading
from heinzel.modules.heinzel._job_records import RETIRED
from tests._fail_closed import Case, Gate, assert_fails_closed, give, ids
from tests.unit.gates.job_test import NOW, PIP, event

pytestmark = pytest.mark.unit

NOTES = Path("/notes")
KEPT = "open\0plans/garden.md\0stamp"


def ask_closed(evidence, world):
    """A note in a folder, and what hz knows of the closed ones."""
    world.patch.setattr(_rule_files, "closed_notes", lambda _: give(evidence["closed"]))
    look = SimpleNamespace(kernel=None, now=NOW, answers=dict(evidence["known"]))
    file = SimpleNamespace(top=NOTES, path="plans/garden.md", folder=SimpleNamespace(written=lambda path: path))
    _rule_files._refuse_closed(look, file, "stamp")
    return "passed"


def ask_key(evidence, _world):
    _rule_process._refuse_a_key(evidence["name"], evidence["value"])
    return "passed"


def ask_retired(evidence, _world):
    reading = Reading.__new__(Reading)
    events = [event(1, evidence["then"], None)] if evidence["then"] else []
    repository = SimpleNamespace(control_read=lambda _: give(evidence["journal"]) or SimpleNamespace(events=events))
    reading._crud, reading._session = SimpleNamespace(repository=repository), PIP
    reading._refuse_retired()
    return "passed"


GATES = [
    Gate(
        function=_rule_files._refuse_closed,
        ask=ask_closed,
        good=lambda: Case(closed=(NOTES / ".trash",), known={}),
        also={
            "the note is closed": (("closed",), (NOTES / "plans/garden.md",)),
            "its folder is closed": (("closed",), (NOTES / "plans",)),
            "all notes are closed": (("closed",), (NOTES,)),
            "nobody can say which are closed": (("closed",), HeinzelError("The notes can't be read now")),
            "the disk fails": (("closed",), OSError("gone")),
        },
        refusal=HeinzelError,
    ),
    *(
        Gate(
            function=_rule_files._refuse_closed,
            ask=ask_closed,
            good=lambda: Case(closed=(NOTES,), known={KEPT: (NOW - timedelta(minutes=1), None)}),
            also={why: (("known",), known)},
            refusal=HeinzelError,
        )
        for why, known in (
            ("the last answer is too old", {KEPT: (NOW - timedelta(minutes=2), None)}),
            ("the last answer is from a clock that ran ahead", {KEPT: (NOW + timedelta(minutes=1), None)}),
            ("the note changed since", {KEPT + "2": (NOW, None)}),
        )
    ),
    Gate(
        function=_rule_process._refuse_a_key,
        ask=ask_key,
        good=lambda: Case(name="STAGE", value="live"),
        also={
            "the name says key": (("name",), "SHOP_API_KEY"),
            "the name says password": (("name",), "db_password"),
            "the name says token": (("name",), "GH_TOKEN"),
            "an address with a sign-in": (("value",), "https://somebody@shop.example/x"),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=Reading._refuse_retired,
        ask=ask_retired,
        good=lambda: Case(then=None, journal=None),
        also={
            "the Heinzel is retired": (("then",), RETIRED),
            "its journal can't be read": (("journal",), HeinzelError("damaged")),
            "the disk fails": (("journal",), OSError("gone")),
        },
        refusal=(NotReadError, HeinzelError),
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_hz_looks_at_nothing_that_is_closed(gate):
    assert_fails_closed(gate)
