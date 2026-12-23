"""`STEPS_KEEP_GOING` lets the pre-push hook report every failing step in one pass."""

import os
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = pytest.mark.unit

_RUNNER = Path(__file__).resolve().parents[2] / "scripts" / "steps.py"


def _run(keep_going: str) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if key != "VERBOSE"}  # CI sets VERBOSE=1
    env["STEPS_KEEP_GOING"] = keep_going
    return subprocess.run(
        [sys.executable, str(_RUNNER), "a=exit 3", "&b=sleep 1", "&c=exit 4", "d=true"],
        capture_output=True,
        text=True,
        env=env,
        timeout=scaled(30),
        check=False,
    )


def test_by_default_the_first_failure_cancels_the_rest():
    result = _run("")
    assert result.returncode == 3
    assert "(cancelled)" in result.stdout
    assert "- d cancelled" in result.stdout


def test_keep_going_runs_every_step_and_reports_each_failure():
    result = _run("1")
    assert result.returncode == 3  # the first failure's code
    assert "✗ a" in result.stdout
    assert "✗ c" in result.stdout
    assert "✓ b" in result.stdout
    assert "cancelled" not in result.stdout
    assert "✓ d" in result.stdout


@pytest.mark.parametrize(
    ("command", "step_timeout", "cap"),
    [
        (": --session-timeout=1; sleep 0.9", "600", "1s"),  # pytest's own session cap is the nearer one
        ("sleep 0.1", "600", None),
    ],
)
def test_a_streamed_step_reports_its_duration_and_warns_near_its_cap(command, step_timeout, cap):
    env = {**os.environ, "VERBOSE": "1", "STEP_TIMEOUT": step_timeout, "GITHUB_ACTIONS": "false"}
    result = subprocess.run(
        [sys.executable, str(_RUNNER), f"half={command}"],
        capture_output=True,
        text=True,
        env=env,
        timeout=process_hang(),
        check=False,
    )
    assert result.returncode == 0
    assert "✓ half " in result.stdout
    assert ("WARNING: half took" in result.stdout) is (cap is not None)
    assert cap is None or f"over 85% of its {cap} cap" in result.stdout


@pytest.mark.parametrize(("seconds", "warned"), [(1.88, True), (1.86, False)])
def test_a_step_near_step_timeout_is_warned_about(monkeypatch, capsys, seconds, warned):
    """How long the step took is given here: a real `sleep 2` under a cap of 2.2 s ran out of time on a busy machine."""
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    steps = runpy.run_path(str(_RUNNER), run_name="steps_under_test")
    step = steps["Step"]("half", "true", process=object(), seconds=seconds, code=0)
    assert steps["report_finished"]([step], 0, 2.2) == 1  # it hands the step limit on
    step.output.close()
    assert ("WARNING: half took 2s, over 85% of its 2s cap" in capsys.readouterr().out) is warned
