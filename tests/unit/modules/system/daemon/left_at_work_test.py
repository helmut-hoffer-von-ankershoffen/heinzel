"""kill -9 of hz alone: its uv works on, and the change has not ended before uv has (ADR 0108). Real processes."""

import json
import os
import signal
import subprocess
import sys
import time
from contextlib import suppress

import pytest

from heinzel.modules.system.daemon import DaemonService, DaemonSettings, _installation_lifecycle
from heinzel.modules.system.daemon import _abandoned_mutation as abandoned
from heinzel.modules.system.daemon._left_at_work import Process, born, left_by, members
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

HZ = """
import json, subprocess, sys, time
from pathlib import Path
from heinzel.modules.system.daemon import _abandoned_mutation as abandoned
marker = Path(sys.argv[1])
marker.write_text(json.dumps(abandoned.own_record("a" * 64, abandoned.host_boot()[0]), indent=2) + "\\n")
marker.chmod(0o600)
uv = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
print(uv.pid, flush=True)
time.sleep(60)
"""
"""hz as it changes its tool: it writes the marker, then starts uv and waits for it."""


@pytest.fixture
def service(make_kernel, settings, tmp_path):
    made = DaemonService(make_kernel(), settings, DaemonSettings(unit_dir=tmp_path / "units"))
    made.state_dir.mkdir(parents=True, mode=0o700)
    return made


@pytest.fixture
def started():
    """What a test starts in groups of its own; none of it outlives the test."""
    groups: list[subprocess.Popen[str]] = []

    def start(command: list[str]) -> subprocess.Popen[str]:
        groups.append(subprocess.Popen(command, stdout=subprocess.PIPE, text=True, start_new_session=True))
        return groups[-1]

    yield start
    for process in groups:
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
        process.communicate(timeout=scaled(10))


def gone(pid: int) -> None:
    os.kill(pid, signal.SIGKILL)
    end = time.monotonic() + scaled(10)
    while abandoned.process_exists(pid) and time.monotonic() < end:
        time.sleep(scaled(0.01))


def test_a_change_goes_on_as_long_as_its_uv_does(service, started):
    lifecycle = _installation_lifecycle(service)
    hz = started([sys.executable, "-c", HZ, str(service.state_dir / "mutation-pending.json")])
    uv = int(hz.stdout.readline())
    assert not service.change_left()
    hz.kill()
    hz.wait(timeout=scaled(10))
    for _ in range(3):
        assert not service.change_left()  # the daemon doesn't touch the tool that uv still changes
    assert lifecycle.working()  # nor does another update, or a web server that starts
    gone(uv)
    assert service.change_left()
    assert not lifecycle.working()


UP_FOR = 2 * 3_600 * 10**9
"""Two hours: a runner that started minutes ago has no change that began an hour ago."""


@pytest.mark.parametrize("began", ["a moment", "too long", "tomorrow, by a wrong clock"])
def test_what_hangs_holds_the_jobs_for_a_quarter_of_an_hour_at_most(service, started, monkeypatch, began):
    """The youngest process counts, not the change: its uv can be on the third try, an hour after the change began."""
    boot = abandoned.host_boot()[0]
    monkeypatch.setattr(service, "_host_boot", lambda: (boot, time.time_ns() - UP_FOR))
    marker = service.state_dir / "mutation-pending.json"
    hz = started([sys.executable, "-c", HZ, str(marker)])
    hz.stdout.readline()
    hz.kill()
    hz.wait(timeout=scaled(10))
    hour = time.time() - 3600
    os.utime(marker, (hour, hour))
    later = {"a moment": 0.0, "too long": -abandoned.WORK_LEFT_FOR.total_seconds(), "tomorrow, by a wrong clock": 9e4}
    look = members
    monkeypatch.setattr(
        abandoned, "members", lambda group: [p._replace(since=p.since + later[began]) for p in look(group)]
    )
    assert service.change_left() is (began != "a moment")
    assert service.work_left() is (began == "a moment")
    left = abandoned._orphan(service.state_dir, service._held_evidence)
    assert (left and left.reason) == (None if began == "a moment" else abandoned.OVERDUE)  # as the log says it, once


def test_a_script_that_called_hz_and_goes_on_holds_nothing(service, started):
    """Its group lives on, and so would the marker: no job started for as long as the script runs."""
    marker = service.state_dir / "mutation-pending.json"
    script = f'"{sys.executable}" -c "$1" "{marker}"; echo over; sleep 60; true'
    shell = started(["/bin/sh", "-c", script, "sh", HZ])
    uv = int(shell.stdout.readline())
    hz = json.loads(marker.read_text())
    assert hz["process_group"] == shell.pid != hz["pid"]
    os.kill(hz["pid"], signal.SIGKILL)
    assert shell.stdout.readline() == "over\n"
    assert not service.change_left()
    gone(uv)
    assert service.change_left()
    assert len(members(shell.pid)) == 2  # the script and its next command


@pytest.mark.parametrize("reused", ["the owner's", "its group's"])
def test_a_number_that_was_given_away_again_holds_nothing(service, started, reused):
    other = started([sys.executable, "-c", "import time; print(flush=True); time.sleep(60)"])
    other.stdout.readline()
    pid = other.pid if reused == "the owner's" else 2**31 - 1
    record = abandoned.mutation_record("a" * 64, pid, abandoned.host_boot()[0], other.pid, born(other.pid) - 1)
    service._write_state("mutation-pending.json", record)
    assert service.change_left()
    record["born"] = born(other.pid)
    service._write_state("mutation-pending.json", record)
    assert service.change_left() is (reused != "the owner's")  # that one lives, and it is the same process


@pytest.mark.parametrize("change", [{"process_group": 0}, {"born": True}, {"born": "7"}, {"more": 1}])
def test_a_marker_with_anything_else_in_it_is_nobodys(service, change):
    record = abandoned.mutation_record("a" * 64, 7, None, 7, 7) | change
    assert abandoned.parse_marker((json.dumps(record, indent=2) + "\n").encode()) is None
    del record["process_group"]
    assert abandoned.parse_marker((json.dumps(record, indent=2) + "\n").encode()) is None


OWNER_BORN = 100
SHELL, NEXT, UV, WORKER = (Process(5, 1, 90), Process(8, 5, 130), Process(7, 1, 110), Process(9, 7, 120))
"""The script that ran hz in group 5, its next command, and uv with a process of its own, after hz (pid 6) is gone."""


@pytest.mark.parametrize(
    ("found", "expected"),
    [
        ([], False),
        ([SHELL], False),
        ([SHELL, NEXT], False),
        ([SHELL, NEXT, UV], True),
        ([WORKER, UV], True),
        ([WORKER], True),
        ([Process(5, 1, 105), UV], False),  # the group is a later one
        (None, True),  # nobody can say
    ],
)
def test_where_the_system_does_not_say_who_started_a_process(found, expected):
    left = left_by(OWNER_BORN, 5, lambda _group: found)
    assert (left is None or bool(left)) is expected


@pytest.mark.parametrize(
    ("found", "expected"),
    [
        ([UV._replace(origin=OWNER_BORN)], True),
        ([UV._replace(origin=OWNER_BORN), WORKER._replace(origin=UV.born)], True),
        ([SHELL._replace(origin=2), NEXT._replace(origin=SHELL.born)], False),
        ([UV._replace(origin=99)], False),  # born later and an orphan as well, but somebody else's
    ],
)
def test_where_it_does_only_what_hz_started_counts(found, expected):
    assert bool(left_by(OWNER_BORN, 5, lambda _group: found)) is expected
