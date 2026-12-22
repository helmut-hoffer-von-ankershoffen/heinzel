"""The limits of a unit test (`heinzel.testing._limits`), in a real pytest run with an xdist worker and short limits."""

import os
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.integration

CONFTEST = """
import heinzel.testing

heinzel.testing.TIMEOUTS["unit"] = 0.5
heinzel.testing.UNIT_HANG = 4
"""

PROBES = """
import os
import signal
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.unit
BURN = "import time\\nwhile time.process_time() < 0.9: pass"
runs = []


def first_run(name):
    runs.append(name)
    return runs.count(name) == 1


def test_quick():
    pass


def test_burns():
    end = time.process_time() + 0.9
    while time.process_time() < end:
        pass


def test_burns_in_a_child():
    subprocess.run([sys.executable, "-c", BURN], check=True)


@pytest.mark.timeout(3)
def test_burns_within_its_own_limit():
    test_burns()


def test_sleeps():
    time.sleep(1)


def test_machine_stalls():
    if first_run("stall"):
        with subprocess.Popen(["sh", "-c", f"sleep 1; kill -CONT {os.getpid()}"]):
            os.kill(os.getpid(), signal.SIGSTOP)


def test_repeat_fails():
    if first_run("repeat"):
        time.sleep(1)
    else:
        raise ValueError("not twice")


def test_slow_and_wrong():
    time.sleep(1)
    assert first_run("wrong") is None


def test_hangs():
    time.sleep(60)
"""


@pytest.mark.timeout(60)  # about 9 s idle: the probes sleep, burn CPU and hang for their short limits
def test_a_unit_test_is_judged_by_cpu_time_and_a_wait_by_its_repeat(tmp_path):
    levels = "".join(f"    {level}: {level}\n" for level in ("unit", "integration", "e2e"))
    (tmp_path / "pytest.ini").write_text(f"[pytest]\nmarkers =\n{levels}")
    (tmp_path / "conftest.py").write_text(CONFTEST)
    (tmp_path / "probe_test.py").write_text(PROBES)
    command = [sys.executable, "-m", "pytest", "-q", "-n", "1", "-p", "no:cacheprovider", "--junitxml=junit.xml"]
    done = subprocess.run(
        command,
        cwd=tmp_path,
        env={**os.environ, "HZ_TEST_TIMEOUT_SCALE": "1"},
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(50),
    )
    assert done.returncode == 1, done.stdout + done.stderr
    cases = {case.attrib["name"]: case for case in ET.parse(tmp_path / "junit.xml").iter("testcase")}  # noqa: S314 - our own file
    problems = {
        name: " ".join((node.get("message") or "") + (node.text or "") for node in case if node.tag != "properties")
        for name, case in cases.items()
    }
    passed = {"test_quick", "test_burns_within_its_own_limit", "test_machine_stalls", "test_repeat_fails"}
    assert {name for name, problem in problems.items() if not problem} == passed, problems
    assert "Too slow: " in problems["test_burns"]
    assert "Too slow: " in problems["test_burns_in_a_child"]
    assert "Waits too long: " in problems["test_sleeps"]
    assert "assert" in problems["test_slow_and_wrong"]
    assert "Waits too long" not in problems["test_slow_and_wrong"]  # it failed on its own: no repeat
    assert "Timeout (>4.0s)" in problems["test_hangs"]
    assert "time.sleep(60)" in problems["test_hangs"]  # the stack says where

    assert "over the time limit once, by wall time only" in done.stdout
    assert "test_machine_stalls: " in done.stdout
    assert "failed when repeated: " in next(li for li in done.stdout.splitlines() if "test_repeat_fails: " in li)
    assert [node.attrib["name"] for node in cases["test_machine_stalls"].iter("property")] == ["waited"]
