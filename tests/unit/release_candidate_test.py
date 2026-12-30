"""Full release candidates require real exact-source first-attempt CI, never inferred aliases or shortened matrices."""

import base64
import copy
import hashlib
import importlib.util
import io
import json
import os
import re
import shlex
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from heinzel.testing import process_hang

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("release_candidate", ROOT / "scripts/release_candidate.py")
assert SPEC
assert SPEC.loader
candidate = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = candidate
SPEC.loader.exec_module(candidate)
HEAD, BASE, MERGE, TREE = (character * 40 for character in "abcd")
RUN, PR = 123, 45
PINS = {candidate.WORKFLOW: "e" * 64, candidate.RECORDER: "f" * 64}


def pr():
    return {
        "number": PR,
        "state": "open",
        "draft": False,
        "title": "chore(release): v0.9.18",
        "head": {"ref": "release/v0.9.18", "sha": HEAD, "repo": {"full_name": candidate.REPOSITORY}},
        "base": {"ref": "main", "sha": BASE, "repo": {"full_name": candidate.REPOSITORY}},
    }


def evidence(event="pull_request"):
    source = MERGE if event == "pull_request" else HEAD
    run = {
        "id": RUN,
        "run_attempt": 1,
        "repository": {"full_name": candidate.REPOSITORY},
        "head_repository": {"full_name": candidate.REPOSITORY},
        "path": candidate.WORKFLOW,
        "status": "completed",
        "conclusion": "success",
        "event": event,
        "head_sha": HEAD,
        "head_branch": "release/v0.9.18",
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:15:00Z",
    }
    proof = {
        "schema": 1,
        "repository": candidate.REPOSITORY,
        "event": event,
        "run_id": RUN,
        "run_attempt": 1,
        "head": HEAD,
        "base": BASE,
        "source_commit": source,
        "tree": TREE,
        "version": "0.9.18",
        "pr": PR if event == "pull_request" else None,
        "sources": PINS,
    }
    jobs = [
        {
            "id": index,
            "name": name,
            "run_id": RUN,
            "run_attempt": 1,
            "head_sha": HEAD,
            "status": "completed",
            "conclusion": conclusion,
            "runner_id": index if conclusion == "success" else 0,
            "runner_name": f"runner {index}",
            "started_at": "2026-01-01T00:01:00Z",
            "completed_at": "2026-01-01T00:10:00Z",
            "steps": [{"conclusion": "success"}],
        }
        for index, (name, conclusion) in enumerate(sorted(candidate.expected_jobs(event).items()), 1)
    ]
    return {
        "run": run,
        "proof": proof,
        "jobs": jobs,
        "pr": pr(),
        "source": {
            "sha": source,
            "commit": {"tree": {"sha": TREE}},
            "parents": [{"sha": BASE}, {"sha": HEAD}] if event == "pull_request" else [{"sha": BASE}],
        },
        "head": {"sha": HEAD, "commit": {"tree": {"sha": TREE}}},
    }


def validate(value):
    return candidate.validate(value, candidate.ExpectedCandidate(RUN, PR, HEAD, TREE), PINS)


@pytest.mark.parametrize("consumer", ["issues", "slack"])
def test_candidate_requires_new_public_consumers(consumer):
    value = evidence()
    name = f"Consumer (heinzel-{consumer})"
    assert candidate.expected_jobs("pull_request")[name] == "success"
    value["jobs"] = [job for job in value["jobs"] if job["name"] != name]
    with pytest.raises(candidate.CandidateError):
        validate(value)


@pytest.mark.parametrize("event", ["pull_request", "workflow_dispatch"])
def test_complete_genuine_full_candidate_preserves_event_source_and_wall_clock(event):
    value = evidence(event)
    original = copy.deepcopy(value)
    result = validate(value)
    assert result["run_id"] == RUN
    assert result["head"] == HEAD
    assert result["tree"] == TREE
    assert result["workflow_wall_seconds"] == 900
    assert result["event"] == event
    assert value == original
    # 62 + Browser image (#1294) + Consumer (heinzel-sm) (#1311) + Sonar scan + three more integration cells
    # + two more unit lanes + Plugins in the browser + macOS unit and integration tests + macOS unit tests + web-5
    # + web-6 + the two halves of the web component tests + integration-5
    # + integration-6 + three more unit lanes + web-7 to web-9 + the second half of the unit level under coverage
    assert len(value["jobs"]) == 86
    assert next(job for job in value["jobs"] if job["name"].startswith("Focused tests ("))["conclusion"] == "skipped"
    assert len([j for j in value["jobs"] if j["name"].startswith("Test (")]) == 12
    assert len([j for j in value["jobs"] if j["name"].startswith("End-to-end ")]) == 11
    assert set(candidate.MAC_JOBS) <= {job["name"] for job in value["jobs"]}


@pytest.mark.parametrize("event", ["pull_request", "workflow_dispatch"])
def test_canonical_owner_release_metadata_selects_full_workload(event):
    assert candidate.release_version(event, candidate.REPOSITORY, "release/v0.9.18", {"pull_request": pr()}) == "0.9.18"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("title", "chore(release): v0.9.19"),
        ("title", "chore(release): v0.9.18\nextra"),
        ("title", "fix: release"),
        ("head.ref", "release/v0.9.018"),
        ("head.ref", "release/v0.9.18.dev1"),
        ("head.ref", "feature/release"),
        ("head.repo", "other/fork"),
        ("base.repo", "other/fork"),
        ("base.ref", "other"),
    ],
)
def test_unvalidated_or_forked_release_selectors_grant_no_full_candidate_contract(field, value):
    release = pr()
    if field.endswith("repo"):
        release[field.split(".")[0]]["repo"]["full_name"] = value
    elif "." in field:
        first, second = field.split(".")
        release[first][second] = value
    else:
        release[field] = value
    assert candidate.release_version("pull_request", candidate.REPOSITORY, "", {"pull_request": release}) is None


@pytest.mark.parametrize("event", ["pull_request", "workflow_dispatch"])
@pytest.mark.parametrize("version", ["0.9.18rc1", "0.9.18rc12"])
def test_a_release_candidate_release_pr_is_a_full_candidate(event, version):
    release = pr()
    release["title"], release["head"]["ref"] = f"chore(release): v{version}", f"release/v{version}"
    ref = f"release/v{version}"
    assert candidate.release_version(event, candidate.REPOSITORY, ref, {"pull_request": release}) == version


@pytest.mark.parametrize("version", ["0.9.18rc0", "0.9.18rc01", "0.9.18rc", "0.9.18-rc1", "0.9.18RC1", "0.9.18a1"])
@pytest.mark.parametrize("event", ["pull_request", "workflow_dispatch"])
def test_a_malformed_release_candidate_is_no_candidate(event, version):
    release = pr()
    release["title"], release["head"]["ref"] = f"chore(release): v{version}", f"release/v{version}"
    ref = f"release/v{version}"
    assert candidate.release_version(event, candidate.REPOSITORY, ref, {"pull_request": release}) is None


def _integration(ref="integrate/059", head_repo=None, base_repo=None, base_ref="main"):
    pull = pr()
    pull["head"]["ref"] = ref
    pull["title"] = "chore: integrate 0.9.59"
    pull["head"]["repo"]["full_name"] = head_repo or candidate.REPOSITORY
    pull["base"]["repo"]["full_name"] = base_repo or candidate.REPOSITORY
    pull["base"]["ref"] = base_ref
    return {"pull_request": pull}


def test_an_integration_pr_selects_the_full_matrix_but_is_no_release_candidate():
    payload = _integration()
    assert candidate.integration_pull("pull_request", candidate.REPOSITORY, payload)
    assert candidate.release_version("pull_request", candidate.REPOSITORY, "", payload) is None


@pytest.mark.parametrize(
    ("event", "repository", "payload"),
    [
        ("push", candidate.REPOSITORY, _integration()),
        ("workflow_dispatch", candidate.REPOSITORY, _integration()),
        ("pull_request", "other/heinzel", _integration()),
        ("pull_request", candidate.REPOSITORY, _integration(ref="integrate/")),
        ("pull_request", candidate.REPOSITORY, _integration(ref="feature/integrate/059")),
        ("pull_request", candidate.REPOSITORY, _integration(head_repo="other/fork")),
        ("pull_request", candidate.REPOSITORY, _integration(base_repo="other/fork")),
        ("pull_request", candidate.REPOSITORY, _integration(base_ref="release")),
        ("pull_request", candidate.REPOSITORY, {"pull_request": {}}),
    ],
)
def test_only_a_canonical_integration_pr_into_main_selects_the_full_matrix(event, repository, payload):
    assert not candidate.integration_pull(event, repository, payload)


def test_select_writes_the_full_matrix_for_an_integration_pr(tmp_path, monkeypatch):
    event = tmp_path / "event.json"
    event.write_text(json.dumps(_integration()))
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    monkeypatch.setenv("GITHUB_REPOSITORY", candidate.REPOSITORY)
    monkeypatch.setenv("GITHUB_REF_NAME", "1011/merge")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setattr(sys, "argv", ["release_candidate.py", "select", "--output", str(output)])
    assert candidate.main() == 0
    assert output.read_text() == "full_release=false\nfull_matrix=true\nfocused_release=false\n"


def test_nonblocking_jobs_are_the_browser_journey_and_the_quarantine_lane_without_its_registry():
    assert candidate.BROWSER_JOURNEY in candidate.NONBLOCKING_JOBS
    assert candidate.QUARANTINE_REGISTRY not in candidate.NONBLOCKING_JOBS
    assert {
        candidate.QUARANTINE_PLAN,
        candidate.QUARANTINE_IDLE,
        *candidate.QUARANTINE_RUNS,
    } < candidate.NONBLOCKING_JOBS
    assert not candidate.NONBLOCKING_JOBS & set(candidate.expected_jobs("pull_request"))


@pytest.mark.parametrize("event", ["push", "schedule", "pull_request_target"])
def test_non_candidate_events_never_authorize_candidate_proofs(event):
    assert candidate.release_version(event, candidate.REPOSITORY, "release/v0.9.18", {"pull_request": pr()}) is None


