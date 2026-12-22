"""No process ends in favour of an hz that doesn't start."""

import subprocess
from datetime import UTC, datetime, timedelta

import pytest

from heinzel import HeinzelError
from heinzel.services.install import _replaced_files, _start_check

pytestmark = pytest.mark.unit
NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)


@pytest.fixture
def changed(monkeypatch):
    """Another process has just changed the installed files."""
    monkeypatch.setattr(_replaced_files, "_started_with", _replaced_files.Files(None, ("heinzel-0.0.1.dist-info",)))


def answers(monkeypatch, *outcomes):
    """What the installed hz does at each start; the starts so far."""
    left, begun = list(outcomes), []

    def run(command, **_options):
        begun.append(command)
        outcome = left.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        code, out = outcome
        return subprocess.CompletedProcess(command, code, out, "No module named heinzel\n" if code else "")

    monkeypatch.setattr(subprocess, "run", run)
    return begun


@pytest.mark.parametrize(
    "outcome",
    [
        pytest.param((1, ""), id="the package is not there yet"),
        pytest.param((0, ""), id="a file of it is missing"),
        pytest.param(FileNotFoundError("python"), id="its Python is gone"),
        pytest.param(subprocess.TimeoutExpired("python", 60), id="it hangs"),
    ],
)
def test_a_restart_into_an_hz_that_does_not_start_is_refused(changed, monkeypatch, outcome):
    answers(monkeypatch, outcome, (0, "2.0.0\n"))
    with pytest.raises(HeinzelError):
        _start_check.require()
    _start_check.require()  # once it starts, nothing is in the way


def test_an_unchanged_hz_is_not_started_to_be_asked(monkeypatch):
    begun = answers(monkeypatch)
    _start_check.require()
    _start_check.hold_until_it_starts()
    assert begun == []


def test_files_that_change_again_before_the_restart_are_waited_for(changed, monkeypatch):
    begun = answers(monkeypatch, (0, "2.0.0\n"), (1, ""), (1, ""), (0, "2.0.1\n"))
    waited = []
    monkeypatch.setattr(_start_check.time, "sleep", waited.append)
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


def test_the_real_check_loads_this_hz():
    assert _start_check.starts() is not None
