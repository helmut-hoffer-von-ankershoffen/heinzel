"""The hosted macOS session budgets and job caps follow the measured p95 in tests/fixtures/ci/macos_sessions.toml.

A budget below the slow runners' normal time turned green code red (macOS-specific tests hit 420 s in 13 of 150 runs,
the web lanes 600 s in 7 of 206) and every such failure was rerun on the scarce hosted macOS runners. A budget far above
it would hide a hang. A cap below setup plus the budget lets the runner cancel the job before pytest reports.
"""

import math
import re
import tomllib
from pathlib import Path

import pytest
import yaml

from tests import integration_lanes
from tests._make import printed

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
MEASURED = tomllib.loads((REPO / "tests/fixtures/ci/macos_sessions.toml").read_text(encoding="utf-8"))
JOBS = yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]


def _e2e_pytest(host: str) -> str:
    """E2E_PYTEST as the Makefile sets it on HOST (make 3.81 has no --eval, so the print rule comes on stdin)."""
    rule = "print-e2e-pytest:\n\t@printf '%s\\n' '$(E2E_PYTEST)'\n"
    return printed("-f", "Makefile", "-f", "-", "print-e2e-pytest", f"E2E_HOST_OS={host}", stdin=rule)


def _e2e_step_timeout(host: str, suite: str) -> int:
    """STEP_TIMEOUT that scripts/steps.py sees when CI's e2e jobs run `make test-e2e SUITE=...` on HOST."""
    [step] = [run for run in JOBS["e2e"]["steps"] if run.get("run", "").startswith("make test-e2e ")]
    assert step["run"] == "make test-e2e SUITE=${{ matrix.suite }}"  # the path main and the candidate both run
    env = {key: str(value) for key, value in step.get("env", {}).items()}
    out = printed(
        "-o",
        "e2e-prepare",
        "test-e2e",
        f"SUITE={suite}",
        f"E2E_HOST_OS={host}",
        "STEPS=@printenv STEP_TIMEOUT; :",
    )
    assert "STEP_TIMEOUT" not in env or int(env["STEP_TIMEOUT"]) >= int(out.split()[-1]), env
    return int(out.split()[-1])


def _budgets(target: str, levels: str | None, given: str | None = None) -> list[int]:
    """The --session-timeout values the target runs on a macOS host, in session order."""
    if target == "test-e2e":
        text = _e2e_pytest("Darwin")
        return [int(value) for value in re.findall(r"--session-timeout=(\d+)", text)]
    extra = [f"TEST_LEVELS={levels}", "PARALLEL_HOST_OS=Darwin"] if levels else []
    if given:
        extra.append(given)
    if levels == "integration":
        extra.append("INTEGRATION_SESSIONS=1 2")
    return [int(value) for value in re.findall(r"--session-timeout=(\d+)", printed("-n", target, *extra))]


def _session_budgets(job: dict) -> list[int]:
    """The budget of each measured session of JOB, in the file's order."""
    budgets: list[int] = []
    for session in job["sessions"]:
        found = _budgets(session["target"], session.get("levels"), session.get("given"))
        # Every e2e session, the README check included, shares E2E_PYTEST; an integration session is one of a pair.
        budgets.append(found[0])
    return budgets


# The jobs of a run of the whole suite, and what the macOS tests job runs instead when only its own tests are due.
RUNS = MEASURED["job"] | {f"{name}, alone": job for name, job in MEASURED["alone"].items()}


def _round_up(seconds: float) -> int:
    return math.ceil(seconds / 30) * 30


@pytest.mark.parametrize("name", sorted(RUNS))
def test_macos_session_budgets_follow_the_measured_p95(name):
    job = RUNS[name]
    for session, budget in zip(job["sessions"], _session_budgets(job), strict=True):
        p95 = session["p95"]
        assert budget >= _round_up(MEASURED["margin"] * p95), f"{session['name']}: {budget}s leaves no margin"
        if not session.get("shared"):
            assert budget <= MEASURED["hang"] * p95, f"{session['name']}: {budget}s would hide a hang"


def test_every_integration_session_leaves_a_fifth_of_its_time_free_on_the_slowest_mac():
    """On 29 December 2026 one of five was cut off at 420 s with 1,405 of its 1,571 tests run, every one green."""
    costs = integration_lanes.read_costs()["macos"]
    count = integration_lanes.MAC_INTEGRATION_LANES
    placed = integration_lanes.sessions(integration_lanes.integration_files(), costs, count)
    [budget] = set(_budgets("test-parallel", "integration"))
    p95 = {s["name"]: s["p95"] for job in MEASURED["job"].values() for s in job["sessions"]}
    for lane, cost in integration_lanes.loads(placed, costs).items():
        estimate = cost / MEASURED["workers"] + MEASURED["overhead"]
        assert estimate <= MEASURED["share"] * budget, f"integration-{lane}: {estimate:.0f} s of {budget} s; add a lane"
        assert estimate <= p95[f"integration-{lane}"], f"integration-{lane} takes {estimate:.0f} s: correct its p95"


@pytest.mark.parametrize("name", sorted(RUNS))
def test_macos_job_caps_hold_setup_one_full_budget_and_the_other_sessions(name):
    job = RUNS[name]
    budget = max(_session_budgets(job))
    others = sorted(session["p95"] for session in job["sessions"])[:-1]
    need = job["before"] + budget + sum(others) + MEASURED["slack"]
    assert JOBS[job["workflow_job"]]["timeout-minutes"] * 60 >= need


def test_no_shared_budget_is_larger_than_the_slowest_lane_needs():
    e2e = [s["p95"] for j in MEASURED["job"].values() for s in j["sessions"] if s["target"] == "test-e2e"]
    assert set(_budgets("test-e2e", None)) == {_round_up(MEASURED["margin"] * max(e2e))}


@pytest.mark.parametrize("level", ["unit", "unit-1", "unit-2", "unit-3", "unit-4"])
def test_the_unit_step_deadline_outlasts_its_session_budget(level):
    plan = printed("-n", "test-parallel", "PARALLEL_HOST_OS=Darwin", f"TEST_LEVELS={level}", "UNIT_SHARDS=4")
    [session] = re.findall(r"--session-timeout=(\d+)", plan)
    [step] = re.findall(r"STEP_TIMEOUT=(\d+)", plan)
    assert int(step) > int(session)


def test_linux_keeps_its_e2e_budget():
    assert "--session-timeout=600 " in _e2e_pytest("Linux")


@pytest.mark.parametrize(
    "suite", ["cli", "supervised", "web-1", "web-2", "web-3", "web-4", "web-5", "web-6", "web-7", "web-8", "web-9"]
)
@pytest.mark.parametrize("host", ["Darwin", "Linux"])
def test_every_e2e_lane_step_deadline_outlasts_its_session_budget(host, suite):
    """The step wrapper's 600 s default killed the 0.9.78 candidate's macOS web-2 lane under its 750 s budget."""
    [session] = {int(value) for value in re.findall(r"--session-timeout=(\d+)", _e2e_pytest(host))}
    assert _e2e_step_timeout(host, suite) >= session + MEASURED["slack"]


@pytest.mark.parametrize("name", ["macOS web end-to-end", "macOS apps and CLI end-to-end"])
def test_macos_e2e_job_caps_hold_setup_the_step_deadline_and_the_other_sessions(name):
    job = MEASURED["job"][name]
    others = sorted(session["p95"] for session in job["sessions"])[:-1]
    need = job["before"] + _e2e_step_timeout("Darwin", "web-1") + sum(others)
    assert JOBS[job["workflow_job"]]["timeout-minutes"] * 60 >= need