@pytest.mark.parametrize(
    ("area", "field", "value"),
    [
        ("run", "run_attempt", 2),
        ("run", "id", RUN + 1),
        ("run", "status", "in_progress"),
        ("run", "conclusion", "failure"),
        ("run", "conclusion", "cancelled"),
        ("run", "head_sha", "0" * 40),
        ("run", "path", ".github/workflows/fake.yml"),
        ("run", "repository", {"full_name": "other/fork"}),
        ("run", "head_repository", {"full_name": "other/fork"}),
        ("run", "event", "push"),
        ("run", "event", "schedule"),
        ("run", "head_branch", "feature/source"),
        ("proof", "head", "0" * 40),
        ("proof", "base", "0" * 40),
        ("proof", "tree", "0" * 40),
        ("proof", "source_commit", "0" * 40),
        ("proof", "sources", {}),
        ("proof", "run_id", RUN + 1),
        ("proof", "run_attempt", 2),
        ("proof", "event", "workflow_dispatch"),
        ("proof", "pr", PR + 1),
        ("pr", "state", "closed"),
        ("pr", "draft", True),
        ("pr", "number", PR + 1),
        ("source", "parents", [{"sha": BASE}]),
        ("head", "commit", {"tree": {"sha": "0" * 40}}),
    ],
)
def test_wrong_identity_shortcuts_never_become_candidate_evidence(area, field, value):
    result = evidence()
    result[area][field] = value
    with pytest.raises(candidate.CandidateError, match=r".+"):
        validate(result)


@pytest.mark.parametrize(
    "defect", ["missing", "extra", "duplicate", "short-matrix", "cancelled", "rerun", "skipped", "never-started"]
)
def test_incomplete_or_changed_job_inventory_is_refused(defect):
    result = evidence()
    jobs = result["jobs"]
    if defect == "missing":
        jobs.pop()
    elif defect == "extra":
        jobs.append(jobs[0] | {"id": 1000, "name": "Extra workload"})
    elif defect == "duplicate":
        jobs[-1] = copy.deepcopy(jobs[0])
    elif defect == "short-matrix":
        result["jobs"] = [j for j in jobs if j["name"] != "macOS tests"]
    else:
        job = next(j for j in jobs if j["name"] == "macOS tests")
        job[{"rerun": "run_attempt", "never-started": "runner_id"}.get(defect, "conclusion")] = {
            "cancelled": "cancelled",
            "rerun": 2,
            "skipped": "skipped",
            "never-started": 0,
        }[defect]
    with pytest.raises(candidate.CandidateError, match=r".+"):
        validate(result)


@pytest.mark.parametrize("level", candidate.TEST_LEVELS)
@pytest.mark.parametrize("how", ["absent", "skipped"])
def test_a_candidate_without_one_of_the_linux_test_lanes_is_refused(level, how):
    """A lane is a share of the tests: without it they never ran, whatever `CI OK` says."""
    result = evidence()
    name = f"Test (ubuntu-24.04, Python 3.15, {level})"
    if how == "absent":
        result["jobs"] = [job for job in result["jobs"] if job["name"] != name]
    else:
        next(job for job in result["jobs"] if job["name"] == name)["conclusion"] = "skipped"
    with pytest.raises(candidate.CandidateError, match="job"):
        validate(result)


def _job_pages(attempt, jobs):
    """GitHub's answers for the jobs of one attempt, in the pages the reader asks for."""
    size = 30
    return {
        f"actions/runs/{RUN}/attempts/{attempt}/jobs?per_page={size}&page={at // size + 1}": {
            "total_count": len(jobs),
            "jobs": jobs[at : at + size],
        }
        for at in range(0, max(len(jobs), 1), size)
    }


@pytest.mark.parametrize("count", [31, 90, 101, candidate.MAX_JOBS])
def test_all_job_pages_are_exhausted_and_totals_must_agree(count):
    jobs = [{"id": n} for n in range(1, count + 1)]
    pages, asked = _job_pages(2, jobs), []

    def get(path):
        asked.append(path)
        return pages[path]

    assert candidate.job_inventory(get, RUN, 2) == jobs
    assert asked == list(pages)
    with pytest.raises(candidate.CandidateError, match="truncated"):
        candidate.job_inventory(lambda _: {"total_count": count, "jobs": []}, RUN)


def test_a_missing_job_page_or_one_job_beyond_the_bound_is_refused():
    pages = _job_pages(2, [{"id": n} for n in range(1, 91)])
    missing = f"actions/runs/{RUN}/attempts/2/jobs?per_page=30&page=2"
    for answer in ({"total_count": 90, "jobs": []}, None):
        with pytest.raises(candidate.CandidateError, match=r"truncated|malformed"):
            candidate.job_inventory((pages | {missing: answer}).get, RUN, 2)
    # The other pages alone, moved up: the count tells.
    moved = pages | {missing: pages[missing.replace("page=2", "page=3")]}
    moved[missing.replace("page=2", "page=3")] = {"total_count": 90, "jobs": []}
    with pytest.raises(candidate.CandidateError, match="truncated"):
        candidate.job_inventory(moved.get, RUN, 2)
    beyond = _job_pages(2, [{"id": n} for n in range(candidate.MAX_JOBS + 1)])
    with pytest.raises(candidate.CandidateError, match="exceeds bound"):
        candidate.job_inventory(beyond.get, RUN, 2)


def _alter_artifact_inventory(artifacts, defect):
    if defect == "wrong-artifact-run":
        artifacts["artifacts"][0]["workflow_run"]["id"] = RUN + 1
    elif defect == "wrong-artifact-head":
        artifacts["artifacts"][0]["workflow_run"]["head_sha"] = "0" * 40
    elif defect == "expired":
        artifacts["artifacts"][0]["expired"] = True
    elif defect == "duplicate-artifact":
        artifacts["artifacts"].append(copy.deepcopy(artifacts["artifacts"][0]))
        artifacts["total_count"] = 2
    elif defect == "truncated-artifacts":
        artifacts["total_count"] = 2


@pytest.mark.parametrize(
    "defect",
    [
        "none",
        "wrong-artifact-run",
        "wrong-artifact-head",
        "expired",
        "duplicate-artifact",
        "truncated-artifacts",
        "unreviewed-source",
        "run-changed",
        "extra-archive-file",
    ],
)
def test_verification_uses_unique_same_run_artifact_reviewed_sources_and_terminal_refetch(defect):
    data = evidence()
    blobs = {path: f"source {path}".encode() for path in PINS}
    pins = {path: hashlib.sha256(blob).hexdigest() for path, blob in blobs.items()}
    data["proof"]["sources"] = pins
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr(candidate.PROOF_FILE, json.dumps(data["proof"]))
        if defect == "extra-archive-file":
            zipped.writestr("unexpected.json", "{}")
    calls = []

    def get(path):
        calls.append(path)
        mapping = {
            f"actions/runs/{RUN}": data["run"],
            **_job_pages(1, data["jobs"]),
            f"actions/runs/{RUN}/artifacts?per_page=100": {
                "total_count": 1,
                "artifacts": [
                    {
                        "id": 10,
                        "name": candidate.ARTIFACT,
                        "expired": False,
                        "created_at": "2026-01-01T00:05:00Z",
                        "workflow_run": {"id": RUN, "head_sha": HEAD},
                    }
                ],
            },
            f"pulls/{PR}": data["pr"],
            f"commits/{HEAD}": data["head"],
            f"commits/{MERGE}": data["source"],
            **{
                f"contents/{path}?ref={MERGE}": {
                    "type": "file",
                    "encoding": "base64",
                    "content": base64.b64encode(blob).decode(),
                }
                for path, blob in blobs.items()
            },
        }
        if defect == "run-changed" and path == f"actions/runs/{RUN}" and calls.count(path) > 1:
            return data["run"] | {"run_attempt": 2}
        artifacts = mapping[f"actions/runs/{RUN}/artifacts?per_page=100"]
        _alter_artifact_inventory(artifacts, defect)
        if defect == "unreviewed-source" and path.startswith("contents/"):
            return mapping[path] | {"content": base64.b64encode(b"different source").decode()}
        return mapping[path]

    if defect != "none":
        with pytest.raises(candidate.CandidateError, match=r".+"):
            candidate.verify(get, lambda _: archive.getvalue(), candidate.ExpectedCandidate(RUN, PR, HEAD, TREE), pins)
        return
    result = candidate.verify(get, lambda _: archive.getvalue(), candidate.ExpectedCandidate(RUN, PR, HEAD, TREE), pins)
    assert result["job_count"] == 86
    assert calls.count(f"actions/runs/{RUN}") == 2


@pytest.mark.parametrize(
    "defect", ["none", "rerun", "duplicate", "competing-rerun", "attempt-4", "wrong-head", "missing", "truncated"]
)
def test_discovery_never_samples_a_later_green_or_retries_failed_heads(defect):
    run = evidence()["run"]
    rows = [run]
    if defect == "duplicate":
        rows.append(run | {"id": RUN + 1})
    elif defect == "rerun":
        rows[0] = run | {"run_attempt": 2}
    elif defect == "competing-rerun":
        rows.append(run | {"id": RUN + 1, "run_attempt": 2})
    elif defect == "attempt-4":
        rows[0] = run | {"run_attempt": 4}
    elif defect == "wrong-head":
        rows[0] = run | {"head_sha": "0" * 40}
    elif defect in ("missing", "truncated"):
        rows = []
    payload = {"total_count": 1 if defect == "truncated" else len(rows), "workflow_runs": rows}
    if defect not in ("none", "rerun"):
        with pytest.raises(candidate.CandidateError, match=r".+"):
            candidate.discover(lambda _: payload, HEAD)
    else:
        assert candidate.discover(lambda _: payload, HEAD) == RUN


def _fake_open_release_pr(tmp_path, payload, search_path):
    fixture_bin = tmp_path / "bin"
    fixture_bin.mkdir()
    gh = fixture_bin / "gh"
    gh.write_text("#!/bin/sh\ncat " + shlex.quote(str(tmp_path / "open-prs.json")) + "\n")
    gh.chmod(0o700)
    (tmp_path / "open-prs.json").write_text(json.dumps([payload["pull_request"]]))
    return os.pathsep.join((str(fixture_bin), search_path))


