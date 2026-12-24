"""No process ends in favour of an hz that doesn't start."""

import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.services.install import _replaced_files, _start_check
from heinzel.testing import scaled

pytestmark = pytest.mark.unit
NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)


@pytest.fixture
def changed(monkeypatch):
    """Another process has just changed the installed files."""
    monkeypatch.setattr(_replaced_files, "_started_with", _replaced_files.Files(None, ("heinzel-0.0.1.dist-info",)))


@pytest.fixture
def new_hz(monkeypatch):
    """What the installed hz does at each start, as a small program; the time each start was given so far."""
    given = []

    def does(*programs):
        left, run = list(programs), subprocess.run

        def start(command, **options):
            given.append(options["timeout"])
            return run([*command[:-1], left.pop(0)], **options)

        monkeypatch.setattr(subprocess, "run", start)
        return given

    monkeypatch.setattr(_start_check, "_limit", _start_check.TIME_LIMIT)
    return does


STARTS = "print('2.0.0')"
ENDS = "raise ModuleNotFoundError('heinzel')"


@pytest.mark.parametrize("program", [ENDS, "", "import sys; print('2.0.0'); sys.exit(1)"])
def test_a_restart_into_an_hz_that_does_not_start_is_refused(changed, new_hz, program):
    new_hz(program, STARTS)  # "" says nothing: a file of it is missing
    with pytest.raises(HeinzelError) as refused:
        _start_check.require()
    assert type(refused.value) is _replaced_files.RestartingError
    _start_check.require()  # once it starts, nothing is in the way


def test_a_tool_without_its_python_does_not_start(changed, monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "executable", str(tmp_path / "gone/python"))
    assert _start_check.look() == (None, True)


@pytest.mark.parametrize(
    "program",
    [
        pytest.param("raise MemoryError", id="no memory"),
        pytest.param("raise OSError(28, 'No space left on device')", id="no room"),
        pytest.param("import os, signal; os.kill(os.getpid(), signal.SIGKILL)", id="stopped by the system"),
    ],
)
def test_an_hz_the_computer_had_no_room_for_is_not_broken(changed, new_hz, program):
    new_hz(program)
    with pytest.raises(_start_check.StillStartingError):
        _start_check.require()


def test_an_hz_that_needs_longer_than_the_first_look_gives_it_is_taken(changed, new_hz, monkeypatch):
    """61 seconds against 60: each look that was too short gives the next one twice the time (B6)."""
    monkeypatch.setattr(_start_check, "_limit", 0.4)
    slow = f"import time; time.sleep(1); {STARTS}"
    given = new_hz(*[slow] * 9)
    for _ in range(8):
        try:
            _start_check.require()
        except _start_check.StillStartingError:
            continue
        break
    else:
        pytest.fail("it was never taken")
    assert given[:2] == [0.4, 0.8]


def test_the_time_a_start_may_take_doubles_up_to_fifteen_minutes(changed, monkeypatch):
    given = []

    def run(command, **options):
        given.append(options["timeout"])
        raise subprocess.TimeoutExpired(command, options["timeout"])

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(_start_check, "_limit", _start_check.TIME_LIMIT)
    assert [_start_check.look() for _ in range(6)] == [_start_check.Start(None)] * 6  # never called broken
    assert given == [60, 120, 240, 480, 900, 900]


def test_a_loop_asks_beside_its_work_and_hears_each_answer_once(changed, new_hz):
    new_hz(ENDS, STARTS)
    beside, heard = _start_check.Beside(), []
    deadline = time.monotonic() + scaled(10)
    while len(heard) < 2 and time.monotonic() < deadline:
        if (start := beside.ask()) is not None:
            heard.append(start)
        time.sleep(scaled(0.01))
    assert heard == [_start_check.Start(None, broken=True), _start_check.Start("2.0.0")]


def test_an_unchanged_hz_is_not_started_to_be_asked(new_hz):
    begun = new_hz()
    _start_check.require()
    _start_check.hold_until_it_starts()
    assert begun == []


def test_files_that_change_again_before_the_restart_are_waited_for(changed, new_hz, monkeypatch):
    begun = new_hz(STARTS, ENDS, ENDS, STARTS)
    waited = []
    monkeypatch.setattr(_start_check, "time", SimpleNamespace(sleep=waited.append))  # not for every other thread
    _start_check.require()
    _start_check.hold_until_it_starts()  # what was asked a moment ago still holds
    assert (len(begun), waited) == (1, [])
    now = _replaced_files.files()._replace(installed=("heinzel-2.0.1.dist-info",))
    monkeypatch.setattr(_replaced_files, "files", lambda: now)
    _start_check.hold_until_it_starts()
    assert (len(begun), len(waited)) == (4, 2)


def test_it_is_asked_every_few_seconds_then_every_minute_and_a_person_hears_after_ten_minutes():
    looks, asked, told = _start_check.Looks(), [], None
    for second in range(12 * 60):
        now = NOW + timedelta(seconds=second)
        if looks.due(now):
            asked.append(second)
            looks.later(now)
            if told is None and looks.overdue(now):
                told = second
    assert asked[:14] == [*range(0, 65, 5), 120]
    assert told == 600


def test_times_a_clock_wrote_that_was_ahead_are_known():
    looks = _start_check.Looks()
    assert not looks.ahead(NOW)
    looks.later(NOW + timedelta(hours=3))
    assert looks.ahead(NOW)
    assert not looks.ahead(NOW + timedelta(hours=3))


def test_the_real_check_loads_this_hz():
    assert _start_check.look().version is not None


def test_an_hz_that_hangs_through_the_longest_looks_does_not_start(changed, new_hz, monkeypatch):
    """It counted as slow for ever: the server never took it and told nobody (S13)."""
    monkeypatch.setattr(_start_check, "LONGEST", 0.2)
    monkeypatch.setattr(_start_check, "_full", (None, 0), raising=False)
    given = new_hz(*["import time; time.sleep(60)"] * 6, ENDS, STARTS)
    monkeypatch.setattr(_start_check, "_limit", 0.1)

    def said():
        with pytest.raises(HeinzelError) as refused:
            _start_check.require()
        return type(refused.value)

    slow, hangs = _start_check.StillStartingError, _replaced_files.RestartingError
    assert [said() for _ in range(4)] == [slow, slow, hangs, hangs]
    assert given == [0.1, 0.2, 0.2, 0.2]
    other = _replaced_files.Files(None, ("heinzel-3.0.0.dist-info",))
    monkeypatch.setattr(_replaced_files, "files", lambda: other)
    assert [said(), said()] == [slow, hangs]  # another installation has its own looks
    monkeypatch.setattr(
        _start_check, "_limit", _start_check.TIME_LIMIT
    )  # what follows ends by itself, on a busy computer too
    assert said() is hangs  # it ended by itself
    _start_check.require()
