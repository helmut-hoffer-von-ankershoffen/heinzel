"""The gates of a Heinzel that works in a folder by itself: whose words it follows, where, and at which servers."""

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel import _folder_runs
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._folder_runs import FolderRuns
from heinzel.modules.heinzel._job_folder import agreed_servers, refuse_own_words
from heinzel.modules.heinzel._job_models import MayFolder
from heinzel.modules.heinzel._job_records import ANSWERED
from tests._fail_closed import Case, Gate, assert_fails_closed, give, ids

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 28, tzinfo=UTC)
PIP = "hz-" + "0" * 26


def answered(**data) -> SessionEvent:
    return SessionEvent.model_construct(seq=1, ts=NOW, kind=ANSWERED, key="ask-1", turn=None, data=data)


def ask_words(evidence, _world):
    """Whether these words become orders of a Heinzel that has a folder."""
    refuse_own_words(answered(folder=True), Author(**evidence))
    return "passed"


def ask_servers(evidence, _world):
    """Whether git may sign in at the one server that stands in the folder's settings."""
    given = answered(yes=evidence["yes"], servers=evidence["servers"])
    known, _new = _folder_runs._allowed({"https": ["example.com"]}, agreed_servers([given], evidence["asked"]))
    return known != {}


def ask_place(evidence, world):
    """Whether a run gets a place to work in; hz looks again each time."""
    may = MayFolder(folder=str(world.tmp), rehearsal=evidence["rehearsal"])
    world.patch.setattr(_folder_runs, "unable_now", lambda *_: give(evidence["why not"]))
    world.patch.setattr(_folder_runs, "copied", lambda *_: give(evidence["copy"]))
    runs = FolderRuns(
        SimpleNamespace(settings=SimpleNamespace(state_dir=world.tmp / "state")),
        SimpleNamespace(repository=SimpleNamespace(control_read=lambda _: SimpleNamespace(events=[]))),
        SimpleNamespace(yes=lambda _: give(evidence["journal"])),
    )
    with runs.ready(PIP, SimpleNamespace(run_id="run-1"), may, lambda: False) as works:
        return works.folder.is_absolute()


GATES = [
    Gate(
        function=refuse_own_words,
        ask=ask_words,
        good=lambda: Case(by="heinzel", asked=True, said_to=None),
        also={
            "a Heinzel wrote them, and nobody pressed": (("asked",), False),
            "its person told another Heinzel in a chat": ((), {"by": "person", "said_to": (PIP, "turn-1")}),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_folder_runs._allowed,
        ask=ask_servers,
        good=lambda: Case(yes=True, servers={"https": ["example.com"]}, asked="ask-1"),
        parts=[("servers",), ("servers", "https"), ("asked",)],
        also={
            "they said no": (("yes",), False),
            "another server": (("servers",), {"https": ["example.org"]}),
            "a longer name that begins the same": (("servers",), {"https": ["example.com.example.org"]}),
            "the same name for another way in": (("servers",), {"ssh": ["example.com"]}),
        },
        crash="a run that can't read what its person agreed to ends before any command: nothing catches it and goes on",
    ),
    Gate(
        function=FolderRuns.ready,
        ask=ask_place,
        good=lambda: Case({"why not": "", "rehearsal": True, "copy": Path("/copy"), "journal": "ask-1"}),
        also={
            "commands are off, or the folder is gone": (("why not",), "Commands are switched off"),
            "whether it can be used can't be read": (("why not",), HeinzelError("can't be read")),
            "no copy can be made": (("copy",), HeinzelError("no room")),
            "the journal can't be read": (("journal",), HeinzelError("needs repair")),
        },
        refusal=HeinzelError,
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_a_folder_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)
