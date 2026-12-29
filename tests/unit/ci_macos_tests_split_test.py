"""The Mac's unit, integration and macOS-only tests run in three jobs side by side; each session once, each required.

In one job they were the tail of every merge and every release candidate (24 December 2026: 23 minutes, the next longest
job 12). The unit tests then outgrew their one session on the slowest Mac (27 December), and all but the first
quarter got their own job. Split, no session may run twice, get lost or become optional.
"""

import json
import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest
import yaml

from heinzel.testing import scaled
from tests import integration_lanes
from tests._make import printed

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
JOBS = yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]
OLD, NEW, SECOND = "macos-tests", "macos-units", "macos-units-second"
SELECTED = "Selected unit and integration tests (focused pull request run)"
ALL_LANES = list(range(1, integration_lanes.MAC_INTEGRATION_LANES + 1))
COMPLETE = "Require the complete direct CI workload"
ANY_FAILED = "Fail if any required job failed, naming each with its verdict"


def _sessions(job: str) -> list[str]:
    """What the job's `make test-parallel` steps really start: each pytest command, by its level and lane."""
    found = []
    for step in JOBS[job]["steps"]:
        if step.get("run") != "make test-parallel":
            continue
        given = [f"{k}={v}" for k, v in step["env"].items() if k.startswith(("TEST_", "INTEGRATION_", "UNIT_"))]
        for command in re.findall(r"uv run (pytest [^\"]+)", printed("-n", "test-parallel", *given)):
            words = shlex.split(command)
            level = words[words.index("-m") + 1]
            cut = sorted(word for word in words if word.startswith(("--integration-", "--unit-")))
            found.append(" ".join([level, *cut]))
    return found


def _lane(number: int) -> str:
    return f"(integration) and not perf --integration-half={number} --integration-shards={len(ALL_LANES)}"


def _quarter(number: int) -> str:
    return f"(unit) and not perf --unit-lane={number} --unit-shards={integration_lanes.MAC_UNIT_LANES}"


def test_every_session_runs_exactly_once_on_the_mac():
    ran = [session for job in JOBS if job.startswith("macos-") for session in _sessions(job)]
    assert sorted(ran) == sorted(
        [*map(_quarter, range(1, integration_lanes.MAC_UNIT_LANES + 1)), *map(_lane, ALL_LANES)]
    )
    serial = [j for j, job in JOBS.items() for s in job["steps"] if s.get("run") == "make test-macos-specific"]
    assert serial == [OLD]


def _macos_only(**given: str) -> list[list[str]]:
    """The pytest commands of the macOS-only step, as words."""
    printed_plan = printed("-n", "test-macos-specific", *(f"{key}={value}" for key, value in given.items()))
    return [shlex.split(command) for command in re.findall(r"uv run (pytest [^\"]+)", printed_plan)]


def test_a_run_that_ran_every_session_repeats_only_the_real_notifier_launches():
    """The step repeated 175 tests the sessions had passed, serially: 4 minutes of a Mac in every full run."""
    [step] = [step for step in JOBS[OLD]["steps"] if step.get("run") == "make test-macos-specific"]
    whole_suite = "env.MAC_PYTHON == 'true' && needs.changes.outputs.mac_affected != 'true'"
    assert step["env"]["MACOS_ONLY"] == f"${{{{ {whole_suite} && 'e2e' || '' }}}}"
    sessions = [step for step in JOBS[OLD]["steps"] if step.get("run") == "make test-parallel"]
    assert all(whole_suite in session["if"] for session in sessions)  # and the other job runs then too, see below
    [launches] = _macos_only(MACOS_ONLY="e2e")
    assert launches[launches.index("-m") + 1] == "macos_specific and e2e"
    assert "-n" not in launches


def test_without_the_sessions_every_macos_only_test_runs_once():
    rest, launches = _macos_only()
    assert rest[rest.index("-m") + 1] == "macos_specific and not e2e"
    assert launches[launches.index("-m") + 1] == "macos_specific and e2e"
    assert "-n" in rest  # as the sessions run them
    assert "-n" not in launches  # they share one machine-wide bundle id
    assert _macos_only(MACOS_ONLY="") == [rest, launches]


def test_the_sessions_cover_every_macos_only_test_that_is_no_launch():
    """Such a test is a unit or an integration test, never a performance one, and none needs the built Notifier."""
    marker = re.compile(r"pytest\.mark\.macos_specific")
    marked = [path for path in REPO.glob("tests/**/*_test.py") if marker.search(path.read_text("utf-8"))]
    assert len(marked) > 30
    for path in marked:
        text, level = path.read_text("utf-8"), path.relative_to(REPO / "tests").parts[0]
        assert f"mark.{level}" in text, path
        assert "mark.perf" not in text, path
        if level != "e2e":  # it would skip in the sessions, which run before the app is built
            assert not re.search(r"skip.*make notifier", text), path