@pytest.mark.parametrize("event", ["pull_request", "workflow_dispatch"])
def test_recorder_binds_real_git_tree_and_exact_project_version(tmp_path, monkeypatch, event):
    monkeypatch.chdir(tmp_path)
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)

    def git(*args):
        return subprocess.run(
            ["git", *args], capture_output=True, text=True, check=True, timeout=process_hang()
        ).stdout.strip()

    git("init", "--quiet")
    git("config", "user.name", "Example Maintainer")
    git("config", "user.email", "maintainer@example.invalid")
    for source in (candidate.WORKFLOW, candidate.RECORDER):
        path = tmp_path / source
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text((ROOT / source).read_text())
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "0.9.16"\n')
    git("add", ".")
    git("commit", "--quiet", "-m", "chore: initialize fixture")
    base = git("rev-parse", "HEAD")
    git("update-ref", "refs/remotes/origin/main", base)
    git("switch", "--quiet", "-c", "release/v0.9.18")
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "0.9.18"\n')
    git("commit", "--quiet", "-a", "-m", "chore(release): v0.9.18")
    head = git("rev-parse", "HEAD")
    tree = git("rev-parse", "HEAD^{tree}")
    payload = {"pull_request": pr()}
    payload["pull_request"]["head"]["sha"] = head
    payload["pull_request"]["base"]["sha"] = base
    if event == "pull_request":
        git("switch", "--quiet", "--detach", base)
        git("merge", "--quiet", "--no-ff", "--no-edit", "release/v0.9.18")
    event_path = tmp_path / "event.json"
    event_path.write_text(json.dumps(payload))
    for key, value in {
        "GITHUB_REPOSITORY": candidate.REPOSITORY,
        "GITHUB_EVENT_NAME": event,
        "GITHUB_REF_NAME": "release/v0.9.18",
        "GITHUB_REF": f"refs/pull/{PR}/merge" if event == "pull_request" else "refs/heads/release/v0.9.18",
        "GITHUB_EVENT_PATH": str(event_path),
        "GITHUB_SHA": git("rev-parse", "HEAD"),
        "GITHUB_RUN_ID": str(RUN),
        "GITHUB_RUN_ATTEMPT": "1",
    }.items():
        monkeypatch.setenv(key, value)
    # Execute the literal workflow commands with no dependency cache or uv resolution.
    workflow = (ROOT / candidate.WORKFLOW).read_text()
    cold = tmp_path / "cold"
    cold.mkdir()
    output = tmp_path / "outputs"
    env = {key: value for key, value in os.environ.items() if key.startswith("GITHUB_")}
    env.update(
        PATH=_fake_open_release_pr(tmp_path, payload, os.environ["PATH"]),
        HOME=str(cold),
        UV_CACHE_DIR=str(cold / "uv"),
        UV_FROZEN="1",
        GITHUB_OUTPUT=str(output),
        GIT_CONFIG_GLOBAL=os.devnull,
    )
    for script in ("scripts/release_candidate.py select", "scripts/release_candidate.py record"):
        line = next(
            line.strip()[5:] for line in workflow.splitlines() if line.strip().startswith("run: ") and script in line
        )
        argv = shlex.split(line.replace('"$GITHUB_OUTPUT"', str(output)))
        assert argv[:2] == ["python3", "-I"]
        subprocess.run(argv, cwd=tmp_path, env=env, check=True, capture_output=True, text=True, timeout=process_hang())
    assert output.read_text() == "full_release=true\nfull_matrix=true\nfocused_release=false\n"
    assert json.loads((tmp_path / "reports/release-candidate.json").read_text())["tree"] == tree
    assert not (cold / "uv").exists()
    result = candidate.record(tmp_path)
    assert result["head"] == head
    assert result["base"] == base
    assert result["tree"] == tree
    assert result["event"] == event
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "0.9.19"\n')
    with pytest.raises(candidate.CandidateError, match="project version differs"):
        candidate.record(tmp_path)


def test_source_artifact_duplicate_json_fields_are_refused():
    with pytest.raises(candidate.CandidateError, match="duplicate"):
        json.loads('{"head": "first", "head": "second"}', object_pairs_hook=candidate.unique_object)


@pytest.mark.parametrize("defect", ["changed-count", "duplicate-id", "excess-count"])
def test_job_pagination_never_infers_a_complete_inventory_from_partial_or_repeated_pages(defect):
    calls = []

    def get(path):
        calls.append(path)
        if len(calls) == 1:
            return {"total_count": 31, "jobs": [{"id": n} for n in range(1, 31)]}
        return {
            "total_count": 32 if defect == "changed-count" else 31,
            "jobs": [{"id": 30 if defect == "duplicate-id" else 31}] * (2 if defect == "excess-count" else 1),
        }

    with pytest.raises(candidate.CandidateError, match=r".+"):
        candidate.job_inventory(get, RUN)


def _lane(*names_and_conclusions):
    return [
        {
            "id": 900 + index,
            "name": name,
            "run_id": RUN,
            "run_attempt": 1,
            "head_sha": HEAD,
            "status": "completed",
            "conclusion": conclusion,
            "runner_id": 900 + index,
            "steps": [{"conclusion": conclusion}],
        }
        for index, (name, conclusion) in enumerate(names_and_conclusions)
    ]


@pytest.mark.parametrize(
    "lane",
    [
        [
            ("Quarantine registry", "success"),
            ("Quarantine plan", "success"),
            ("Quarantine (${{ matrix.os }})", "skipped"),
        ],
        [
            ("Quarantine registry", "success"),
            ("Quarantine plan", "success"),
            ("Quarantine (ubuntu-24.04)", "success"),
            ("Quarantine (macos-latest)", "failure"),
        ],
        [
            ("Quarantine registry", "success"),
            ("Quarantine plan", "success"),
            ("Quarantine (ubuntu-24.04)", "cancelled"),
            ("Quarantine (macos-latest)", "success"),
        ],
    ],
)
def test_the_quarantine_lane_never_refuses_a_candidate_but_its_registry_check_must_pass(lane):
    value = evidence()
    required = len(value["jobs"])
    value["jobs"] += _lane(*lane)
    assert validate(value)["job_count"] == required


@pytest.mark.parametrize("defect", ["registry-failed", "missing-os", "rerun", "idle-ran", "duplicate"])
def test_an_incomplete_or_rerun_quarantine_lane_is_refused(defect):
    lane = [
        ("Quarantine registry", "failure" if defect == "registry-failed" else "success"),
        ("Quarantine plan", "success"),
        ("Quarantine (ubuntu-24.04)", "success"),
        ("Quarantine (macos-latest)", "success"),
    ]
    if defect == "missing-os":
        lane.pop()
    if defect == "idle-ran":
        lane[2:] = [("Quarantine (${{ matrix.os }})", "success")]
    if defect == "duplicate":
        lane.append(lane[-1])
    value = evidence()
    value["jobs"] += _lane(*lane)
    if defect == "rerun":
        value["jobs"][-1]["run_attempt"] = 2
    with pytest.raises(candidate.CandidateError, match="quarantine lane"):
        validate(value)


@pytest.mark.parametrize("conclusion", ["success", "failure", "skipped", "cancelled"])
def test_the_browser_journey_never_refuses_a_candidate_in_its_first_release(conclusion):
    """9h8l: the hosted Xvfb journey runs on candidates without blocking them until it is made required."""
    value = evidence()
    required = len(value["jobs"])
    value["jobs"] += _lane(("Browser journey (Xvfb)", conclusion))
    assert validate(value)["job_count"] == required


@pytest.mark.parametrize("defect", ["rerun", "duplicate", "foreign-head"])
def test_a_rerun_duplicated_or_foreign_browser_journey_is_refused(defect):
    value = evidence()
    value["jobs"] += _lane(*[("Browser journey (Xvfb)", "success")] * (2 if defect == "duplicate" else 1))
    if defect == "rerun":
        value["jobs"][-1]["run_attempt"] = 2
    if defect == "foreign-head":
        value["jobs"][-1]["head_sha"] = "f" * 40
    with pytest.raises(candidate.CandidateError, match="browser journey"):
        validate(value)


@pytest.mark.parametrize("event", ["pull_request", "workflow_dispatch"])
def test_candidate_demands_exactly_the_python_3_15_test_cells(event):
    names = {name for name in candidate.expected_jobs(event) if name.startswith("Test (")}
    assert names == {
        f"Test (ubuntu-24.04, Python 3.15, {level})"
        for level in (*(f"unit-{n}" for n in range(1, 7)), *(f"integration-{n}" for n in range(1, 7)))
    }
    # The Mac's unit, integration and macOS-only tests are one job, its suites two more.
    assert set(candidate.MAC_JOBS) <= set(candidate.expected_jobs(event))


@pytest.mark.parametrize("event", ["pull_request", "workflow_dispatch"])
def test_candidates_expect_the_macos_main_dispatch_job_skipped(event):
    """A candidate never dispatches the coalesced macOS main run; only a push to main does."""
    jobs = yaml.safe_load((ROOT / candidate.WORKFLOW).read_text(encoding="utf-8"))["jobs"]
    assert candidate.expected_jobs(event)[jobs["macos-main"]["name"]] == "skipped"


@pytest.mark.parametrize("event", ["pull_request", "workflow_dispatch"])
def test_postmerge_read_requires_the_same_squash_and_tested_base_and_preserves_open_pr_rules(event):
    data = evidence(event)
    squash = "9" * 40
    data["pr"].update(state="closed", merged=True, merge_commit_sha=squash)
    with pytest.raises(candidate.CandidateError, match="release PR"):
        validate(data)
    expected = candidate.ExpectedCandidate(RUN, PR, HEAD, TREE, merged=(squash, BASE))
    assert candidate.validate(data, expected, PINS)["source_commit"] == (MERGE if event == "pull_request" else HEAD)
    with pytest.raises(candidate.CandidateError, match="release base"):
        candidate.validate(data, candidate.ExpectedCandidate(RUN, PR, HEAD, TREE, merged=(squash, "8" * 40)), PINS)
    data["pr"]["merge_commit_sha"] = "7" * 40
    with pytest.raises(candidate.CandidateError, match="release PR"):
        candidate.validate(data, expected, PINS)


FLAKY = "macOS tests"
ELECTRON = candidate.MAC_APPS
STARTS = {1: "2026-01-01T00:00:00Z", 2: "2026-01-01T00:20:00Z", 3: "2026-01-01T00:40:00Z"}


