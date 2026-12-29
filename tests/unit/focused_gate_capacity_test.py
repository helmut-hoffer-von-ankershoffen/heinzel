"""Adversarial local fixtures for the distinct full-PR capacity proof."""

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit


@pytest.fixture
def fg(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from scripts import focused_gate

    return focused_gate


@pytest.mark.parametrize(
    ("job", "suite"),
    [
        ("apps and CLI", "cli"),
        *[("web", f"web-{n}") for n in (1, 3, 5, 6, 8)],
        *[("supervised and web", suite) for suite in ("supervised", "web-2", "web-4", "web-7", "web-9")],
    ],
)
def test_recovered_mac_e2e_lane_requires_its_own_workload(fg, job, suite):
    steps = fg._RECOVERY_STEPS[f"macOS {job} end-to-end"]
    assert f"Run make test-e2e SUITE={suite}" in steps
    assert job == "apps and CLI" or "Install browser runtimes and host dependencies" in steps  # cli needs no browser


@pytest.mark.parametrize("defect", [None, "truncated", "duplicate-id", "wrong-attempt", "wrong-run", "wrong-head"])
def test_recovery_inventory_uses_authenticated_attempt_two_api(fg, defect):
    head = "a" * 40
    rows = [
        {
            "id": n,
            "name": f"job {n}",
            "run_id": 123,
            "run_attempt": 2,
            "head_sha": head,
            "status": "completed",
            "runner_id": 4,
            "steps": [{"name": "work"}],
        }
        for n in (1, 2)
    ]
    if defect == "duplicate-id":
        rows[1]["id"] = rows[0]["id"]
    if defect == "wrong-attempt":
        rows[0]["run_attempt"] = 1
    if defect == "wrong-run":
        rows[0]["run_id"] = 124
    if defect == "wrong-head":
        rows[0]["head_sha"] = "b" * 40
    calls = []

    def github(path):
        calls.append(path)
        assert path == f"actions/runs/123/attempts/2/jobs?per_page=100&page={len(calls)}"
        return {"total_count": 3 if defect == "truncated" else 2, "jobs": rows if len(calls) == 1 else []}

    source = SimpleNamespace(run={"id": 123}, source=SimpleNamespace(head=head))
    if defect:
        with pytest.raises(fg.CandidateError):
            fg._recovery_inventory(SimpleNamespace(github=github), source)
    else:
        assert fg._recovery_inventory(SimpleNamespace(github=github), source) == rows


@pytest.mark.parametrize(
    "name",
    [
        "macOS tests",
        "macOS unit and integration tests",
        "macOS unit tests",
        "macOS web end-to-end",
        "macOS supervised and web end-to-end",
    ],
)
@pytest.mark.parametrize(
    "defect",
    [
        None,
        *json.loads((Path(__file__).resolve().parents[1] / "fixtures/pr-capacity/adversarial.json").read_text()),
        "skipped-carrier-executed",
        "skipped-carrier-runner",
        "skipped-carrier-conclusion",
    ],
)
def test_capacity_proof_refuses_unproven_recovery(fg, monkeypatch, defect, name):  # noqa: C901, PLR0912, PLR0915 - adversarial matrix
    head, base, merge, tree = (c * 40 for c in "abcd")
    run = {
        "id": 123,
        "run_attempt": 3 if defect == "attempt-three" else 2,
        "event": "pull_request",
        "check_suite_id": 99,
    }
    snapshot = ({"number": 1}, merge, base)
    source = SimpleNamespace(run=run, source=SimpleNamespace(head=head), commit=merge)
    inventory = {name: "success", "CI OK": "success", "Changed paths": "success", "Coverage": "success"}

    def step(name, conclusion="success"):
        return {"name": name, "status": "completed", "conclusion": conclusion}

    def job(number, name, conclusion="success"):
        return {
            "id": number,
            "name": name,
            "run_id": 123,
            "run_attempt": 1,
            "head_sha": head,
            "status": "completed",
            "conclusion": conclusion,
            "runner_id": 8,
            "runner_name": "runner",
            "started_at": "start",
            "completed_at": "end",
            "steps": [step("work")],
        }

    first = [job(i, n) for i, n in enumerate(inventory, 1)]
    first[0].update(
        conclusion="cancelled",
        runner_id=0,
        runner_name="",
        steps=[],
        labels=["macos-latest"],
        check_run_url=f"{fg.GITHUB}/repos/{fg.REPOSITORY}/check-runs/1",
    )
    first[1].update(conclusion="failure", steps=[step("Fail if any required job failed", "failure")])
    first.append(job(5, "Release candidate source", "skipped") | {"steps": [], "runner_id": None, "runner_name": None})
    second = deepcopy(first)
    for row in second:
        row["id"] += 100
        row["run_attempt"] = 2
    second[-1]["started_at"] = "different scheduler timestamp"
    second[-1]["completed_at"] = "another scheduler timestamp"
    second[0].update(
        conclusion="success", runner_id=9, runner_name="other", steps=[step(x) for x in fg._RECOVERY_STEPS[name]]
    )
    second[1].update(conclusion="success", steps=[step(x) for x in fg._RECOVERY_STEPS["CI OK"]])

    def annotation(level, message):
        return {
            "annotation_level": level,
            "message": message,
            "path": ".github",
            "blob_href": f"https://github.com/{fg.REPOSITORY}/blob/{head}/.github",
        }

    annotations = [annotation("failure", fg.CAPACITY_NOT_ACQUIRED), annotation("notice", fg.CAPACITY_NOTICE)]

    def check(row):
        return {
            "id": row["id"],
            "name": row["name"],
            "head_sha": head,
            "status": "completed",
            "conclusion": row["conclusion"],
            "app": {"id": fg.ACTIONS_APP_ID},
            "check_suite": {"id": 99},
        }

    checks = {f"check-runs/{row['id']}": check(row) for row in first + second}
    if defect == "original-workload-failure":
        first[2]["conclusion"] = "failure"
    if defect == "assigned-runner":
        first[0]["runner_id"] = 1
    if defect == "executed-step":
        first[0]["steps"] = [step("work")]
    if defect == "missing-annotation":
        annotations.pop()
    if defect == "unknown-annotation":
        annotations.append(annotation("notice", "unknown"))
    if defect == "wrong-check-suite":
        checks["check-runs/1"]["check_suite"]["id"] = 98
    if defect == "wrong-head":
        checks["check-runs/1"]["head_sha"] = "f" * 40
    if defect == "duplicate-job":
        second.append(deepcopy(second[0]))
    if defect == "missing-job":
        second.pop()
    if defect == "coverage-failure":
        first[3]["conclusion"] = "failure"
    if defect == "recovered-step-skipped":
        second[0]["steps"][0]["conclusion"] = "skipped"
    if defect == "changed-original-carrier":
        second[2]["runner_id"] = 13
    if defect == "skipped-carrier-executed":
        second[-1]["steps"] = [step("work")]
    if defect == "skipped-carrier-runner":
        second[-1]["runner_id"] = 9
    if defect == "skipped-carrier-conclusion":
        second[-1]["conclusion"] = "success"
    artifacts = {"total_count": 1, "artifacts": [{"name": fg.ARTIFACT, "workflow_run": {"id": 123}}]}
    if defect == "coverage-artifact-mismatch":
        artifacts["artifacts"][0]["workflow_run"]["id"] = 124
    rows = checks | {
        "check-runs/1/annotations?per_page=100&page=1": annotations,
        "actions/runs/123/artifacts?name=coverage-total": artifacts,
        f"actions/workflows/{fg.CI_WORKFLOW_ID}/runs?head_sha={head}&event=pull_request&per_page=2": {
            "total_count": 2 if defect == "extra-run" else 1,
            "workflow_runs": [{"id": 123}],
        },
    }
    gate = SimpleNamespace(head=head, github=rows.__getitem__)
    snapshots = iter([snapshot, (snapshot[0], snapshot[1], "f" * 40)]) if defect == "wrong-base" else None
    monkeypatch.setattr(fg, "pull_identity", lambda *_: next(snapshots) if snapshots else snapshot)
    monkeypatch.setattr(fg, "release_version", lambda *_: "0.9.99" if defect == "candidate" else None)
    monkeypatch.setattr(fg, "_authenticated_run", lambda *_args, **_kwargs: run)
    monkeypatch.setattr(fg, "_pr_source", lambda *_args, **_kwargs: source)
    monkeypatch.setattr(fg, "_full_pr_source", lambda *_: None)
    monkeypatch.setattr(fg, "jobs_for", lambda *_: first)
    monkeypatch.setattr(fg, "_recovery_inventory", lambda *_: second)
    monkeypatch.setattr(fg, "quarantine_lane", lambda jobs, *_: jobs)
    monkeypatch.setattr(fg, "expected_jobs", lambda *_: inventory.copy())
    monkeypatch.setattr(fg, "full_checkout", lambda _: "e" * 40 if defect == "changed-checkout" else merge)
    monkeypatch.setattr(fg, "_verified_archive", lambda *_: b"100")
    monkeypatch.setattr(fg, "whole_total", lambda _: 100)
    monkeypatch.setattr(fg, "red_below", lambda _: 90)

    def git(*args):
        # A divergent base makes the tested merge tree differ from the head's tree.
        assert args == ("rev-parse", f"{merge}^{{tree}}")
        return b"invalid" if defect == "wrong-tree" else tree.encode()

    monkeypatch.setattr(fg, "git", git)
    if defect:
        with pytest.raises(fg.CandidateError):
            fg.verify_full_pr_capacity(gate, 123, lambda _: b"log")
    else:
        assert fg.verify_full_pr_capacity(gate, 123, lambda _: b"log") == {
            "type": "full-pr-capacity/v1",
            "head": head,
            "base": base,
            "tree": tree,
            "run": 123,
            "attempt": 2,
            "original_attempt": 1,
        }


def test_a_recovered_mac_test_job_must_have_run_every_level(fg):
    names = ("macOS tests", "macOS unit and integration tests", "macOS unit tests")
    tests, units, second = (fg._RECOVERY_STEPS[name] for name in names)
    for steps, starts in (
        (tests, ("Integration tests, sessions 1, 3, 5 and 7", "Tests that only exercise macOS behaviour")),
        (units, ("Unit tests, first quarter", "Integration tests, sessions 2, 4 and 6")),
        (second, tuple(f"Unit tests, {part} quarter" for part in ("second", "third", "fourth"))),
    ):
        assert all(any(step.startswith(start) for step in steps) for start in starts), starts
    workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert all(f"- name: {step}\n" in workflow for step in tests | units | second)