def test_the_longest_and_the_macos_only_session_are_in_different_jobs():
    assert _sessions(NEW) == [_quarter(1), _lane(2), _lane(4), _lane(6)]
    assert _sessions(SECOND) == [_quarter(2), _quarter(3), _quarter(4)]
    assert _sessions(OLD) == [_lane(1), _lane(3), _lane(5), _lane(7)]


def test_the_measured_sessions_are_the_ones_each_job_runs():
    import tomllib

    measured = tomllib.loads((REPO / "tests/fixtures/ci/macos_sessions.toml").read_text(encoding="utf-8"))["job"]
    names = {job["workflow_job"]: [session["name"] for session in job["sessions"]] for job in measured.values()}
    assert names[NEW] == ["unit-1", "integration-2", "integration-4", "integration-6"]
    assert names[SECOND] == ["unit-2", "unit-3", "unit-4"]
    assert names[OLD] == ["integration-1", "integration-3", "integration-5", "integration-7", "macos"]
    assert {JOBS[job["workflow_job"]]["name"] for job in measured.values()} == set(measured)


def test_a_pull_requests_selected_tests_run_in_one_job_only():
    assert [j for j, job in JOBS.items() for s in job["steps"] if s.get("name") == SELECTED] == [OLD]
    assert "&& needs.changes.outputs.mac_affected != 'true')" in JOBS[NEW]["if"]
    [step] = [step for step in JOBS[OLD]["steps"] if step.get("name") == SELECTED]
    assert step["if"].endswith("env.MAC_PYTHON == 'true' && needs.changes.outputs.mac_affected == 'true' }}")
    assert JOBS[SECOND]["if"] == JOBS[NEW]["if"]
    # Whenever the whole suite runs, all three jobs run it: the same condition, but for the focused run.
    python = JOBS[OLD]["env"]["MAC_PYTHON"].removeprefix("${{ ").removesuffix(" }}")
    assert f"({python} && needs.changes.outputs.mac_affected != 'true')" in JOBS[NEW]["if"]
    assert f"({python} || " in JOBS[OLD]["if"]


def test_the_new_job_is_set_up_like_the_old_one_and_waits_for_no_mac_job():
    old, new = JOBS[OLD], JOBS[NEW]
    assert new["needs"] == old["needs"] == "changes"
    assert new["runs-on"] == old["runs-on"]  # the same trust rule: fork pull requests stay off the VMs
    assert new["permissions"] == old["permissions"] == {"actions": "read", "contents": "read"}
    assert new["env"]["HZ_TEST_TIMEOUT_SCALE"] == old["env"]["HZ_TEST_TIMEOUT_SCALE"]
    assert "continue-on-error" not in new
    prepared = [step.get("name") for step in old["steps"]].index(
        "Prepare the Debug Mac app outside the timed integration sessions"
    )
    for mine, its in zip(new["steps"][: prepared + 1], old["steps"][: prepared + 1], strict=True):
        if mine is new["steps"][prepared]:  # each names its own sessions (apple_debug_build_test.py)
            assert {**mine, "env": {**mine["env"], "INTEGRATION_SESSIONS": its["env"]["INTEGRATION_SESSIONS"]}} == its
            continue
        assert {key: value for key, value in its.items() if key != "id" or value == "deps"} == mine
    units, meanwhile, integration = new["steps"][prepared + 1 :]
    # A red session hides none; only a Linux test that failed in the same pull request run does (linux_refused_test.py).
    assert units["if"] == "${{ !cancelled() && steps.deps.outcome == 'success' }}"
    assert integration["if"] == units["if"].replace(" }}", " && steps.meanwhile.outcome != 'failure' }}")
    assert "linux_refused" in meanwhile["run"]
    assert not any("continue-on-error" in step for step in new["steps"][prepared + 1 :])


def test_the_other_quarters_are_set_up_like_the_first():
    first, second = JOBS[NEW], JOBS[SECOND]
    for key in ("needs", "if", "runs-on", "permissions", "env"):
        assert second[key] == first[key], key
    assert "continue-on-error" not in second
    names = [step.get("name") or step.get("uses") for step in first["steps"]]
    prepared = names.index("Prepare the Debug Mac app outside the timed integration sessions")  # for the others alone
    assert second["steps"][:-3] == first["steps"][:prepared]
    quarters = [first["steps"][prepared + 1], *second["steps"][-3:]]
    for number, (part, step) in enumerate(zip(("first", "second", "third", "fourth"), quarters, strict=True), 1):
        assert step["name"] == f"Unit tests, {part} quarter (4 workers, stop at the first failure)"
        assert step["env"]["TEST_LEVELS"] == f"unit-{number}"
        # A red quarter hides none: each has the first one's condition, `!cancelled()`.
        assert {**step, "name": "", "env": {**step["env"], "TEST_LEVELS": ""}} == {
            **quarters[0],
            "name": "",
            "env": {**quarters[0]["env"], "TEST_LEVELS": ""},
        }


