"""The separate scheduled-workload producer preserves real source selection and complete historical inventory."""

import json
import os
import re
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from heinzel.testing import scaled

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/fixtures/main_schedule"


@pytest.fixture
def policy(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from scripts import main_schedule_policy

    return main_schedule_policy


def read(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


RECORDED_SHA256 = "c8637b27567b03b7aa1851c3b49f4e63157bba9b708fc0da5b19b3ed8da80854"
"""The workflow the recorded runs ran (c51a98c6): evidence is replayed only against its own exact source."""


RECORDED_CONSUMERS = (
    "atlassian",
    "clock",
    "example",
    "github",
    "google",
    "issues",
    "resource",
    "slack",
    "tailscale",
    "theme",
    "weather",
    "zoom",
)
"""The Consumer matrix of the recorded runs: the plugins plan at the pin of c51a98c6 (12 plugins, before heinzel-sm)."""


def recorded(policy):
    """The contract of the workflow the recorded schedule and split runs ran, not of today's ci.yml."""
    import tempfile

    root = Path(tempfile.mkdtemp(prefix="schedule-source-"))
    path = root / policy.WORKFLOW
    path.parent.mkdir(parents=True)
    path.write_bytes((FIXTURES / "ci-c51a98c6.yml").read_bytes())
    current = policy.CONSUMERS
    policy.CONSUMERS = RECORDED_CONSUMERS  # the plugins pin of c51a98c6 planned these; heinzel-sm came later (#1311)
    try:
        contract = policy.policy(root)
    finally:
        policy.CONSUMERS = current
    assert contract["workflow_sha256"] == RECORDED_SHA256
    return contract


def check_replay(contract, run, inventory):
    """Test-only replay, not operational recovery authorization or a shipped consumer."""
    assert run["event"] == contract["event"]
    assert run["head_branch"] == contract["branch"]
    assert run["run_attempt"] == contract["attempt"] == 1
    assert run["path"] == contract["workflow"]
    assert run["status"] == "completed"
    assert run["conclusion"] == "success"
    assert all(run[key]["full_name"] == contract["repository"] for key in ("repository", "head_repository"))
    jobs = inventory["jobs"]
    assert inventory["total_count"] == len(jobs) == len({job["id"] for job in jobs})
    for job in jobs:
        assert (job["run_id"], job["head_sha"], job["run_attempt"], job["status"]) == (
            run["id"],
            run["head_sha"],
            1,
            "completed",
        )
    names = {job["name"]: job for job in jobs}
    assert len(names) == len(jobs)

    def success(name, steps):
        job = names.pop(name)
        assert job["conclusion"] == "success"
        assert type(job["runner_id"]) is int
        assert job["runner_id"] > 0
        for step in steps:
            found = [row for row in job["steps"] if row["name"] == step]
            assert len(found) == 1
            assert found[0]["status"] == "completed"
            assert found[0]["conclusion"] == "success"

    for name, steps in contract["required_jobs"].items():
        success(name, steps)
    for name in contract["skipped_jobs"]:
        assert names.pop(name)["conclusion"] == "skipped"
    source = contract["families"]["source_plugins"]
    if source["placeholder"] in names:
        assert names.pop(source["placeholder"])["conclusion"] == "skipped"
        assert not any(re.fullmatch(source["name_pattern"], name) for name in names)
    else:
        active = [name for name in names if re.fullmatch(source["name_pattern"], name)]
        assert active
        for name in active:
            success(name, source["required_steps"])
    quarantine = contract["families"]["quarantine"]
    plan = names.pop(quarantine["plan"])
    assert plan["conclusion"] in quarantine["allowed_conclusions"]
    if quarantine["placeholder"] in names:
        assert names.pop(quarantine["placeholder"])["conclusion"] == "skipped"
        assert not set(quarantine["runs"]) & names.keys()
    else:
        for name in quarantine["runs"]:
            assert names.pop(name)["conclusion"] in quarantine["allowed_conclusions"]
    assert not names, f"unaccounted job rows: {names.keys()}"


def test_committed_contract_matches_source_and_does_not_extend_legacy_policy(policy):
    assert (ROOT / policy.MANIFEST).read_text() == policy.render()
    assert policy.main(["--check"]) == 0
    legacy = json.loads((ROOT / "scripts/release_policy.json").read_text())
    assert set(legacy["expected_jobs"]) == {"pull_request", "workflow_dispatch"}
    assert "schedule" not in legacy
    contract = policy.policy()
    assert contract["schema"] == 1
    assert contract["attempt"] == 1
    assert all(steps and len(steps) == len(set(steps)) for steps in contract["required_jobs"].values())
    assert not set(contract["required_jobs"]) & set(contract["skipped_jobs"])
    workflow = yaml.safe_load((ROOT / policy.WORKFLOW).read_text())
    families = contract["families"]
    assert set(contract["job_ids"].values()) | {
        families["source_plugins"]["job_id"],
        families["quarantine"]["job_id"],
        families["quarantine"]["plan_job_id"],
    } == set(workflow["jobs"])
    makefile = (ROOT / "Makefile").read_text()
    assert (
        makefile.count('"&main-schedule-policy=uv run --no-sync python scripts/main_schedule_policy.py --check"') == 2
    )
    assert "main_schedule_policy" not in (ROOT / "template/Makefile").read_text()


def test_actual_original_schedule_and_failed_split_remain_distinct(policy):
    run, jobs = read("scheduled-run"), read("scheduled-jobs")
    # a moved source needs new evidence
    assert recorded(policy)["workflow_sha256"] != policy.policy()["workflow_sha256"]
    assert run["id"] == 45649037679
    assert len(jobs["jobs"]) == 67
    check_replay(recorded(policy), run, jobs)
    failed, failed_jobs = read("failed-split-run"), read("failed-split-jobs")
    electron = next(job for job in failed_jobs["jobs"] if job["name"] == "Electron (macos-latest)")
    assert electron["conclusion"] == "cancelled"
    assert not electron["steps"]
    with pytest.raises(AssertionError):
        check_replay(recorded(policy), failed, failed_jobs)


@pytest.mark.parametrize(
    "defect",
    [
        "wrong-event",
        "rerun",
        "foreign",
        "wrong-sha",
        "truncated",
        "duplicate-job",
        "missing-job",
        "runner-zero",
        "skipped-electron",
        "missing-selector",
        "missing-aggregate",
        "duplicate-step",
        "wrong-skip",
        "unknown-row",
    ],
)
def test_replay_rejects_incomplete_or_misattributed_evidence(policy, defect):  # noqa: C901,PLR0912 - explicit negative fixtures
    run, data = read("scheduled-run"), read("scheduled-jobs")
    electron = next(job for job in data["jobs"] if job["name"] == "Electron (macos-latest)")
    if defect == "wrong-event":
        run["event"] = "workflow_dispatch"
    elif defect == "rerun":
        run["run_attempt"] = 2
    elif defect == "foreign":
        run["head_repository"]["full_name"] = "other/repo"
    elif defect == "wrong-sha":
        electron["head_sha"] = "0" * 40
    elif defect == "truncated":
        data["jobs"].pop()
    elif defect == "duplicate-job":
        data["jobs"][-1] = deepcopy(electron)
    elif defect == "missing-job":
        data["jobs"].remove(electron)
        data["total_count"] -= 1
    elif defect == "runner-zero":
        electron["runner_id"] = 0
    elif defect == "skipped-electron":
        electron["steps"][
            next(i for i, s in enumerate(electron["steps"]) if s["name"] == "macOS Electron native window smoke test")
        ]["conclusion"] = "skipped"
    elif defect in {"missing-selector", "missing-aggregate"}:
        job_name, step = (
            ("Changed paths", "Select bounded scheduled main maintenance")
            if defect == "missing-selector"
            else ("CI OK", "Require the complete direct CI workload")
        )
        job = next(job for job in data["jobs"] if job["name"] == job_name)
        job["steps"] = [s for s in job["steps"] if s["name"] != step]
    elif defect == "duplicate-step":
        electron["steps"].append(
            next(s for s in electron["steps"] if s["name"] == "macOS Electron native window smoke test")
        )
    elif defect == "wrong-skip":
        next(j for j in data["jobs"] if j["name"] == "Coverage floor")["conclusion"] = "success"
    else:
        data["jobs"].append(electron | {"id": 999, "name": "Unknown workload"})
        data["total_count"] += 1
    with pytest.raises((AssertionError, KeyError)):
        check_replay(recorded(policy), run, data)


def test_source_edit_stales_contract_and_new_workload_is_not_omitted(policy, tmp_path):
    path = tmp_path / policy.WORKFLOW
    path.parent.mkdir(parents=True)
    source = (ROOT / policy.WORKFLOW).read_text()
    path.write_text(
        source.replace("run: make audit", "run: make audit\n      - name: Added real audit\n        run: make audit")
    )
    changed = policy.policy(tmp_path)
    assert changed["workflow_sha256"] != policy.policy()["workflow_sha256"]
    assert "Added real audit" in changed["required_jobs"]["Dependency audit"]


@pytest.mark.parametrize(
    "source",
    ["unknown()", "__import__('os')", "needs.unknown.result == 'success'", "matrix.os[0]", "false && unknown()"],
)
def test_unknown_source_expression_fails_closed(policy, source):
    with pytest.raises(policy.SchedulePolicyError):
        policy.expression(source, {})


def test_actual_schedule_selectors_and_aggregate_guards(policy, tmp_path):
    workflow = yaml.safe_load((ROOT / policy.WORKFLOW).read_text())
    outputs = tmp_path / "outputs"
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "GITHUB_OUTPUT": str(outputs),
        "GITHUB_REPOSITORY": policy.REPOSITORY,
        "GITHUB_REF": "refs/heads/main",
        "EVENT": "schedule",
        "LANE": "",
        "BASE": "",
        "BATCH_BASE": "",
        "HEAD_REF": "",
        "FULL_RELEASE": "",
        "RELEASE_FULL": "",
    }
    steps = workflow["jobs"]["changes"]["steps"]
    # the actual schedule skips the release, focus and macOS lane selectors
    emitted = {"release": {}, "affected": {}, "tested": {}}
    for ident in ("lane", "maintenance", "full", "paths"):
        step = next(s for s in steps if s.get("id") == ident)
        output = tmp_path / ident
        subprocess.run(
            ["bash", "-c", step["run"]],
            cwd=ROOT,
            env=env | {"GITHUB_OUTPUT": str(output)},
            check=True,
            capture_output=True,
            timeout=scaled(30),
        )
        emitted[ident] = dict(line.split("=", 1) for line in output.read_text().splitlines())
    context = policy.schedule_context(workflow["jobs"])
    for key, expected in context.items():
        if not key.startswith("needs.changes.outputs."):
            continue
        raw = workflow["jobs"]["changes"]["outputs"][key.removeprefix("needs.changes.outputs.")]
        match = re.fullmatch(r"\$\{\{ steps\.([a-z]+)\.outputs\.([a-z_]+) \}\}", raw)
        if match:
            actual = emitted[match[1]].get(match[2], "")
        elif raw.startswith("${{"):  # a composite output: the emitted step values, evaluated by the reviewed reader
            literal = re.sub(
                r"steps\.([a-z]+)\.outputs\.([a-z_]+)", lambda ref: repr(emitted[ref[1]].get(ref[2], "")), raw
            )
            actual = str(policy.expression(literal, {})).lower()
        else:
            actual = raw
        assert actual == expected, key
    assert emitted["maintenance"]["selected"] == emitted["full"]["selected"] == "true"
    assert emitted["paths"]["plugins"] == "false"
    contract = policy.policy()
    results = {
        ident: {"result": "success" if name in contract["required_jobs"] else "skipped"}
        for name, ident in contract["job_ids"].items()
    }
    common = env | {
        "RESULTS": json.dumps(results),
        "NEEDS": json.dumps(results),
        "EVENT": "schedule",
        "SCHEDULED_MAINTENANCE": "true",
        "PLUGINS": "False",
        "CORE": "true",
        "NOTIFIER": "true",
        "ELECTRON": "true",
        "CONTRACTS": "true",
        "PLUGINS_BROWSER": "true",
        "LANE": "all",
        "MACOS_FULL": "true",
    }
    guards = workflow["jobs"]["ci-ok"]["steps"]
    for index, step in enumerate(guards):
        step_env = common if index else common | {"RESULTS": " ".join(row["result"] for row in results.values())}
        subprocess.run(["bash", "-c", step["run"]], env=step_env, check=True, capture_output=True, timeout=scaled(30))
    guard = guards[-1]["run"]
    for missing in ("electron", "test", "e2e", "consumer-check", "plugins-browser", "build"):
        bad = deepcopy(results)
        bad[missing]["result"] = "skipped"
        result = subprocess.run(
            ["bash", "-c", guard],
            env=common | {"RESULTS": json.dumps(bad)},
            capture_output=True,
            check=False,
            timeout=scaled(30),
        )
        assert result.returncode != 0
    result = subprocess.run(
        ["bash", "-c", guards[1]["run"]],
        env=common | {"SCHEDULED_MAINTENANCE": "false"},
        capture_output=True,
        check=False,
        timeout=scaled(30),
    )
    assert result.returncode != 0
    maintenance = next(s for s in steps if s.get("id") == "maintenance")
    result = subprocess.run(
        ["bash", "-c", maintenance["run"]],
        env=env | {"GITHUB_REPOSITORY": "foreign/repo"},
        capture_output=True,
        check=False,
        timeout=scaled(30),
    )
    assert result.returncode != 0


def test_generator_refuses_missing_stale_or_unknown_mode(policy, monkeypatch, tmp_path):
    workflow = tmp_path / policy.WORKFLOW
    workflow.parent.mkdir(parents=True)
    workflow.write_bytes((ROOT / policy.WORKFLOW).read_bytes())
    monkeypatch.setattr(policy, "ROOT", tmp_path)
    assert policy.main(["--check"]) == 1
    (tmp_path / policy.MANIFEST).parent.mkdir()
    assert policy.main([]) == 0
    assert policy.main(["--check"]) == 0
    (tmp_path / policy.MANIFEST).write_text("{}\n")
    assert policy.main(["--check"]) == 1
    assert policy.main(["--unknown"]) == 2


def test_contains_matches_github_for_strings_and_arrays_and_fails_closed(policy):
    context = {"matrix.os": "macos-26", "matrix.levels": "integration"}
    assert policy.expression("contains(matrix.os, 'MACOS') && matrix.levels == 'integration'", context) is True
    assert policy.expression("contains(matrix.os, 'ubuntu')", context) is False
    assert policy.expression("contains(fromJSON('[\"a\", \"B\"]'), 'b')", {}) is True
    with pytest.raises(policy.SchedulePolicyError):
        policy.expression("contains(fromJSON('{\"a\": 1}'), 'a')", {})


def test_expression_preserves_literals_and_github_string_comparison(policy):
    assert policy.expression("'literal && ! || needs.unknown'", {}) == "literal && ! || needs.unknown"
    assert policy.expression("'SCHEDULE' == 'schedule'", {}) is True


@pytest.mark.parametrize("broken", [False, True])
def test_active_source_family_requires_real_workload_and_no_idle_placeholder(policy, broken):
    run, data = read("scheduled-run"), read("scheduled-jobs")
    family = recorded(policy)["families"]["source_plugins"]
    idle = next(job for job in data["jobs"] if job["name"] == family["placeholder"])
    idle.update(
        name="Source plugin (example)",
        conclusion="success",
        runner_id=123,
        steps=[{"name": name, "status": "completed", "conclusion": "success"} for name in family["required_steps"]],
    )
    if broken:
        idle["steps"].pop()
        with pytest.raises(AssertionError):
            check_replay(recorded(policy), run, data)
    else:
        check_replay(recorded(policy), run, data)


def test_quarantine_retains_nonblocking_real_rows_and_rejects_missing_matrix(policy):
    run, data = read("scheduled-run"), read("scheduled-jobs")
    family = recorded(policy)["families"]["quarantine"]
    idle = next(job for job in data["jobs"] if job["name"] == family["placeholder"])
    data["jobs"].remove(idle)
    for index, name in enumerate(family["runs"]):
        data["jobs"].append(idle | {"id": 100 + index, "name": name, "conclusion": "failure"})
    data["total_count"] = len(data["jobs"])
    check_replay(recorded(policy), run, data)
    data["jobs"].pop()
    data["total_count"] -= 1
    with pytest.raises(KeyError):
        check_replay(recorded(policy), run, data)


@pytest.mark.parametrize("pattern", ["{0.__class__}", "{0[0]}", "{0!r}", "{0:>4}", "{1}", "{}", "{"])
def test_format_rejects_every_non_numbered_expansion(policy, pattern):
    with pytest.raises(policy.SchedulePolicyError):
        policy._format(pattern, "value")


def test_format_supports_only_numbered_arguments_and_escaped_braces(policy):
    assert policy._format("{{{1}}} {0} {1}", "first", "second") == "{second} first second"


def test_quarantine_success_does_not_add_a_step_gate(policy):
    run, data = read("scheduled-run"), read("scheduled-jobs")
    family = recorded(policy)["families"]["quarantine"]
    assert isinstance(family["runs"], list)
    assert not {"plan_required_steps_if_success", "informative_steps", "required_steps"} & family.keys()
    next(job for job in data["jobs"] if job["name"] == family["plan"])["steps"] = []
    check_replay(recorded(policy), run, data)
