"""The real xdist lifecycle returns worker CPU timing and preserves failing exit status."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("session_timeout", [False, True])
@pytest.mark.parametrize("unchanged_cpu", [False, True])
def test_xdist_timing_is_emitted_for_a_failed_session_without_replacing_its_result(
    tmp_path, session_timeout, unchanged_cpu
):
    tests = tmp_path / "tests"
    tests.mkdir()
    for harness in ("conftest.py", "_e2e_schedule.py", "integration_lanes.py"):  # the root conftest loads both helpers
        shutil.copyfile(Path(__file__).resolve().parents[1] / harness, tests / harness)
    if unchanged_cpu:
        # A short test can finish within one OS accounting tick; keep the actual session clock and timeout.
        with (tests / "conftest.py").open("a") as plugin:
            plugin.write(
                "\nfrom types import SimpleNamespace\n"
                "def pytest_sessionstart(session):\n"
                "    global os\n"
                "    cpu = SimpleNamespace(user=0.49, system=0.11, children_user=0.49, children_system=0.11)\n"
                "    os = SimpleNamespace(environ=os.environ, times=lambda: cpu)\n"
                "    session.config.pluginmanager.get_plugin('heinzel-integration-session-timing')._cpu = cpu\n"
            )
    (tmp_path / "pytest.ini").write_text("[pytest]\nmarkers =\n    integration: integration\n")
    (tests / "test_probe.py").write_text(
        "import pytest\npytestmark = pytest.mark.integration\n"
        "def test_pass():\n    assert True\n"
        "def test_fail():\n    assert False\n"
    )
    command = [sys.executable, "-m", "pytest", "-m", "(integration) and not perf", "-n", "1", "-q", "-x"]
    if session_timeout:
        command.append("--session-timeout=0.000001")  # Expired before the first test; no sleep or timing assertion.
    result = subprocess.run(
        command,
        cwd=tmp_path,
        # A lane of CI, where the cap never moves: a busy runner once gave this session the room of a person's machine.
        env={"HOME": str(tmp_path), "PATH": os.defpath, "LANG": "C", "PYTHONDONTWRITEBYTECODE": "1", "CI": "true"},
        capture_output=True,
        text=True,
        timeout=process_hang(),
        check=False,
    )
    assert result.returncode == 2, result.stdout + result.stderr  # xdist reports fail-fast as Interrupted.
    assert "INTEGRATION collected worker=gw0 tests=2 controller_seconds=" in result.stdout
    completed = 1 if session_timeout else 2
    assert re.search(
        rf"INTEGRATION worker=gw0 completed={completed} wall_seconds=[0-9.]+ cpu_seconds=[0-9.]+ "
        r"child_cpu_seconds=[0-9.]+ phase_seconds=[0-9.]+",
        result.stdout,
    ), result.stdout
    assert "INTEGRATION session exit=2 wall_seconds=" in result.stdout
    assert ("session-timeout: 1e-06 sec exceeded" if session_timeout else "1 failed, 1 passed") in result.stdout


def test_what_a_worker_measured_is_saved_before_the_session_ends_not_at_its_exit(tmp_path):
    """pytest-xdist kills a worker that needs over 10 s to exit; its lines were lost with every test green."""
    tests = tmp_path / "tests"
    tests.mkdir()
    for harness in ("conftest.py", "_e2e_schedule.py", "integration_lanes.py"):
        shutil.copyfile(Path(__file__).resolve().parents[1] / harness, tests / harness)
    with (tests / "conftest.py").open("a") as plugin:  # the worker goes at its exit, before coverage's own exit hook
        plugin.write(
            "\nimport atexit\ndef pytest_sessionstart(session):\n"
            "    if hasattr(session.config, 'workerinput'):\n        atexit.register(os._exit, 0)\n"
        )
    (tmp_path / "pytest.ini").write_text("[pytest]\nmarkers =\n    integration: integration\n")
    (tmp_path / ".coveragerc").write_text("[run]\nsource = .\nbranch = true\nparallel = true\npatch = subprocess\n")
    (tests / "test_probe.py").write_text(
        "import pytest\npytestmark = pytest.mark.integration\ndef test_pass():\n    ran_in_the_worker = True\n"
    )

    def run(*arguments):
        return subprocess.run(
            [sys.executable, "-m", "coverage", *arguments],
            cwd=tmp_path,
            env={"HOME": str(tmp_path), "PATH": os.defpath, "LANG": "C", "PYTHONDONTWRITEBYTECODE": "1", "CI": "true"},
            capture_output=True,
            text=True,
            timeout=process_hang(),
            check=False,
        )

    session = run("run", "-m", "pytest", "-m", "(integration) and not perf", "-n", "1", "-q")
    assert session.returncode == 0, session.stdout + session.stderr
    combined = run("combine")
    assert combined.returncode == 0, combined.stdout + combined.stderr
    report = run("report", "--include=tests/test_probe.py", "--fail-under=100")
    assert report.returncode == 0, report.stdout + report.stderr