def rerun(attempts=2, red=(FLAKY, "CI OK"), still_red=False):
    """A run whose `red` jobs failed on every attempt but the last; the last attempt reruns only them."""
    value = evidence()
    final = value["run"] | {"run_attempt": attempts, "run_started_at": STARTS[attempts]}
    final["updated_at"] = "2026-01-01T00:59:00Z"
    original = copy.deepcopy(value["jobs"])
    history = {}
    for number in range(1, attempts + 1):
        rows = []
        for job in original:
            row = job | {"id": job["id"] + 1000 * number, "run_attempt": number}
            if job["name"] in red and number > 1:
                row |= {
                    "runner_id": job["id"] + 1000 * number,
                    "started_at": f"2026-01-01T00:{20 * number - 19:02}:00Z",
                    "completed_at": f"2026-01-01T00:{20 * number - 11:02}:00Z",
                }
            if job["name"] in red and (number < attempts or still_red):
                row["conclusion"] = "failure"
            rows.append(row)
        history[number] = rows
    value["run"] = final
    value["jobs"] = history.pop(attempts)
    value["attempts"] = {
        number: {
            "run": final | {"run_attempt": number, "conclusion": "failure", "run_started_at": STARTS[number]},
            "jobs": rows,
        }
        for number, rows in history.items()
    }
    return value


def test_a_green_rerun_attempt_of_the_same_run_is_accepted_with_its_provenance():
    result = validate(rerun())
    assert result["run_attempt"] == 2
    assert result["reruns"] == [
        {"job": "CI OK", "attempt": 2, "first_conclusion": "failure"},
        {"job": FLAKY, "attempt": 2, "first_conclusion": "failure"},
    ]
    assert result["job_count"] == 86
    assert validate(evidence())["reruns"] == []


def test_a_third_attempt_records_each_jobs_executing_attempt():
    result = validate(rerun(attempts=3))
    assert result["run_attempt"] == 3
    assert {row["job"]: row["attempt"] for row in result["reruns"]} == {"CI OK": 3, FLAKY: 3}


def _four_attempts(value):
    value.update(rerun(attempts=3))
    value["run"]["run_attempt"] = 4
    value["jobs"] = [job | {"run_attempt": 4} for job in value["jobs"]]
    value["attempts"][3] = {"run": value["run"] | {"run_attempt": 3, "conclusion": "failure"}, "jobs": []}


def _repeat_passed_job(value):
    job = next(job for job in value["jobs"] if job["name"] == "Build")
    job.update(started_at="2026-01-01T00:21:00Z", completed_at="2026-01-01T00:22:00Z")


def test_a_rerun_that_repeated_a_passed_job_counts_and_records_it():
    value = rerun()
    _repeat_passed_job(value)
    rows = {row["job"]: row for row in validate(value)["reruns"]}
    assert rows["Build"] == {"job": "Build", "attempt": 2, "first_conclusion": "success"}


RERUN_DEFECTS = {
    "still-red": lambda value: None,
    "attempt-4": _four_attempts,
    "missing-attempt": lambda value: value.pop("attempts"),
    "earlier-green": lambda value: value["attempts"][1]["run"].update(conclusion="success"),
    "earlier-other-head": lambda value: value["attempts"][1]["run"].update(head_sha="0" * 40),
    "earlier-other-run": lambda value: value["attempts"][1]["run"].update(id=RUN + 1),
    "job-other-head": lambda value: value["attempts"][1]["jobs"][0].update(head_sha="0" * 40),
    "renamed-job": lambda value: value["attempts"][1]["jobs"][0].update(name="Another job"),
    "rerun-before-attempt": lambda value: value["run"].update(run_started_at="2026-01-01T00:30:00Z"),
    "proof-attempt": lambda value: value["proof"].update(run_attempt=2),
    "tree": lambda value: value["proof"].update(tree="0" * 40),
    "head": lambda value: value["run"].update(head_sha="0" * 40),
}


@pytest.mark.parametrize(
    ("defect", "reason"),
    [
        ("still-red", "candidate is not completed successfully|candidate job failed"),
        ("attempt-4", "first 3 attempts"),
        ("missing-attempt", "lacks the evidence of an earlier attempt"),
        ("earlier-green", "not a failed attempt of the same run and head"),
        ("earlier-other-head", "not a failed attempt of the same run and head"),
        ("earlier-other-run", "not a failed attempt of the same run and head"),
        ("job-other-head", "unbound or incomplete job"),
        ("renamed-job", "different job inventory"),
        ("rerun-before-attempt", "outside its attempt"),
        ("proof-attempt", "recorded by its job's executing attempt"),
        ("tree", "source artifact differs"),
        ("head", "not the exact expected head"),
    ],
)
def test_a_rerun_is_refused_unless_every_job_is_green_on_the_same_run_head_and_tree(defect, reason):
    value = rerun(still_red=defect == "still-red")
    RERUN_DEFECTS[defect](value)
    with pytest.raises(candidate.CandidateError, match=reason):
        validate(value)


def _serve(value, artifacts):
    """The GitHub reads verify() makes for `value`, with the given artifact listing."""
    blobs = {path: f"source {path}".encode() for path in PINS}
    pins = {path: hashlib.sha256(blob).hexdigest() for path, blob in blobs.items()}
    value["proof"]["sources"] = pins
    final = value["run"]["run_attempt"]
    mapping = {
        f"actions/runs/{RUN}": value["run"],
        **_job_pages(final, value["jobs"]),
        f"actions/runs/{RUN}/artifacts?per_page=100": {"total_count": len(artifacts), "artifacts": artifacts},
        f"pulls/{PR}": value["pr"],
        f"commits/{HEAD}": value["head"],
        f"commits/{MERGE}": value["source"],
        **{
            f"contents/{path}?ref={MERGE}": {
                "type": "file",
                "encoding": "base64",
                "content": base64.b64encode(blob).decode(),
            }
            for path, blob in blobs.items()
        },
    }
    for number, attempt in value.get("attempts", {}).items():
        mapping[f"actions/runs/{RUN}/attempts/{number}"] = attempt["run"]
        mapping |= _job_pages(number, attempt["jobs"])
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr(candidate.PROOF_FILE, json.dumps(value["proof"]))
    return mapping.__getitem__, lambda _: archive.getvalue(), pins


def _artifact(identity, name, created):
    return {
        "id": identity,
        "name": name,
        "expired": False,
        "created_at": created,
        "digest": f"sha256:{identity:064}",
        "workflow_run": {"id": RUN, "head_sha": HEAD},
    }


def test_a_rerun_build_job_binds_the_artifacts_of_its_latest_successful_attempt():
    value = rerun(red=(ELECTRON, candidate.SOURCE_JOB, "CI OK"))
    value["proof"]["run_attempt"] = 2
    artifacts = [
        _artifact(10, candidate.ARTIFACT, "2026-01-01T00:05:00Z"),
        _artifact(11, candidate.ARTIFACT, "2026-01-01T00:25:00Z"),
        _artifact(20, "release-desktop-macos-arm64", "2026-01-01T00:05:00Z"),
        _artifact(21, "release-desktop-macos-arm64", "2026-01-01T00:25:00Z"),
        _artifact(30, "notifier", "2026-01-01T00:25:00Z"),
    ]
    get, download, pins = _serve(value, artifacts)
    result = candidate.verify(get, download, candidate.ExpectedCandidate(RUN, PR, HEAD, TREE), pins)
    assert result["run_attempt"] == 2
    assert result["artifacts"] == {
        candidate.ARTIFACT: {"id": 11, "job": candidate.SOURCE_JOB, "attempt": 2},
        "release-desktop-macos-arm64": {"id": 21, "digest": f"sha256:{21:064}", "job": ELECTRON, "attempt": 2},
        "notifier": {"id": 30, "digest": f"sha256:{30:064}", "job": ELECTRON, "attempt": 2},
    }
    assert {row["job"] for row in result["reruns"]} == {ELECTRON, candidate.SOURCE_JOB, "CI OK"}
    # Only the earlier attempt's upload: the rerun job produced nothing the candidate can bind.
    get, download, pins = _serve(value, [artifacts[1], artifacts[2], artifacts[4]])
    with pytest.raises(candidate.CandidateError, match="release-desktop-macos-arm64 artifact"):
        candidate.verify(get, download, candidate.ExpectedCandidate(RUN, PR, HEAD, TREE), pins)


def test_verification_refuses_a_fourth_attempt_before_reading_its_jobs():
    value = rerun(attempts=3)
    value["run"]["run_attempt"] = 4
    get, download, pins = _serve(value, [])
    with pytest.raises(candidate.CandidateError, match="first 3 attempts"):
        candidate.verify(get, download, candidate.ExpectedCandidate(RUN, PR, HEAD, TREE), pins)


def test_a_competing_run_on_the_same_head_is_never_substituted():
    value = rerun()
    with pytest.raises(candidate.CandidateError, match="competing run"):
        candidate.validate(value, candidate.ExpectedCandidate(RUN + 1, PR, HEAD, TREE), PINS)


@pytest.mark.parametrize("conclusion", ["skipped", "cancelled"])
def test_a_matrix_the_earlier_attempt_never_expanded_counts_as_not_run(conclusion):
    placeholder = {"name": "Consumer (${{ matrix.name }})", "conclusion": conclusion}
    earlier = {"Build": {"name": "Build"}, placeholder["name"]: placeholder}
    names = {"Build", "Consumer (heinzel-clock)", "Consumer (heinzel-zoom)"}
    found = candidate.attempt_inventory(earlier, names)
    assert set(found) == names
    assert found["Consumer (heinzel-clock)"] == {}


@pytest.mark.parametrize(
    "earlier",
    [
        {"Build": {}},  # an absent job with no unexpanded matrix
        {"Build": {}, "Consumer (${{ matrix.name }})": {"conclusion": "success"}},
        {"Build": {}, "Other (${{ matrix.name }})": {"conclusion": "skipped"}},
        {"Build": {}, "Consumer (heinzel-clock)": {}, "Consumer (heinzel-zoom)": {}, "Extra": {}},
    ],
)
def test_any_other_inventory_difference_refuses(earlier):
    names = {"Build", "Consumer (heinzel-clock)", "Consumer (heinzel-zoom)"}
    with pytest.raises(candidate.CandidateError, match="different job inventory"):
        candidate.attempt_inventory(earlier, names)


