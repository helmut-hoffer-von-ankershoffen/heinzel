"""A test run that ends without a failed test says why, and what ran then: killed, or out of its session time."""

import os
import runpy
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang

pytestmark = pytest.mark.unit

_ROOT = Path(__file__).resolve().parents[2]
_CONFTEST = f"""\
import importlib.util, os
import pytest

spec = importlib.util.spec_from_file_location("running", {str(_ROOT / "tests/_running.py")!r})
ours = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ours)

def pytest_configure(config):
    if path := os.environ.pop("STEPS_RUNNING", ""):
        os.environ["SAID"] = path  # for the tests below, in the workers
        config.pluginmanager.register(ours.Running(path))

@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item):
    yield
    if os.environ["PYTEST_XDIST_WORKER"] == "gw0":  # as the session limit of tests/conftest.py ends it
        item.session.shouldfail = "session-timeout: 660.0 sec exceeded"
"""
_TESTS = """\
import json, os, pathlib, signal, time
import pytest

def _said():
    try:
        return len(json.loads(pathlib.Path(os.environ["SAID"]).read_bytes())["running"])
    except ValueError:
        return 0

# Each waits until the other runs; then one ends as asked, and the other is still at work.
def _both(me, other):
    deadline = time.monotonic() + float(os.environ["STEP_TIMEOUT"]) / 2
    pathlib.Path(me).touch()
    while not pathlib.Path(other).exists() or (_said() < 2 and not pathlib.Path("both").exists()):
        if time.monotonic() >= deadline:
            pytest.fail("the session did not note both tests")
        time.sleep(0.01)
    pathlib.Path("both").touch()

@pytest.mark.parametrize("secret", ["x"])
def test_first(secret, worker_id):
    _both("first", "second")
    END

def test_second(worker_id):
    _both("second", "first")
    END
"""


def _last_line(folder: Path, end: str, verbose: str) -> tuple[int, str]:
    (folder / "conftest.py").write_text(_CONFTEST, encoding="utf-8")
    (folder / "test_two.py").write_text(_TESTS.replace("END", end), encoding="utf-8")
    pytest_run = f"exec {shlex.quote(sys.executable)} -m pytest -q -p xdist -n 2 --rootdir=. test_two.py"
    limit = process_hang() / 2
    result = subprocess.run(
        [sys.executable, str(_ROOT / "scripts/steps.py"), f"tests={pytest_run}"],
        capture_output=True,
        text=True,
        cwd=folder,
        # Let steps.py stop its own process group before the outer deadline, even if a worker hangs.
        env={**os.environ, "VERBOSE": verbose, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "STEP_TIMEOUT": str(limit)},
        timeout=process_hang(),
        check=False,
    )
    return result.returncode, result.stdout.splitlines()[-1]


@pytest.mark.parametrize("verbose", ["", "1"])
def test_a_run_that_was_killed_names_the_tests_that_ran(tmp_path, verbose):
    """30 December 2026: a test sent SIGKILL to process 0, its own group, and the log only said `Error 247`."""
    code, line = _last_line(tmp_path, "os.kill(0, signal.SIGKILL) if worker_id == 'gw0' else time.sleep(60)", verbose)
    assert code
    assert line.startswith("  tests ended: killed by SIGKILL; 0 of 2 tests had run; running: ")
    assert sorted(line.rpartition("running: ")[2].split(", ")) == [
        "test_two.py::test_first",
        "test_two.py::test_second",
    ]


def test_a_run_out_of_its_time_names_the_tests_that_still_ran(tmp_path):
    code, line = _last_line(tmp_path, "time.sleep(0 if worker_id == 'gw0' else 3)", "1")
    assert code == 2
    assert line.startswith(
        "  tests ended: session-timeout: 660.0 sec exceeded; 1 of 2 tests had run; running: test_two.py::"
    )


@pytest.mark.parametrize("peer", [False, True])
def test_the_workers_stop_waiting_if_a_worker_or_a_note_is_missing(tmp_path, monkeypatch, peer):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STEP_TIMEOUT", "0")
    note = tmp_path / "running"
    note.touch()
    monkeypatch.setenv("SAID", str(note))
    if peer:
        (tmp_path / "second").touch()
    source = tmp_path / "test_two.py"
    source.write_text(_TESTS, encoding="utf-8")
    both = runpy.run_path(str(source))["_both"]
    with pytest.raises(pytest.fail.Exception, match="the session did not note both tests"):
        both("first", "second")
    assert not (tmp_path / "both").exists()
