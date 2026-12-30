"""A test run that ends without a failed test says why, and what ran then: killed, or out of its session time."""

import os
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
    pathlib.Path(me).touch()
    while not pathlib.Path(other).exists():
        time.sleep(0.01)
    while _said() < 2 and not pathlib.Path("both").exists():  # the workers are ahead of the session that notes them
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
    result = subprocess.run(
        [sys.executable, str(_ROOT / "scripts/steps.py"), f"tests={pytest_run}"],
        capture_output=True,
        text=True,
        cwd=folder,
        env={**os.environ, "VERBOSE": verbose, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},  # xdist is all it needs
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