@pytest.mark.parametrize("stamp", ["2026-12-14T01:02:03Z", "2026-12-14T01:02:03+00:00"])
def test_a_github_utc_timestamp_is_read_on_every_python_a_runner_may_have(stamp):
    """Python before 3.11 reads no "Z" suffix; the signing policy loads this module with the runner's python3."""
    moment = candidate.moment(stamp)
    assert moment.isoformat() == "2026-12-14T01:02:03+00:00"
    assert moment.utcoffset().total_seconds() == 0
    assert candidate.moment("2026-12-14T01:02:03Z") < candidate.moment("2026-12-14T01:02:04Z")
    with pytest.raises(candidate.CandidateError, match="timestamp missing"):
        candidate.moment(None)


# ------------------------------------------------------------------ the focused inventory of a release-bump rc
RC = "0.9.18rc1"
BUMP = {"pyproject.toml": "modified", "uv.lock": "modified", "CHANGELOG.md": "modified"}
OLD = "0.9.17"
RELEASE_FILES = {
    "pyproject.toml": (
        '[project]\nname = "heinzel"\nversion = "{v}"\ndependencies = [\n    "croniter>=6.0",\n]\n\n'
        '[tool.bumpversion]\ncurrent_version = "{v}"\n'
    ),
    "uv.lock": (
        '[[package]]\nname = "croniter"\nversion = "6.0.0"\n\n'
        '[[package]]\nname = "heinzel"\nversion = "{v}"\nsource = {{ editable = "." }}\n'
    ),
    "CHANGELOG.md": "# Changelog\n\n## {v}\n",
    "agent-skills/.claude-plugin/plugin.json": '{{\n  "name": "heinzel",\n  "version": "{v}",\n  "homepage": "x"\n}}\n',
    "scripts/acceptance/run_acceptance.py": 'FOREGROUND_UI = {{\n    "0.9.16": ("ui", "serve"),\n{line}}}\n',
}
"""The release files of an rc bump from OLD to RC, in the shape of v0.9.99rc16 (31a37952)."""


def release_text(path, version, line=None):
    """`path` at `version`: run_acceptance.py gains its mapping line from RC on."""
    if path == candidate.ACCEPTANCE and line is None:
        line = f'    "{version}": ("ui", "serve"),\n' if version != OLD else ""
    return RELEASE_FILES[path].format(v=version, line=line or "")


def release_blobs(head=HEAD, **after):
    """`blob(path, ref)` of a bump: OLD everywhere but at `head`, where `after` overrides a file's new text."""
    return lambda path, ref: after.get(path, release_text(path, RC)) if ref == head else release_text(path, OLD)


def _contents(text):
    return {"type": "file", "encoding": "base64", "content": base64.b64encode(text.encode()).decode()}


def focused_evidence(event="pull_request", version=RC, jobs="focused", scope=BUMP):
    """A candidate of `version` whose run shows the focused (or full) inventory, with its diff to the base."""
    value = evidence(event)
    value["pr"]["title"] = f"chore(release): v{version}"
    value["pr"]["head"]["ref"] = value["run"]["head_branch"] = f"release/v{version}"
    value["proof"]["version"] = version
    inventory = candidate.focused_jobs(event) if jobs == "focused" else candidate.expected_jobs(event)
    template = value["jobs"][0]
    value["jobs"] = [
        template
        | {"id": index, "name": name, "conclusion": conclusion, "runner_id": index if conclusion == "success" else 0}
        for index, (name, conclusion) in enumerate(sorted(inventory.items()), 1)
    ]
    value["scope"] = None if scope is None else dict(scope)
    return value


@pytest.mark.parametrize("event", ["pull_request", "workflow_dispatch"])
def test_an_rc_of_the_release_bump_alone_is_admitted_on_the_focused_inventory(event):
    result = validate(focused_evidence(event))
    assert result["inventory"] == "focused"
    assert result["job_count"] == len(candidate.focused_jobs(event))
    names = set(candidate.focused_jobs(event))
    assert {"Build", *candidate.UNIT_CELLS, candidate.SOURCE_JOB, candidate.MAC_APPS, "CI OK"} <= names
    assert "Upgrade in place (published to candidate, Linux)" in names


@pytest.mark.parametrize(
    "scope",
    [
        BUMP | {"src/heinzel/kernel/_kernel.py": "modified"},  # any other file
        BUMP | {"CHANGELOG.md": "added"},  # a release file not modified in place
        {"pyproject.toml": "modified", "CHANGELOG.md": "modified"},  # no lock change: no release bump
        {},
        None,  # the diff was never read
    ],
)
def test_an_rc_with_any_other_change_needs_the_full_inventory(scope):
    with pytest.raises(candidate.CandidateError, match="missing, extra or short-matrix"):
        validate(focused_evidence(scope=scope))
    assert "inventory" not in validate(focused_evidence(jobs="full", scope=scope))


@pytest.mark.parametrize("event", ["pull_request", "workflow_dispatch"])
def test_a_final_is_never_admitted_on_the_focused_inventory(event):
    """Finals keep the full inventory: a focused run of a final, release bump alone or not, is refused."""
    with pytest.raises(candidate.CandidateError, match="missing, extra or short-matrix"):
        validate(focused_evidence(event, version="0.9.18"))
    assert "inventory" not in validate(focused_evidence(event, version="0.9.18", jobs="full"))
    assert len(candidate.expected_jobs(event)) == 86  # the full inventory is unchanged


def test_a_focused_candidate_still_binds_its_exact_tree():
    value = focused_evidence()
    value["head"]["commit"]["tree"]["sha"] = "9" * 40
    with pytest.raises(candidate.CandidateError, match="tree differs"):
        validate(value)


@pytest.mark.parametrize("event", ["pull_request", "workflow_dispatch"])
def test_the_focused_inventory_names_every_full_job_once(event):
    full, focused = candidate.expected_jobs(event), candidate.focused_jobs(event)
    success = {name for name, conclusion in focused.items() if conclusion == "success"}
    assert success <= {name for name, conclusion in full.items() if conclusion == "success"}
    assert success == candidate.FOCUSED_SUCCESS | (
        {"Conventional commits", "Dependency review", "Sonar ratings", "Sonar scan"}
        if event == "pull_request"
        else set()
    )
    templates = set(candidate.SKIPPED_MATRICES.values())
    for name in full:
        if name.startswith("Test (") and name not in candidate.UNIT_CELLS:
            assert name not in focused  # the integration cells are excluded from the matrix
        elif name not in success:
            prefix = next((p for p in candidate.SKIPPED_MATRICES if name.startswith(p)), None)
            assert focused[candidate.SKIPPED_MATRICES[prefix] if prefix else name] == "skipped"
    assert templates <= set(focused)


def test_the_release_scope_and_skipped_matrix_names_match_their_owners(monkeypatch):
    chain = candidate.sibling("release_chain")
    assert candidate.RELEASE_SCOPE == chain.RELEASE_SCOPE
    monkeypatch.syspath_prepend(str(ROOT))
    from scripts import focused_gate

    assert set(candidate.SKIPPED_MATRICES.values()) <= set(focused_gate.SKIPPED_TEMPLATES.values())


def _compare(status="ahead", behind=0, scope=BUMP):
    files = [{"filename": name, "status": state} for name, state in scope.items()]
    return {"status": status, "behind_by": behind, "files": files}


@pytest.mark.parametrize("base", ["green", "red"])
def test_verify_reads_the_release_diff_and_holds_a_focused_base_to_main(monkeypatch, base):
    value = focused_evidence()
    value.pop("scope")
    artifacts = [_artifact(10, candidate.ARTIFACT, "2026-01-01T00:05:00Z")]
    serve, download, pins = _serve(value, artifacts)
    reads = []

    def get(path):
        reads.append(path)
        if path.startswith("contents/") and path.split("?")[0].removeprefix("contents/") in RELEASE_FILES:
            name, ref = path.removeprefix("contents/").split("?ref=")
            return _contents(release_blobs()(name, ref))
        return _compare() if path == f"compare/{BASE}...{HEAD}" else serve(path)

    checked = []

    def focused_base(_get, _download, parent):
        checked.append(parent)
        if base == "red":
            message = "main is red at the base"
            raise candidate.CandidateError(message)

    monkeypatch.setattr(candidate, "focused_base", focused_base)
    expected = candidate.ExpectedCandidate(RUN, PR, HEAD, TREE)
    if base == "red":
        with pytest.raises(candidate.CandidateError, match="red"):
            candidate.verify(get, download, expected, pins)
    else:
        assert candidate.verify(get, download, expected, pins)["inventory"] == "focused"
    assert checked == [BASE]
    assert f"compare/{BASE}...{HEAD}" in reads


@pytest.mark.parametrize(
    "compare", [_compare(status="diverged"), _compare(behind=1), _compare(scope={}), {"files": None}]
)
def test_verify_refuses_an_unbound_release_diff(monkeypatch, compare):
    value = focused_evidence()
    value.pop("scope")
    serve, download, pins = _serve(value, [_artifact(10, candidate.ARTIFACT, "2026-01-01T00:05:00Z")])
    monkeypatch.setattr(candidate, "focused_base", lambda *_: None)
    with pytest.raises(candidate.CandidateError, match="release diff"):
        candidate.verify(
            lambda path: compare if path.startswith("compare/") else serve(path),
            download,
            candidate.ExpectedCandidate(RUN, PR, HEAD, TREE),
            pins,
        )


def test_verify_of_a_full_run_reads_no_release_diff_and_no_base():
    value = focused_evidence(jobs="full")
    value.pop("scope")
    serve, download, pins = _serve(value, [_artifact(10, candidate.ARTIFACT, "2026-01-01T00:05:00Z")])
    result = candidate.verify(serve, download, candidate.ExpectedCandidate(RUN, PR, HEAD, TREE), pins)
    assert "inventory" not in result  # the mapping has no compare: a read would raise KeyError


PARENT = "5" * 40
ANCESTOR = "6" * 40
DOCS_ONLY_PUSH = (
    "Main batch admission",
    "Secret scan",
    "Changed paths",
    "Quarantine registry",
    "Dispatch the coalesced macOS main run",
    "Plugin SDK candidate",
    "Plugin template",
    "Sonar ratings",
    "Upgrade in place (published to candidate, Linux)",
    "CI OK",
)
"""The ten successes of main's real prose-only push run 49129098266 (811d61bb): every test and coverage job skipped."""


def _jobs(passed, skipped=()):
    rows = [{"name": name, "conclusion": "success"} for name in passed]
    rows += [{"name": name, "conclusion": "skipped"} for name in skipped]
    return {"total_count": len(rows), "jobs": [row | {"id": index} for index, row in enumerate(rows, 1)]}


