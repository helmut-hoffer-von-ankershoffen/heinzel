"""The gates of a Heinzel's own schedule: what wakes it, how often, and nothing that never comes (ADR 0206)."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from heinzel.kernel import HeinzelError
from heinzel.modules.heinzel import _own_journal, _own_tools
from heinzel.modules.heinzel._job_records import RETIRED
from heinzel.modules.heinzel._own_end import refuse_to_end
from heinzel.modules.heinzel._own_journal import OwnJournal, refuse_too_often
from heinzel.modules.heinzel._own_models import OwnEntry, OwnPause, OwnWhen
from heinzel.modules.heinzel._own_page_models import OwnPage
from heinzel.modules.heinzel._own_pages import refuse_more_pages
from heinzel.modules.heinzel._own_records import OWN_DROPPED, OWN_SAVED, own_facts
from heinzel.modules.heinzel._own_times import Kept
from heinzel.modules.heinzel._own_tools import OwnTools
from tests._fail_closed import Case, Gate, assert_fails_closed, ids
from tests.unit.gates.job_test import NOW, PIP, event, journal_of

pytestmark = pytest.mark.unit


def entry_of(entry_id="own-1", minutes=60, **more) -> OwnEntry:
    return OwnEntry(
        entry_id=entry_id,
        what="waters the garden",
        prompt="Remind them.",
        when=OwnWhen(every_minutes=minutes, **{key: more.pop(key) for key in ("until", "count") if key in more}),
        **more,
    )


def saved(**more):
    return entry_of(**more).model_dump(mode="json")


def ask_may_run(evidence, _world):
    """The journal of one Heinzel with one entry."""
    events = [
        event(1, OWN_SAVED, None, entry_id="own-1", new_times=True),
        *([event(2, evidence["then"], None, entry_id="own-1")] if evidence["then"] else []),
    ]
    journal = OwnJournal(journal_of(events, evidence["journal"], evidence["saved"]).crud)
    assert journal.may_run(PIP, "own-1") == entry_of().as_job
    return "passed"


def ask_too_often(evidence, _world):
    """One entry beside another one, on a day that woke the Heinzel some times already."""
    with patch.object(_own_journal, "A_DAY", 48):
        others = [Kept.new(entry_of("own-2", evidence["beside"]), NOW)]
        entry = entry_of(minutes=evidence["minutes"], alone=evidence["alone"])
        refuse_too_often(entry, others, own_facts([]), NOW)
    return "passed"


def ask_more_pages(evidence, _world):
    """An entry with a page beside others that have one."""
    page = OwnPage(address="larch.net")
    entry = entry_of(minutes=60)
    watching = entry.model_copy(update={"when": entry.when.model_copy(update={"page": page})})
    others = [Kept.new(watching, NOW)] * evidence["beside"]
    refuse_more_pages(watching if evidence["page"] else entry, others)
    return "passed"


def ask_refuse(evidence, _world):
    """An entry beside one that stands already."""
    events = [event(1, OWN_SAVED, None, entry_id="own-2", new_times=True), event(2, evidence["then"], None)]
    journal = OwnJournal(journal_of(events, None, saved(entry_id="own-2", minutes=evidence["beside"])).crud)
    assert journal.refuse(PIP, entry_of(minutes=evidence["minutes"]), events, NOW) is None
    return "passed"


def ask_never(evidence, _world):
    OwnTools._refuse_never(evidence["entry"], NOW)
    return "passed"


def ask_unknown(evidence, _world):
    """Whether hz can ever see what the entry waits for."""
    tools = OwnTools(SimpleNamespace(), PIP, SimpleNamespace())
    with patch.object(_own_tools, "cannot_tell", lambda *_: evidence["why"]):
        assert tools._refuse_unknown(OwnWhen(every_minutes=5, it_is="rain")) is None
    return "passed"


def ask_to_end(evidence, _world):
    """A run wants to end what comes again and again."""
    entry = entry_of(ends_when=evidence["ends_when"], pause=evidence["pause"])
    refuse_to_end(Kept.new(entry, NOW), evidence["do"], evidence["when"], NOW)
    return "passed"


GATES = [
    Gate(
        function=OwnJournal.may_run,
        ask=ask_may_run,
        good=lambda: Case(then=None, journal=None, saved=saved()),
        parts=[("saved",), ("saved", "when")],
        also={
            "it was paused": (("saved",), saved(pause=OwnPause(by="person"))),
            "it was dropped": (("then",), OWN_DROPPED),
            "the Heinzel is retired": (("then",), RETIRED),
            "the journal can't be read": (("journal",), HeinzelError("needs repair")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=refuse_too_often,
        ask=ask_too_often,
        good=lambda: Case(minutes=60, beside=60, alone=False),
        also={
            "48 a day and one more": (("minutes",), 30),
            "too many together": (("beside",), 30),
            "24 a day that nobody watched being set": (("alone",), True),
        },
        refusal=HeinzelError,
        crash="hz counts what it has read and checked itself",
    ),
    Gate(
        function=refuse_more_pages,
        ask=ask_more_pages,
        good=lambda: Case(page=True, beside=4),
        also={"hz looks at five for it already": (("beside",), 5)},
        refusal=HeinzelError,
        crash="hz counts the entries it has read itself",
    ),
    Gate(
        function=OwnJournal.refuse,
        ask=ask_refuse,
        good=lambda: Case(then="message.accepted", minutes=60, beside=60),
        also={
            "the Heinzel is retired": (("then",), RETIRED),
            "48 a day and one more": (("minutes",), 15),
            "too many together": (("beside",), 30),
        },
        refusal=HeinzelError,
        crash="hz made the entry itself and has read the journal under its lock",
    ),
    Gate(
        function=OwnTools._refuse_never,
        ask=ask_never,
        good=lambda: Case(entry=entry_of(until=NOW + timedelta(hours=3))),
        also={"it ends before its first time": (("entry",), entry_of(until=NOW + timedelta(minutes=5)))},
        refusal=HeinzelError,
        crash="hz made the entry itself a moment ago",
    ),
    Gate(
        function=OwnTools._refuse_unknown,
        ask=ask_unknown,
        good=lambda: Case(why=""),
        also={"nothing here can tell it": (("why",), "this Mac has no battery")},
        refusal=HeinzelError,
        crash="the reason is hz's own words, empty when there is none",
    ),
    Gate(
        function=refuse_to_end,
        ask=ask_to_end,
        good=lambda: Case(do="drop", ends_when="until the parcel is there", pause=None, when=None),
        also={
            "its person named no end": (("ends_when",), None),
            "it would pause and not end": (("do",), "pause"),
            "its person paused it": (("pause",), OwnPause(by="person")),
        },
        refusal=HeinzelError,
        crash="hz has read the entry itself, and the run names one of a few words",
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_its_own_schedule_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)
