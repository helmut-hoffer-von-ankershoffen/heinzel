"""The Mac end-to-end sessions run as three jobs side by side, and every one of them still gates the run.

One after another on two VMs they were the tail of every release candidate (candidate CI of v0.9.90: 20.8 minutes in
one job, of 23.7). Split, none may become optional, start later than the others or collect the sessions again.
"""

import json
import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
JOBS = yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]
E2E_JOBS = ("macos-web", "macos-supervised", "macos-apps")
SUITE = re.compile(r"make test-e2e SUITE=(\S+)")


def _suites(job: str) -> list[str]:
    return [m.group(1) for step in JOBS[job]["steps"] if (m := SUITE.fullmatch(step.get("run", "")))]


def test_every_e2e_suite_runs_exactly_once_on_the_mac():
    ran = [suite for job in E2E_JOBS for suite in _suites(job)]
    assert sorted(ran) == sorted(JOBS["e2e"]["strategy"]["matrix"]["suite"])  # the Linux matrix names the suites
    assert not [job for job in JOBS if job not in E2E_JOBS and job != "e2e" and "test-e2e SUITE=" in str(JOBS[job])]


def test_no_mac_job_collects_the_sessions_again():
    assert {job: _suites(job) for job in E2E_JOBS} == {
        "macos-web": ["web-1", "web-3", "web-5", "web-6", "web-8"],
        "macos-supervised": ["supervised", "web-2", "web-4", "web-7", "web-9"],
        "macos-apps": ["cli"],  # first, in the untouched environment, then the app builds
    }
    first = next(step for step in JOBS["macos-apps"]["steps"] if step.get("run", "").startswith("make "))
    assert first["run"] == "make test-e2e SUITE=cli"


@pytest.mark.parametrize("job", E2E_JOBS)
def test_each_job_starts_with_the_others_and_blocks_the_run(job):
    spec = JOBS[job]
    assert spec["needs"] == "changes"  # none waits for another Mac job
    assert "continue-on-error" not in spec
    assert job in JOBS["ci-ok"]["needs"]
    for step in spec["steps"]:
        if SUITE.fullmatch(step.get("run", "")):
            assert "continue-on-error" not in step
            assert "env.MAC_E2E == 'true'" in step["if"]
            assert "!cancelled()" in step["if"]  # a failed session does not hide the next one


def test_the_new_job_runs_exactly_when_the_web_job_runs():
    web, new = JOBS["macos-web"], JOBS["macos-supervised"]
    assert new["if"] == web["if"]
    assert new["runs-on"] == web["runs-on"]  # the same trust rule: fork pull requests stay off the VMs
    assert new["env"] == web["env"]
    assert new["permissions"] == web["permissions"] == {"actions": "read", "contents": "read"}
    setup = [step.get("name") or step.get("uses") for step in web["steps"][:6]]
    assert [step.get("name") or step.get("uses") for step in new["steps"][:6]] == setup
    assert "steps.browsers.outcome == 'success'" in new["steps"][6]["if"]


def test_ci_ok_requires_the_new_job_wherever_it_requires_the_web_job():
    [complete] = [s for s in JOBS["ci-ok"]["steps"] if s.get("name") == "Require the complete direct CI workload"]
    lists = re.findall(r"required=\(([^)]*)\)", complete["run"])
    with_web = [names.split() for names in lists if "macos-web" in names.split()]
    assert len(with_web) == 2  # the full workload and the macOS main lane
    assert all("macos-supervised" in names for names in with_web)
    assert "drop macos-web macos-supervised #" in complete["run"]  # an ordinary pull request runs neither
    assert complete["run"].count("drop macos-web") == 1


def test_the_release_policies_require_the_new_job_and_its_sessions():
    name = JOBS["macos-supervised"]["name"]
    release = json.loads((REPO / "scripts/release_policy.json").read_text(encoding="utf-8"))
    assert all(name in jobs["success"] for jobs in release["expected_jobs"].values())
    schedule = json.loads((REPO / "scripts/main_schedule_policy.json").read_text(encoding="utf-8"))
    assert schedule["job_ids"][name] == "macos-supervised"
    assert [s for s in schedule["required_jobs"][name] if s.startswith("Run make test-e2e")] == [
        f"Run make test-e2e SUITE={suite}" for suite in ("supervised", "web-2", "web-4", "web-7", "web-9")
    ]