FULL_PUSH = _jobs([*candidate.FULL_MAIN_PUSH, "CI OK"])
FULL_MACOS = _jobs([*candidate.FULL_MAIN_MACOS, "CI OK"])
DOCS_PUSH = _jobs(DOCS_ONLY_PUSH, candidate.FULL_MAIN_PUSH)
DOCS_MACOS = _jobs(["CI OK"], candidate.FULL_MAIN_MACOS)


def _main(
    push=("completed", "success", 1),
    macos=("completed", "success", 1),
    push_jobs=FULL_PUSH,
    macos_jobs=FULL_MACOS,
    ancestor=None,
):
    """A GitHub where `PARENT` is main's head with the given push run and macOS lane (None: none ran).

    `ancestor`: the push run of PARENT's parent ANCESTOR, a code commit with a full workload (None: no parent).
    """
    runs = {PARENT: [], ANCESTOR: []}
    jobs = {}
    rows = [(PARENT, "push", push, push_jobs, 2), (PARENT, "macos", macos, macos_jobs, 3)]
    if ancestor is not None:
        rows.append((ANCESTOR, "push", ancestor, FULL_PUSH, 1))
    for sha, kind, state, inventory, number in rows:
        if state is None:
            continue
        status, conclusion, attempt = state
        jobs[number] = inventory
        runs[sha].append(
            {
                "id": number,
                "run_attempt": attempt,
                "status": status,
                "conclusion": conclusion if status == "completed" else None,
                "event": "push" if kind == "push" else "workflow_dispatch",
                "display_title": f"CI macOS main {sha}" if kind == "macos" else "ci",
                "head_sha": sha,
                "head_branch": "main",
                "path": candidate.WORKFLOW,
                "head_repository": {"full_name": candidate.REPOSITORY},
            }
        )

    answers = {"branches/main": {"commit": {"sha": PARENT}}}
    for sha, listed in runs.items():
        parents = [{"sha": ANCESTOR}] if sha == PARENT and ancestor is not None else []
        answers[f"commits/{sha}"] = {"sha": sha, "commit": {"tree": {"sha": TREE}}, "parents": parents}
        answers[f"runs:{sha}"] = {"total_count": len(listed), "workflow_runs": listed}

    def read(path):
        if path.startswith("actions/workflows/ci.yml/runs?head_sha="):
            return answers[f"runs:{path.split('=')[1].split('&')[0]}"]
        if "/jobs?" in path:
            return jobs[int(path.split("/")[2])]
        if path.startswith("contents/"):
            return {}  # no recorder at main: only the base's own push run counts
        return answers[path]

    return read


def test_a_base_with_its_own_green_push_run_and_macos_lane_is_admitted():
    candidate.focused_base(_main(), lambda _: b"", PARENT)
    candidate.focused_base(_main(ancestor=("completed", "success", 1)), lambda _: b"", PARENT)


@pytest.mark.parametrize(
    "runs",
    [
        {"push": None},  # untested: no push run
        {"push": ("completed", "failure", 2)},  # red push run after its retry
        {"macos": None},  # the macOS lane never ran on the base
        {"macos": ("completed", "failure", 2)},  # red macOS lane
        {"macos": ("completed", "failure", 1)},  # red first attempt: its retry is due
        {"macos": ("in_progress", None, 1)},  # still running
    ],
)
def test_an_untested_or_red_base_refuses_the_focused_inventory(runs):
    with pytest.raises(candidate.CandidateError, match=PARENT[:9]):
        candidate.focused_base(_main(**runs), lambda _: b"", PARENT)


@pytest.mark.parametrize(
    "ancestor",
    [
        None,  # a prose-only base on its own
        ("completed", "failure", 2),  # the review's reproduction: a code commit red after its retry under it
        ("in_progress", None, 1),  # the code commit under it still running
        ("completed", "success", 1),  # even a green code commit under it: the base's own runs must be full
    ],
)
def test_a_prose_only_base_whose_push_run_skipped_the_workload_is_refused(ancestor):
    """F1: a docs-only main commit passes `CI OK` with every test and coverage job skipped (run 49129098266); its
    verdict is `pass` and `red` never looks below it, so only the full-workload rule refuses it."""
    read = _main(push_jobs=DOCS_PUSH, ancestor=ancestor)
    rules = candidate.sibling("release_base")
    push, macos = rules.main_runs(read, PARENT)
    assert rules.verdict(push) == rules.verdict(macos) == "pass"  # what admitted it before
    with pytest.raises(candidate.CandidateError, match=r"no full main push run .*Coverage"):
        candidate.focused_base(read, lambda _: b"", PARENT)


@pytest.mark.parametrize(
    "missing",
    [
        "Coverage",
        "Performance tests",
        *(f"Test (ubuntu-24.04, Python 3.15, {level})" for level in candidate.TEST_LEVELS),
    ],
)
def test_a_base_with_one_workload_job_skipped_or_missing_is_refused(missing):
    skipped = _jobs([name for name in [*candidate.FULL_MAIN_PUSH, "CI OK"] if name != missing], [missing])
    absent = _jobs([name for name in [*candidate.FULL_MAIN_PUSH, "CI OK"] if name != missing])
    for push_jobs in (skipped, absent):
        with pytest.raises(candidate.CandidateError, match=re.escape(missing)):
            candidate.focused_base(_main(push_jobs=push_jobs), lambda _: b"", PARENT)


def test_a_base_whose_macos_lane_skipped_its_suites_is_refused():
    with pytest.raises(candidate.CandidateError, match=r"no full main macOS lane .*macOS tests"):
        candidate.focused_base(_main(macos_jobs=DOCS_MACOS), lambda _: b"", PARENT)


def test_the_full_main_workload_is_what_ci_runs_unconditionally_on_a_core_change():
    """Each required job is in the full inventory and gated in ci.yml only by the Core candidate condition, never by a
    path selector (contracts, electron, upgrade, plugins), so every main push of a Core change runs it."""
    full = candidate.expected_jobs("workflow_dispatch")
    assert all(full[name] == "success" for name in candidate.FULL_MAIN_PUSH | candidate.FULL_MAIN_MACOS)
    assert set(candidate.MAC_JOBS) == candidate.FULL_MAIN_MACOS
    workflow = yaml.safe_load((ROOT / candidate.WORKFLOW).read_text())
    gates = {}
    for job in workflow["jobs"].values():
        name = re.sub(r"\$\{\{.*?\}\}", "*", str(job.get("name", "")))
        gates[name] = str(job.get("if", ""))
    for name in candidate.FULL_MAIN_PUSH | candidate.FULL_MAIN_MACOS:
        gate = next(
            (gate for template, gate in gates.items() if re.fullmatch(re.escape(template).replace(r"\*", ".+"), name)),
            None,
        )
        assert gate is not None, name
        if name in candidate.FULL_MAIN_MACOS:
            continue  # the macOS lane runs them all on main; a PR's path selectors are alternatives in their gate
        for selector in ("outputs.contracts", "outputs.electron", "outputs.upgrade", "outputs.plugins"):
            assert selector not in gate, (name, selector)


def _select(version=RC, diff=None, base_ok=True, files=BUMP, **after):
    payload = {"pull_request": pr()}
    payload["pull_request"].update(title=f"chore(release): v{version}")
    payload["pull_request"]["head"]["ref"] = f"release/v{version}"
    raw = diff if diff is not None else "".join(f":100644 100644 {'1' * 40} {'2' * 40} M\0{name}\0" for name in files)
    reads = _main() if base_ok else _main(macos=None)
    payload["pull_request"]["base"]["sha"] = PARENT
    return candidate.focused_release(
        ("pull_request", candidate.REPOSITORY, "45/merge", payload),
        read=reads,
        download=lambda _: b"",
        diff=lambda base, head: raw if (base, head) == (PARENT, HEAD) else "",
        show=release_blobs(**after),
    )


def test_the_selector_picks_the_focused_inventory_for_an_rc_of_the_release_bump_alone():
    assert _select() is True


@pytest.mark.parametrize(
    "case",
    [
        {"version": "0.9.18"},  # a final
        {"diff": f":100644 100644 {'1' * 40} {'2' * 40} M\0src/heinzel/x.py\0"},
        {"diff": f":000000 100644 {'0' * 40} {'2' * 40} A\0CHANGELOG.md\0"},
        {"diff": "not a raw diff"},
        {"base_ok": False},
    ],
)
def test_the_selector_keeps_the_full_inventory_on_any_doubt(case):
    assert _select(**case) is False


ALL_BUMP = dict.fromkeys(RELEASE_FILES, "modified")


def test_the_selector_reads_each_release_file_and_admits_the_version_bump_alone():
    assert _select(files=ALL_BUMP) is True
    show = release_blobs()
    assert candidate.release_bump_only(ALL_BUMP, show, PARENT, HEAD)


DEPENDENCY = release_text("pyproject.toml", RC).replace("croniter>=6.0", "croniter>=5.0")


@pytest.mark.parametrize(
    "after",
    [
        {"pyproject.toml": DEPENDENCY},  # a dependency moved with the bump
        {"pyproject.toml": release_text("pyproject.toml", RC) + "[tool.pytest]\naddopts = '-k x'\n"},  # a setting
        {"pyproject.toml": release_text("pyproject.toml", OLD)},  # no version change at all
        {"uv.lock": release_text("uv.lock", RC).replace('version = "6.0.0"', 'version = "6.0.1"')},  # another package
        {"uv.lock": release_text("uv.lock", OLD).replace('version = "6.0.0"', f'version = "{RC}"')},  # wrong entry
        {"scripts/acceptance/run_acceptance.py": release_text(candidate.ACCEPTANCE, RC) + "import os\n"},  # extra line
        {
            "scripts/acceptance/run_acceptance.py": release_text(  # the new line is not shaped like the one above
                candidate.ACCEPTANCE, RC, line=f'    "{RC}": __import__("os").system("x"),\n'
            )
        },
        {
            "scripts/acceptance/run_acceptance.py": release_text(  # a line for another version
                candidate.ACCEPTANCE, RC, line='    "0.9.99": ("ui", "serve"),\n'
            )
        },
        {
            "agent-skills/.claude-plugin/plugin.json": release_text(
                "agent-skills/.claude-plugin/plugin.json", RC
            ).replace('"x"', '"y"')
        },
    ],
)
def test_a_release_file_that_changes_more_than_the_version_needs_the_full_inventory(after):
    """F2: the release files are judged by content, not by name: anything beyond the version bump is full."""
    assert _select(files=ALL_BUMP, **after) is False
    assert not candidate.release_bump_only(ALL_BUMP, release_blobs(**after), PARENT, HEAD)


