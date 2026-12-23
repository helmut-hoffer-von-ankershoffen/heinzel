"""The limits of a unit and an integration test (`heinzel.testing._limits`), in a real pytest run.

It has xdist workers and short limits.
"""

import os
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

from heinzel.testing import CATEGORIES, process_hang, scaled

pytestmark = pytest.mark.integration
MAIN = "refs/remotes/origin/main"

CONFTEST = '''
import heinzel.testing
import network
import pytest

heinzel.testing.TIMEOUTS["unit"] = heinzel.testing.TIMEOUTS["integration"] = 1
heinzel.testing.UNIT_HANG = 5
heinzel.testing._limits._busy = lambda: ""  # the machine that runs this may be busy


@pytest.fixture(autouse=True)
def guard(monkeypatch):
    """Like the guards of tests/conftest.py: patched for each run of a test, and undone after it."""
    monkeypatch.setattr(network, "reach", lambda: "guarded")
'''

FILES = {
    "pytest.ini": "[pytest]\nmarkers =\n    unit: unit\n    integration: integration\n    e2e: e2e\n",
    "conftest.py": CONFTEST,
    "network.py": "def reach():\n    return 'the real network'\n",
    "common.py": """
import time

runs = []


def first_run(name):
    runs.append(name)
    return runs.count(name) == 1


def burn():
    end = time.process_time() + 1.5
    while time.process_time() < end:
        pass
""",
    "burns_test.py": """
import subprocess
import sys

import pytest
from common import burn, first_run

pytestmark = pytest.mark.unit


CHILD = [sys.executable, "-c", "import common; common.burn()"]
leftovers = []


def test_quick():
    pass


def test_burns():
    burn()


def test_burns_in_a_child():
    subprocess.run(CHILD, check=True)


@pytest.mark.timeout(5)
def test_burns_within_its_own_limit():
    burn()


def test_leaves_a_child():
    leftovers.append(subprocess.Popen(CHILD))


def test_burns_beside_a_leftover_child():
    burn()


def test_innocent_of_the_child():
    if leftovers:
        leftovers.pop().wait()
""",
    "waits_test.py": """
import os
import signal
import subprocess
import time

import network
import pytest
from common import first_run

pytestmark = pytest.mark.unit


@pytest.fixture
def connection():
    state = {"open": True}
    yield state
    state["open"] = False


def test_sleeps():
    time.sleep(1.4)


def test_sleeps_with_a_fixture(connection):
    assert connection["open"]
    time.sleep(1.4)


def test_guarded_when_repeated(connection):
    assert connection["open"]
    assert network.reach() == "guarded"
    if first_run("guard"):
        time.sleep(1.4)


def test_machine_stalls():
    if first_run("stall"):
        with subprocess.Popen(["sh", "-c", f"sleep 1.4; kill -CONT {os.getpid()}"]):
            os.kill(os.getpid(), signal.SIGSTOP)


def test_repeat_fails():
    if first_run("repeat"):
        time.sleep(1.4)
    else:
        raise ValueError("not twice")


def test_slow_and_wrong():
    time.sleep(1.4)
    assert first_run("wrong") is None
""",
    "processes_test.py": """
import os
import signal
import subprocess
import sys
import time

import pytest
from common import first_run

pytestmark = pytest.mark.integration
WORK = "import time; end = time.process_time() + {}; [None for _ in iter(lambda: time.process_time() < end, False)]"


def child(seconds):
    return subprocess.Popen([sys.executable, "-c", WORK.format(seconds)])


def test_a_slow_process():
    assert child(1.5).wait() == 0


def test_a_process_on_a_stalled_machine():
    process = child(0.2)
    if first_run("process stall"):
        os.kill(process.pid, signal.SIGSTOP)
        time.sleep(1.2)
        os.kill(process.pid, signal.SIGCONT)
    assert process.wait() == 0


def test_a_process_that_sleeps():
    subprocess.run(["sleep", "1.4"], check=True)
""",
    "hangs_test.py": """
import time

import pytest
from common import first_run

pytestmark = pytest.mark.unit


@pytest.mark.timeout(2)
def test_repeat_hangs():
    time.sleep(2.4 if first_run("hang") else 60)


def test_hangs():
    time.sleep(60)
""",
}