@pytest.fixture
def no_github(tmp_path, monkeypatch):
    """A `gh` that knows no job: CI OK then has only the results themselves."""
    gh = tmp_path / "gh"
    gh.write_text("#!/bin/sh\n")
    gh.chmod(0o700)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")


def _ci_ok(step_name: str, results: dict[str, str], **env: str) -> tuple[int, str]:
    """One step of CI OK on these results; every job not named passed."""
    [step] = [step for step in JOBS["ci-ok"]["steps"] if step.get("name") == step_name]
    needs = {name: {"result": results.get(name, "success"), "outputs": {}} for name in JOBS["ci-ok"]["needs"]}
    joined = " ".join(need["result"] for need in needs.values())
    given = {"NEEDS": json.dumps(needs), "RESULTS": joined if step_name == ANY_FAILED else json.dumps(needs)}
    done = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        env={"PATH": os.environ["PATH"], "GH_TOKEN": "", "JOBS_API": "x", "ANNOTATIONS_API": "x", **given, **env},
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(30),
    )
    return done.returncode, done.stdout


MAIN = {"EVENT": "workflow_dispatch", "LANE": "macos", "CORE": "true"}
CANDIDATE = {"EVENT": "pull_request", "FULL_RELEASE": "true", "FULL_MATRIX": "true", "HEAD_REF": "release/v0.9.99rc1"}
ORDINARY = {"EVENT": "pull_request", "FULL_RELEASE": "false", "FULL_MATRIX": "false", "HEAD_REF": "fix/x"}
FULL_RUNS = pytest.mark.parametrize("env", [MAIN, CANDIDATE, ORDINARY], ids=["main", "candidate", "pull-request"])


@FULL_RUNS
@pytest.mark.parametrize("job", [OLD, NEW, SECOND])
@pytest.mark.parametrize("result", ["skipped", "failure", "cancelled"])
def test_ci_ok_is_red_when_any_of_the_jobs_did_not_pass(env, job, result):
    assert _ci_ok(COMPLETE, {}, **env)[0] == 0
    code, out = _ci_ok(COMPLETE, {job: result}, **env)
    assert code != 0
    assert f"Required full CI job did not pass: {job}\n" in out


@pytest.mark.usefixtures("no_github")
@pytest.mark.parametrize("job", [NEW, SECOND])
@pytest.mark.parametrize("result", ["failure", "cancelled"])
def test_ci_ok_names_the_new_job_that_failed(job, result):
    code, out = _ci_ok(ANY_FAILED, {job: result})
    assert code != 0
    assert f"Required job {job} ended with {result}" in out


@pytest.mark.parametrize(
    ("answer", "required"),
    [
        ({"UPGRADE": "true", "MAC_AFFECTED": "true"}, False),  # the selected tests run in the other job
        ({"UPGRADE": "true", "MAC_AFFECTED": "false"}, True),
        ({"UPGRADE": "true", "MAC_AFFECTED": ""}, True),  # no answer is the whole suite
        ({"UPGRADE": "false", "MAC_AFFECTED": "false"}, False),
    ],
)
@pytest.mark.parametrize("job", [NEW, SECOND])
def test_an_ordinary_pull_request_needs_the_new_jobs_only_for_the_whole_mac_suite(job, answer, required):
    assert (_ci_ok(COMPLETE, {job: "skipped"}, **ORDINARY, **answer)[0] != 0) is required
    assert _ci_ok(COMPLETE, {OLD: "skipped"}, **ORDINARY, MACOS_FULL="true", **answer)[0] != 0
    [complete] = [step for step in JOBS["ci-ok"]["steps"] if step.get("name") == COMPLETE]
    assert complete["env"]["MAC_AFFECTED"] == "${{ needs.changes.outputs.mac_affected }}"  # what the job's `if` reads


@pytest.mark.parametrize("env", [MAIN, CANDIDATE], ids=["main", "candidate"])
@pytest.mark.parametrize("job", [NEW, SECOND])
def test_a_focused_answer_excuses_nothing_on_main_or_a_candidate(env, job):
    assert _ci_ok(COMPLETE, {job: "skipped"}, **env, MAC_AFFECTED="true", UPGRADE="false")[0] != 0


def test_the_release_policies_require_the_jobs_and_their_sessions():
    names = [JOBS[job]["name"] for job in (OLD, NEW, SECOND)]
    release = json.loads((REPO / "scripts/release_policy.json").read_text(encoding="utf-8"))
    assert all(set(names) <= set(jobs["success"]) for jobs in release["expected_jobs"].values())
    assert set(names) <= set(release["focused_base_macos_jobs"])
    schedule = json.loads((REPO / "scripts/main_schedule_policy.json").read_text(encoding="utf-8"))
    for job in (OLD, NEW, SECOND):
        name = JOBS[job]["name"]
        assert schedule["job_ids"][name] == job
        steps = [step["name"] for step in JOBS[job]["steps"] if step.get("run") == "make test-parallel"]
        assert steps
        assert set(steps) <= set(schedule["required_jobs"][name])
