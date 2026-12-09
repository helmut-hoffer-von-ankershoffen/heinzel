"""The hosted macOS session budgets and job caps follow the measured p95 in tests/fixtures/ci/macos_sessions.toml.

A budget below the slow runners' normal time turned green code red (macOS-specific tests hit 420 s in 13 of 150 runs,
the web lanes 600 s in 7 of 206) and every such failure was rerun on the scarce hosted macOS runners. A budget far above
it would hide a hang. A cap below setup plus the budget lets the runner cancel the job before pytest reports.
"""

import math
import re
import subprocess
import tomllib
from pathlib import Path

import pytest
import yaml

from heinzel.testing import scaled

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
MEASURED = tomllib.loads((REPO / "tests/fixtures/ci/macos_sessions.toml").read_text(encoding="utf-8"))
JOBS = yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]


def _make(*args: str, stdin: str | None = None) -> str:
    return subprocess.run(
        ["make", "--no-print-directory", *args],
        cwd=REPO,
        input=stdin,
        check=True,
        capture_output=True,
        text=True,
        timeout=scaled(10),
    ).stdout


def _e2e_pytest(host: str) -> str:
    """E2E_PYTEST as the Makefile sets it on HOST (make 3.81 has no --eval, so the print rule comes on stdin)."""
    rule = "print-e2e-pytest:\n\t@printf '%s\\n' '$(E2E_PYTEST)'\n"
    return _make("-f", "Makefile", "-f", "-", "print-e2e-pytest", f"E2E_HOST_OS={host}", stdin=rule)


def _e2e_step_timeout(host: str, suite: str) -> int:
    """STEP_TIMEOUT that scripts/steps.py sees when CI's e2e job runs `make test-e2e SUITE=...` on HOST."""
    [step] = [run for run in JOBS["e2e"]["steps"] if run.get("run", "").startswith("make test-e2e ")]
    assert step["run"] == "make test-e2e SUITE=${{ matrix.suite }}"  # the path main and the candidate both run
    env = {key: str(value) for key, value in step.get("env", {}).items()}
    out = _make(
        "-o",
        "e2e-prepare",
        "test-e2e",
        f"SUITE={suite}",
        f"E2E_HOST_OS={host}",
        "STEPS=@printenv STEP_TIMEOUT; :",
    )
    assert "STEP_TIMEOUT" not in env or int(env["STEP_TIMEOUT"]) >= int(out.split()[-1]), env
    return int(out.split()[-1])


def _budgets(target: str, levels: str | None) -> list[int]:
    """The --session-timeout values the target runs on a macOS host, in session order."""
    if target == "test-e2e":
        text = _e2e_pytest("Darwin")
        return [int(value) for value in re.findall(r"--session-timeout=(\d+)", text)]
    extra = [f"TEST_LEVELS={levels}", "PARALLEL_HOST_OS=Darwin"] if levels else []
    if levels == "integration":
        extra.append("INTEGRATION_SESSIONS=1 2")
    return [int(value) for value in re.findall(r"--session-timeout=(\d+)", _make("-n", target, *extra))]


def _cap(job: dict, levels: str | None) -> int:
    """timeout-minutes of a macOS cell of JOB, evaluating the plain expression forms ci.yml uses there."""
    value = job["timeout-minutes"]
    if isinstance(value, int):
        return value
    text = re.fullmatch(r"\$\{\{ (.*) \}\}", value)
    assert text, value
    expression = text[1].replace("contains(matrix.os, 'macos')", "True")
    expression = expression.replace("matrix.levels", repr(levels or ""))
    expression = expression.replace("&&", " and ").replace("||", " or ")
    assert re.fullmatch(r"[\w\s()'=!]+", expression), expression
    return int(eval(expression))  # noqa: S307 - the repository's own workflow expression  # nosec B307


def _round_up(seconds: float) -> int:
    return math.ceil(seconds / 30) * 30


@pytest.mark.parametrize("name", sorted(MEASURED["job"]))
def test_macos_session_budgets_follow_the_measured_p95(name):
    job = MEASURED["job"][name]
    sessions = job["sessions"]
    budgets = _budgets(sessions[0]["target"], job.get("levels"))
    if sessions[0]["target"] == "test-e2e":
        budgets = budgets * len(sessions)  # the README check and the lane session share E2E_PYTEST
    assert len(budgets) == len(sessions), budgets
    for session, budget in zip(sessions, budgets, strict=True):
        p95 = session["p95"]
        assert budget >= _round_up(MEASURED["margin"] * p95), f"{session['name']}: {budget}s leaves no margin"
        if not session.get("shared"):
            assert budget <= MEASURED["hang"] * p95, f"{session['name']}: {budget}s would hide a hang"


@pytest.mark.parametrize("name", sorted(MEASURED["job"]))
def test_macos_job_caps_hold_setup_one_full_budget_and_the_other_sessions(name):
    job = MEASURED["job"][name]
    sessions = job["sessions"]
    budgets = _budgets(sessions[0]["target"], job.get("levels"))
    budget = max(budgets)
    others = sorted(session["p95"] for session in sessions)[:-1]
    need = job["before"] + budget + sum(others) + MEASURED["slack"]
    assert _cap(JOBS[job["workflow_job"]], job.get("levels")) * 60 >= need


def test_no_shared_budget_is_larger_than_the_slowest_lane_needs():
    e2e = [s["p95"] for j in MEASURED["job"].values() for s in j["sessions"] if s["target"] == "test-e2e"]
    assert set(_budgets("test-e2e", None)) == {_round_up(MEASURED["margin"] * max(e2e))}


def test_the_unit_step_deadline_outlasts_its_session_budget():
    plan = _make("-n", "test-parallel", "PARALLEL_HOST_OS=Darwin", "TEST_LEVELS=unit")
    [session] = re.findall(r"--session-timeout=(\d+)", plan)
    [step] = re.findall(r"STEP_TIMEOUT=(\d+)", plan)
    assert int(step) > int(session)


def test_linux_keeps_its_e2e_budget():
    assert "--session-timeout=600 " in _e2e_pytest("Linux")


@pytest.mark.parametrize("suite", ["cli", "supervised", "web-1", "web-2", "web-3", "web-4"])
@pytest.mark.parametrize("host", ["Darwin", "Linux"])
def test_every_e2e_lane_step_deadline_outlasts_its_session_budget(host, suite):
    """The step wrapper's 600 s default killed the 0.9.78 candidate's macOS web-2 lane under its 750 s budget."""
    [session] = {int(value) for value in re.findall(r"--session-timeout=(\d+)", _e2e_pytest(host))}
    assert _e2e_step_timeout(host, suite) >= session + MEASURED["slack"]


@pytest.mark.parametrize("name", sorted(name for name in MEASURED["job"] if name.startswith("End-to-end ")))
def test_macos_e2e_job_caps_hold_setup_the_step_deadline_and_the_other_sessions(name):
    job = MEASURED["job"][name]
    suite = name.split()[1]
    others = sorted(session["p95"] for session in job["sessions"])[:-1]
    need = job["before"] + _e2e_step_timeout("Darwin", suite) + sum(others)
    assert _cap(JOBS["e2e"], None) * 60 >= need