@pytest.mark.timeout(120)  # about 15 s idle: the probes sleep, burn CPU and hang for their short limits
def test_a_unit_test_is_judged_by_cpu_time_and_a_wait_by_its_repeat(tmp_path):
    for name, text in FILES.items():
        (tmp_path / name).write_text(text)
    options = ["-q", "-n", "3", "--dist=loadfile", "-p", "no:cacheprovider", "--junitxml=junit.xml"]
    done = subprocess.run(
        [sys.executable, "-m", "pytest", *options],
        cwd=tmp_path,
        env={**os.environ, "HZ_TEST_TIMEOUT_SCALE": "1"},
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(110),
    )
    assert done.returncode == 1, done.stdout + done.stderr
    junit = ET.parse(tmp_path / "junit.xml")  # noqa: S314 - written by the run above
    cases = {case.attrib["name"]: case for case in junit.iter("testcase")}
    problems = {
        name: " ".join((node.get("message") or "") + (node.text or "") for node in case if node.tag != "properties")
        for name, case in cases.items()
    }
    once = {"test_machine_stalls", "test_repeat_fails", "test_guarded_when_repeated", "test_innocent_of_the_child"}
    once |= {"test_a_process_on_a_stalled_machine"}
    passed = {"test_quick", "test_burns_within_its_own_limit", "test_leaves_a_child"} | once
    assert {name for name, problem in problems.items() if not problem} == passed, problems
    assert "Too slow: " in problems["test_burns"]
    assert "Too slow: " in problems["test_burns_in_a_child"]
    assert "Too slow: " in problems["test_burns_beside_a_leftover_child"]
    assert "Too slow: " in problems["test_a_slow_process"]
    for name in ("sleeps", "sleeps_with_a_fixture", "repeat_hangs", "a_process_that_sleeps"):
        assert "Waits too long: " in problems[f"test_{name}"], name
    assert ", and 5." in problems["test_repeat_hangs"]  # its own full limit, not the rest of the first run's
    assert "assert" in problems["test_slow_and_wrong"]
    assert "Waits too long" not in problems["test_slow_and_wrong"]  # it failed on its own: no repeat
    assert "Timeout (>5.0s)" in problems["test_hangs"]
    assert "time.sleep(60)" in problems["test_hangs"]  # the stack says where

    notes = {name: [node.attrib["value"] for node in case.iter("property")] for name, case in cases.items()}
    assert {name for name, note in notes.items() if note} >= once
    assert {name for name in once if "failed when repeated: " in notes[name][0]} == {"test_repeat_fails"}
    assert "over the time limit once" in done.stdout
    assert all(f"{name}: {notes[name][0]}" in done.stdout for name in once)


CLOSE_CONFTEST = """
import heinzel.testing

heinzel.testing.TIMEOUTS["unit"] = 1
# A busy machine takes far longer than the CPU time; the wall-time rule has its own test above.
heinzel.testing._limits._Clock.wall = property(lambda clock: clock.cpu)
heinzel.testing._limits._here = lambda share: share  # as on a Mac
"""

CLOSE_PROBE = """
import time

import pytest

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("seconds", [0.33, 0.6])
def test_{name}(seconds):
    end = time.process_time() + seconds
    while time.process_time() < end:
        pass


def test_{name}_and_cheap():
    pass
"""


def test_a_new_test_close_to_its_limit_fails_and_one_from_main_is_named(tmp_path):
    levels = "".join(f"    {level}: {level}\n" for level in CATEGORIES)
    (tmp_path / "pytest.ini").write_text(f"[pytest]\nhz_cheap_tests = true\nmarkers =\n{levels}")
    (tmp_path / "conftest.py").write_text(CLOSE_CONFTEST)
    (tmp_path / "known_test.py").write_text(CLOSE_PROBE.format(name="known"))
    git = ["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=/dev/null"]
    for step in (["init", "-q"], ["add", "."], ["commit", "-qm", "main"], ["update-ref", MAIN, "HEAD"]):
        subprocess.run([*git, *step], cwd=tmp_path, check=True, timeout=process_hang())
    # The test from main moves to another file that also gets a comment: it stays the test from main.
    (tmp_path / "known_test.py").rename(tmp_path / "moved_test.py")
    (tmp_path / "moved_test.py").write_text("# Moved.\n" + CLOSE_PROBE.format(name="known"))
    (tmp_path / "new_test.py").write_text(CLOSE_PROBE.format(name="new"))
    own = {name: value for name, value in os.environ.items() if name != "CI" and not name.startswith("COVERAGE")}
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-n", "0", "-p", "no:cacheprovider", "-p", "no:hypothesispytest"],
        cwd=tmp_path,
        env={**own, "HZ_TEST_TIMEOUT_SCALE": "1"},
        capture_output=True,
        text=True,
        check=False,
        timeout=process_hang(),
    )
    assert "6 passed, 1 error" in done.stdout, done.stdout + done.stderr
    failed, _, named = done.stdout.partition("above 30% of their CPU limit")
    assert "ERROR at teardown of test_new[0.6] " in failed
    assert "Too close to its limit: 0." in failed
    assert {"moved_test.py::test_known[0.33]", "moved_test.py::test_known[0.6]", "new_test.py::test_new[0.33]"} == {
        line.partition(": ")[0] for line in named.splitlines() if " of its limit of 1 s" in line
    }