def test_a_final_bump_touching_copier_yml_is_never_focused():
    """A1: copier.yml changes only with a final, and its job (Plugin template) is skipped in the focused inventory."""
    assert "copier.yml" in candidate.RELEASE_SCOPE
    assert not candidate.release_files_only(BUMP | {"copier.yml": "modified"})


@pytest.mark.parametrize("pyproject", [None, DEPENDENCY])
def test_verify_reads_the_release_files_and_refuses_a_focused_run_of_more_than_the_bump(monkeypatch, pyproject):
    value = focused_evidence()
    value.pop("scope")
    serve, download, pins = _serve(value, [_artifact(10, candidate.ARTIFACT, "2026-01-01T00:05:00Z")])
    blob = release_blobs(**({"pyproject.toml": pyproject} if pyproject else {}))

    def get(path):
        if path == f"compare/{BASE}...{HEAD}":
            return _compare(scope=ALL_BUMP)
        if path.startswith("contents/") and path.split("?")[0].removeprefix("contents/") in RELEASE_FILES:
            name, ref = path.removeprefix("contents/").split("?ref=")
            return _contents(blob(name, ref))
        return serve(path)

    monkeypatch.setattr(candidate, "focused_base", lambda *_: None)
    expected = candidate.ExpectedCandidate(RUN, PR, HEAD, TREE)
    if pyproject is None:
        assert candidate.verify(get, download, expected, pins)["inventory"] == "focused"
    else:
        with pytest.raises(candidate.CandidateError, match="more than the version bump"):
            candidate.verify(get, download, expected, pins)


