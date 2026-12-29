"""What a person and an agent see and change of a Heinzel's own schedule, through its operations (ADR 0206)."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from rich.console import Console

from heinzel import CallIdentity, HeinzelError
from heinzel.modules.heinzel import _own_standing
from heinzel.modules.heinzel._own_models import OwnWhen
from heinzel.modules.heinzel._own_operations import register_own_operations
from heinzel.modules.heinzel._own_render import render_own
from heinzel.modules.heinzel._own_standing import StandingEntry, register_standing_entry
from tests.unit.modules.heinzel_job_runs_test import ALL
from tests.unit.modules.heinzel_own_schedule_test import WASHING, berlin, house

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
__all__ = ["berlin", "house"]


@pytest.fixture
def call(house):
    """Call one of the operations as `who`, the person in the app unless said otherwise."""
    operations = {}

    def operation(**_said):
        return lambda function: operations.setdefault(function.__name__, function)

    register_own_operations(SimpleNamespace(operation=operation))
    given = {"service": house.crud, "kernel": house.kernel, "current": house.user, "session_id": house.session}

    def called(name, *, who="web-session", **arguments):
        function = operations[name.replace("-", "_")]
        takes = {key: value for key, value in given.items() if key in function.__annotations__}
        with house.user.using(CallIdentity(house.user.owner(), who, "x", "hz", ALL)):
            return function(**takes, **arguments)

    return called


def shown(result) -> str:
    console = Console(width=200)
    with console.capture() as said:
        console.print(render_own(result))
    return said.get()


def test_its_person_keeps_pauses_resumes_and_removes_an_entry(house, call):
    now = call("save-own-entry", what="waters the garden", prompt="Remind them.", every_minutes=60, until="18:00")
    [entry] = now.entries
    assert entry.line == "Waters the garden, every hour until 18:00 today"
    assert "Its words: Remind them." in shown(now)
    [paused] = call("pause-own-entry", entry_id=entry.entry_id, until="2027-01-04", why="it rains").entries
    assert (paused.state, paused.by_person) == ("paused", True)
    assert paused.line == "Waters the garden, every hour until 18:00 today: paused until 4 January, it rains"
    [again] = call("resume-own-entry", entry_id=entry.entry_id).entries
    assert again.state == "on"
    [other] = call(
        "save-own-entry", what="waters the garden", prompt="Remind them.", at=["09:00"], entry_id=entry.entry_id
    ).entries
    assert other.line == "Waters the garden, every day at 09:00"
    gone = call("drop-own-entry", entry_id=entry.entry_id)
    assert gone.entries == []
    assert "Its own schedule is empty." in shown(gone)


@pytest.mark.parametrize(
    ("arguments", "why"),
    [
        ({}, "Say when: every_minutes, at, once or rule"),
        ({"once": "2027-01-04T09:00", "every_minutes": 60}, "once is one moment alone"),
        ({"every_minutes": 5}, "288 times in one day"),
        ({"at": ["09:00"], "of_month": ["fifth fri"]}, "should match pattern"),
        ({"every_minutes": 60, "until": "2026-12-01"}, "has passed"),
        ({"every_minutes": 60, "entry_id": "own-1"}, "There is no such entry"),
    ],
)
def test_what_does_not_fit_is_refused_with_a_reason(house, call, arguments, why):
    with pytest.raises(HeinzelError, match=why):
        call("save-own-entry", what="waters the garden", prompt="Remind them.", **arguments)


def test_its_person_can_set_weeks_and_days_of_the_month(house, call):
    more = {"what": "waters the garden", "prompt": "Remind them.", "at": ["09:00"]}
    call("save-own-entry", **more, of_month=["last Friday"])
    call("save-own-entry", **more, days=["tue"], every_weeks=2, not_on=["2027-01-12"])
    assert house.lines() == [
        "Waters the garden, on the last Friday of each month at 09:00",
        "Waters the garden, every second week, Tue at 09:00 from 29 December, not on 12 January",
    ]


def test_an_agent_reads_it_without_words_that_may_repeat_what_was_read_and_changes_nothing(house, call):
    house.says(WASHING | {"every_minutes": 120}, stranger=True, message="Look every two hours.")
    [entry] = call("own-schedule", who="mcp-stdio").entries
    assert (entry.line, entry.prompt) == ("Left out here: it may repeat private data.", "")
    assert "washing machine" in call("own-schedule").entries[0].line
    for name in ("pause-own-entry", "resume-own-entry", "drop-own-entry"):
        with pytest.raises(HeinzelError):
            call(name, who="self-chat", entry_id=entry.entry_id)


def test_what_hz_sets_can_be_paused_and_not_removed(house, call, monkeypatch):
    monkeypatch.setattr(_own_standing, "_REGISTERED", {})
    register_standing_entry(
        StandingEntry(
            key="dream",
            what="thinks back on its day",
            when=lambda _crud, _session: OwnWhen(times=["03:10"]),
            run=lambda _wake: None,
        )
    )
    [paused] = call("pause-own-entry", entry_id="own-hz-dream").entries
    assert (paused.standing, paused.state, paused.by_person) == (True, "paused", True)
    with pytest.raises(HeinzelError, match="Your person paused this"):
        house.says({"do": "pause", "entry": "own-hz-dream", "until": "2026-12-27"})
    with pytest.raises(HeinzelError, match="you can pause it"):
        call("drop-own-entry", entry_id="own-hz-dream")
    [on] = call("resume-own-entry", entry_id="own-hz-dream").entries
    assert on.next_at == datetime(2026, 12, 27, 2, 10, tzinfo=UTC)
    assert "hz set this for every Heinzel" in shown(call("own-schedule"))