FOCUSED_BUMP_CASES = json.loads((ROOT / "tests/fixtures/release/focused_bump_cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", FOCUSED_BUMP_CASES["cases"], ids=lambda case: case["name"])
def test_the_shared_bump_vectors_read_as_steuermaschine_reads_them(case):
    """The same vectors, byte-identical, run against sm's predicate in its repository: both sides agree on each."""
    files = case["files"]
    statuses = {path: row["status"] for path, row in files.items()}

    def blob(path, ref):
        return files[path]["base" if ref == BASE else "head"]

    focused = candidate.release_bump_only(statuses, blob, BASE, HEAD)
    assert ("focused" if focused else "full") == case["expect"]


def test_the_shared_bump_vectors_name_the_policy_scope():
    manifest = json.loads((ROOT / "scripts/release_policy.json").read_text(encoding="utf-8"))
    assert manifest["focused_scope"] == sorted(candidate.FOCUSED_SCOPE)
    assert {case["expect"] for case in FOCUSED_BUMP_CASES["cases"]} == {"focused", "full"}


# ------------------------------------------------------------------ a release merge its candidate already tested
SQUASH = "7" * 40


def _merge(monkeypatch, jobs="focused", base_ok=True, compare=None, blobs=None, **changed):
    """The GitHub of release merge SQUASH on BASE; `changed` replaces an answer by its short name."""
    value = focused_evidence(jobs=jobs)
    value.pop("scope")
    value["pr"].update(state="closed", merged=True, merge_commit_sha=SQUASH)
    value["head"]["parents"] = [{"sha": BASE}]
    value["run"].update(changed.pop("run", {}))
    serve, download, _ = _serve(value, [_artifact(10, candidate.ARTIFACT, "2026-01-01T00:05:00Z")])
    answers = {
        f"commits/{SQUASH}/pulls?per_page=100": changed.pop("pulls", [value["pr"]]),
        f"commits/{SQUASH}": {
            "sha": SQUASH,
            "commit": {"tree": {"sha": changed.pop("tree", TREE)}},
            "parents": [{"sha": changed.pop("parent", BASE)}],
        },
        f"actions/workflows/ci.yml/runs?head_sha={HEAD}&per_page=100&page=1": {
            "total_count": changed.get("runs", 1),
            "workflow_runs": [value["run"]] * changed.pop("runs", 1),
        },
    }
    assert not changed
    bases = []

    def get(path):
        if path.startswith("compare/"):
            return compare or _compare()
        name, _, ref = path.removeprefix("contents/").partition("?ref=")
        if path.startswith("contents/") and name in RELEASE_FILES:
            text = (blobs or {}).get(name, release_text(name, RC))
            return _contents(release_text(name, OLD) if ref == BASE else text)
        return answers[path] if path in answers else serve(path.replace(SQUASH, MERGE))

    def focused_base(_get, _download, parent):
        bases.append(parent)
        candidate.require(base_ok, "the base has no full main macOS lane of its own")

    monkeypatch.setattr(candidate, "focused_base", focused_base)
    return get, download, bases


@pytest.mark.parametrize("jobs", ["focused", "full"])
def test_a_release_merge_its_green_candidate_tested_needs_no_macos_lane(monkeypatch, jobs):
    get, download, bases = _merge(monkeypatch, jobs)
    assert f"run {RUN} tested the tree of {SQUASH[:9]}" in candidate.tested_merge(get, download, SQUASH)
    assert bases == [BASE]  # a full candidate's base is held to its own full lanes too


@pytest.mark.parametrize("jobs", ["focused", "full"])
@pytest.mark.parametrize(
    "changed",
    [
        {"run": {"conclusion": "failure"}},  # a red candidate
        {"run": {"status": "in_progress", "conclusion": None}},
        {"base_ok": False},  # red, cancelled or missing lane below the bump
        {"tree": "9" * 40},
        {"parent": "9" * 40},
        {"runs": 2},  # a competing run on the head
        {"pulls": []},  # an ordinary push
        {"pulls": [pr() | {"title": "fix: a content change", "merge_commit_sha": SQUASH}]},
        {"pulls": None},
        {"compare": {"files": None}},
        {"compare": _compare(scope=BUMP | {"src/heinzel/kernel/_kernel.py": "modified"})},
        {"blobs": {"pyproject.toml": release_text("pyproject.toml", RC).replace("6.0", "7.0")}},
    ],
)
def test_any_other_main_commit_keeps_its_full_macos_lane(monkeypatch, tmp_path, capsys, jobs, changed):
    get, download, _ = _merge(monkeypatch, jobs, **copy.deepcopy(changed))
    monkeypatch.setattr(candidate, "github_read", get)
    monkeypatch.setattr(candidate, "github_artifact", download)
    monkeypatch.setenv("GITHUB_SHA", SQUASH)
    output = tmp_path / "output"
    monkeypatch.setattr(sys, "argv", ["release_candidate.py", "merged", "--output", str(output)])
    assert candidate.merged_release(SQUASH) is False
    assert candidate.main() == 0
    assert output.read_text() == "tested=false\n"
    assert "macOS lane: runs in full" in capsys.readouterr().out


def test_the_merged_command_writes_the_verdict_and_one_line_with_the_reason(monkeypatch, tmp_path, capsys):
    get, download, _ = _merge(monkeypatch)
    monkeypatch.setattr(candidate, "github_read", get)
    monkeypatch.setattr(candidate, "github_artifact", download)
    monkeypatch.setenv("GITHUB_SHA", SQUASH)
    output = tmp_path / "output"
    monkeypatch.setattr(sys, "argv", ["release_candidate.py", "merged", "--output", str(output)])
    assert candidate.main() == 0
    assert output.read_text() == "tested=true\n"
    tested = f"release candidate run {RUN} tested the tree of {SQUASH[:9]}, only the version changed"
    assert capsys.readouterr().out == f"macOS lane: not run again, {tested}\n"


@pytest.mark.parametrize(
    ("ref", "github", "expected"),
    [
        ("release/v0.9.100", ("diverged", HEAD), True),
        ("release/v0.9.100", ("ahead", HEAD), False),  # a commit of main
        ("release/v0.9.100", ("diverged", "9" * 40), False),  # the tag names another commit
        ("release/v0.9.99rc27", ("diverged", HEAD), False),  # an rc keeps its release PR here
    ],
)
def test_a_dispatch_tests_a_plain_candidate_without_a_release_pr(monkeypatch, tmp_path, ref, github, expected):
    """A candidate cut on its release branch has no pull request; its own tag names it instead."""
    tag = ref.removeprefix("release/")
    status, head = github
    data = {
        f"git/ref/tags/{tag}": {"ref": f"refs/tags/{tag}", "object": {"type": "commit", "sha": head}},
        f"compare/{head}...main": {"status": status},
        f"branches/{ref}": {"name": ref, "commit": {"sha": head}},
    }
    real, chain = candidate.sibling, SimpleNamespace(get=data.get)
    monkeypatch.setattr(candidate, "sibling", lambda name: chain if name == "release_chain" else real(name))
    assert candidate.plain_candidate(ref, HEAD) is expected
    event = tmp_path / "event.json"
    event.write_text("{}")
    for key, value in {
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REPOSITORY": candidate.REPOSITORY,
        "GITHUB_REF_NAME": ref,
        "GITHUB_EVENT_PATH": str(event),
        "GITHUB_SHA": HEAD,
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(candidate, "command", lambda _: b"[]")  # no pull request holds the commit
    if expected:
        assert candidate.select_release() is True
        assert candidate.focused_release(candidate.context()) is False  # always the whole inventory
    else:
        with pytest.raises(candidate.CandidateError, match="no unique canonical open release PR"):
            candidate.select_release()


# ------------------------------------------------------------------------------------------------ reads of GitHub
@pytest.fixture
def github_says(monkeypatch, tmp_path):
    """A `gh` that gives the listed answers one after the other, (exit code, words); its calls and the pauses."""

    def answers(*given):
        for number, (code, words) in enumerate(given, 1):
            (tmp_path / f"answer-{number}").write_text(f"printf '%s\\n' {shlex.quote(words)} >&2\nexit {code}\n")
        stub = tmp_path / "bin" / "gh"
        stub.parent.mkdir(exist_ok=True)
        stub.write_text(
            f'#!/bin/sh\necho "$*" >> {tmp_path}/calls\n'
            f"answer={tmp_path}/answer-$(($(wc -l < {tmp_path}/calls)))\n"
            'if [ -f "$answer" ]; then . "$answer"; fi\nprintf "[]"\n'
        )
        stub.chmod(0o755)
        monkeypatch.setenv("PATH", str(stub.parent), prepend=os.pathsep)

    pauses, now = [], [0.0]

    def sleep(seconds):
        pauses.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(candidate, "time", SimpleNamespace(sleep=sleep, monotonic=lambda: now[0]))
    monkeypatch.setattr(candidate, "lost", [])
    calls = tmp_path / "calls"
    return SimpleNamespace(answers=answers, pauses=pauses, now=now, calls=lambda: calls.read_text().splitlines())


PULLS = ["gh", "api", f"repos/{candidate.REPOSITORY}/commits/{HEAD}/pulls"]


@pytest.mark.parametrize(
    "answer",
    [
        (1, "gh: Server Error (HTTP 502)"),
        (1, 'Get "https://api.github.com/repos/o/r/commits/a/pulls": net/http: TLS handshake timeout'),
        (1, "error connecting to api.github.com\ncheck your internet connection or https://githubstatus.com"),
        (1, "gh: API rate limit exceeded for installation ID 1. (HTTP 403)"),
        (1, "gh: You have exceeded a secondary rate limit. (HTTP 403)"),
        (1, "gh: Too Many Requests (HTTP 429)"),
        (1, "gh: Request Timeout (HTTP 408)"),
        (1, "words that nobody has seen yet"),
        (1, ""),
    ],
)
def test_a_read_that_github_did_not_answer_is_asked_again(github_says, capsys, answer):
    github_says.answers(answer)
    assert candidate.command(PULLS) == b"[]"
    assert len(github_says.calls()) == 2
    assert github_says.pauses == [5]
    said = capsys.readouterr().err
    assert "asked again in 5 s" in said
    assert (" ".join(answer[1].split()) or "It said nothing.") in said


def test_a_read_that_fails_to_the_end_names_what_github_said(github_says):
    github_says.answers(*[(1, f"gh: Bad Gateway, try {number} (HTTP 502)") for number in range(1, 6)])
    with pytest.raises(subprocess.CalledProcessError) as failed:
        candidate.command(PULLS)
    assert len(github_says.calls()) == 4
    assert github_says.pauses == [5, 20, 60]
    assert "gh: Bad Gateway, try 4 (HTTP 502)" in str(failed.value)
    assert f"commits/{HEAD}/pulls" in str(failed.value)


@pytest.mark.parametrize(
    "answer",
    [
        (1, "gh: Not Found (HTTP 404)"),
        (1, "gh: Bad credentials (HTTP 401)"),
        (1, "gh: Resource not accessible by integration (HTTP 403)"),
        (1, "gh: No commit found for SHA: abc (HTTP 422)"),
        (4, "To get started with GitHub CLI, please run:  gh auth login"),
    ],
)
def test_a_clear_no_ends_the_read_at_once_with_its_words(github_says, answer):
    github_says.answers(answer)
    with pytest.raises(subprocess.CalledProcessError) as failed:
        candidate.command(PULLS)
    assert len(github_says.calls()) == 1
    assert github_says.pauses == []
    assert " ".join(answer[1].split()) in str(failed.value)


def test_a_signed_address_stays_out_of_the_log_and_leaves_the_reason_in_it(github_says, capsys):
    """GitHub redirects a download to its storage; when that breaks, gh names the whole address with its signature."""
    link = "https://storage.example/artifact.zip?se=2026-12-23&sp=r&sig=" + "x" * 600
    github_says.answers(*[(1, f'Get "{link}": Service Unavailable')] * 4)
    with pytest.raises(subprocess.CalledProcessError) as failed:
        candidate.command(["gh", "api", "repos/o/r/actions/artifacts/1/zip"])
    log = capsys.readouterr().err
    assert log.count('Get "https://storage.example/artifact.zip?...": Service Unavailable') == 3
    assert 'It said: Get "https://storage.example/artifact.zip?...": Service Unavailable' in str(failed.value)
    assert "sig=" not in log + str(failed.value)


@pytest.mark.parametrize("text", [None, "", b""], ids=["none", "text", "bytes"])
def test_a_command_that_wrote_nothing_has_no_words(text):
    assert candidate.one_line(text) == ""


def test_a_github_that_hangs_leaves_the_job_time_to_say_so(github_says, monkeypatch):
    """The step that reads the settings before the push reads three times, and its job ends after 600 s."""

    def hangs(argv, timeout, **_):
        github_says.now[0] += timeout
        raise subprocess.TimeoutExpired(argv, timeout)

    monkeypatch.setattr(candidate.subprocess, "run", hangs)
    github_says.answers()
    ends = []
    for _ in range(3):
        with pytest.raises(subprocess.TimeoutExpired):
            candidate.command(PULLS)
        ends.append(github_says.now[0])
    assert github_says.pauses == [5, 20, 60]
    assert ends == [205, 235, 265]


def test_a_quick_failure_that_was_got_over_leaves_the_next_read_its_repeats(github_says):
    failure = (1, "gh: Server Error (HTTP 502)")
    github_says.answers(failure, (0, ""), failure, failure, failure, (0, ""))
    candidate.command(PULLS)
    candidate.command(PULLS)
    assert github_says.pauses == [5, 5, 20, 60]


@pytest.mark.parametrize("write", [["--method", "POST"], ["-XPOST"], ["-f", "a=b"], ["--input", "-"]])
def test_a_write_is_never_repeated(github_says, write):
    github_says.answers((1, "gh: Server Error (HTTP 502)"))
    with pytest.raises(subprocess.CalledProcessError):
        candidate.command([*PULLS, *write])
    assert len(github_says.calls()) == 1
    assert github_says.pauses == []


def test_a_commit_status_is_the_only_write_that_is_asked_again(github_says):
    """Posted twice it says the same: the newest status of a context counts. Every other write could act twice."""
    status = ["gh", "api", "--method", "POST", f"repos/{candidate.REPOSITORY}/statuses/{HEAD}", "-f", "state=success"]
    github_says.answers((1, "gh: Server Error (HTTP 502)"))
    candidate.command(status)
    assert len(github_says.calls()) == 2
    assert github_says.pauses == [5]


@pytest.mark.parametrize(
    "write",
    [
        "api --method POST repos/o/r/dispatches --input -",
        "api --method POST repos/o/r/git/refs -f ref=refs/tags/v1",
        "api --method POST repos/o/r/issues/1/comments -f body=x",
        "api --method POST repos/o/r/actions/runs/1/rerun-failed-jobs",
        f"api --method POST repos/o/r/commits/{HEAD}/comments -f body=x",
        f"api --method POST repos/o/r/statuses/{HEAD}/more",
        f"api --method PATCH repos/o/r/statuses/{HEAD}",
        f"api --method DELETE repos/o/r/statuses/{HEAD}",
        "workflow run compose.yml",
        f"variable set RELEASE_HOLD --body repos/o/r/statuses/{HEAD}",
    ],
)
def test_no_other_write_is_asked_again(github_says, write):
    github_says.answers((1, "gh: Server Error (HTTP 502)"))
    with pytest.raises(subprocess.CalledProcessError):
        candidate.command(["gh", *write.split()])
    assert len(github_says.calls()) == 1
    assert github_says.pauses == []


@pytest.mark.parametrize("late", [1, 9])
def test_a_read_without_an_answer_in_time_is_asked_again(github_says, monkeypatch, late):
    github_says.answers()
    real, tries = subprocess.run, []

    def run(argv, **options):
        tries.append(options["timeout"])
        if len(tries) <= late:
            raise subprocess.TimeoutExpired(argv, options["timeout"])
        return real(argv, **options)

    monkeypatch.setattr(candidate.subprocess, "run", run)
    if late == 1:
        assert candidate.command(PULLS) == b"[]"
        assert tries == [30, 30]
    else:
        with pytest.raises(subprocess.TimeoutExpired):
            candidate.command(PULLS)
        assert tries == [30] * 4


def test_git_repeats_a_fetch_but_no_local_command(monkeypatch, tmp_path):
    pauses = []
    monkeypatch.setattr(candidate, "time", SimpleNamespace(sleep=pauses.append, monotonic=lambda: 0.0))
    monkeypatch.setattr(candidate, "lost", [])
    for argv in (["git", "-C", str(tmp_path), "rev-parse", "no-such-name"], ["git", "show", "no-such-name"]):
        with pytest.raises(subprocess.CalledProcessError, match="It said: fatal"):
            candidate.command(argv)
    assert pauses == []
    with pytest.raises(subprocess.CalledProcessError, match="It said: fatal"):
        candidate.command(["git", "-C", str(tmp_path), "fetch", str(tmp_path / "nowhere")])
    assert pauses == [5, 20, 60]


ASSETS = ["gh", "release", "view", "v1.2.3", "--json", "assets"]


@pytest.mark.parametrize(
    "read",
    [ASSETS, ["gh", "release", "download", "v1.2.3", "--clobber"], ["gh", "run", "list", "-w", "pypi.yml"], PULLS],
    ids=["release", "download", "runs", "api"],
)
def test_a_workflow_step_asks_github_again_and_gets_the_answer_alone(github_says, capfdbinary, read):
    github_says.answers((1, "stream error: stream ID 1; CANCEL; received from peer"), (1, "gh: Bad Gateway (HTTP 502)"))
    assert candidate.ask(read) == 0
    out, err = capfdbinary.readouterr()
    assert out == b"[]"
    assert err.count(b"asked again in") == 2
    assert github_says.pauses == [5, 20]


@pytest.mark.parametrize(
    "answer", ["release not found", "no assets match the file pattern", "gh: Not Found (HTTP 404)"]
)
def test_a_workflow_step_is_red_at_once_after_a_clear_no(github_says, capsys, answer):
    github_says.answers((1, answer))
    assert candidate.ask(ASSETS) == 1
    assert answer in capsys.readouterr().err
    assert github_says.pauses == []


@pytest.mark.parametrize(
    "write",
    [
        "gh release upload v1 a",
        "gh release create v1",
        "gh workflow run ci.yml",
        "gh api --method POST x",
        "git push",
        "",
    ],
)
def test_a_workflow_step_cannot_ask_for_a_write_again(github_says, write):
    github_says.answers()
    with pytest.raises(candidate.CandidateError, match="only a read of GitHub"):
        candidate.ask(write.split())
