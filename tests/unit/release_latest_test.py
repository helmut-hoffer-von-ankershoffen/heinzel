"""Only a release squash with an authenticated chain receipt defers Latest."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from heinzel.testing import scaled

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
HEAD, MERGE, BASE, TREE = (letter * 40 for letter in "abcd")
TAG = "v0.9.56"
REPO = "helmut-hoffer-von-ankershoffen/heinzel"
TITLE = f"chore(release): {TAG}"
MESSAGE = TITLE + " (#9)\n\nHeinzel-Release-Tail: 1729\n"


@pytest.fixture
def latest(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import release_latest

    return release_latest


def lineage(*, marked=True, candidate_message=TITLE):
    def commit(sha, message):
        return {"sha": sha, "parents": [{"sha": BASE}], "commit": {"tree": {"sha": TREE}, "message": message}}

    statuses = [{"context": "heinzel/release-tail-required", "state": "success"}] if marked else []

    return {
        "actions/runs/1729/attempts/1": {
            "id": 1729,
            "run_attempt": 1,
            "path": ".github/workflows/release-chain.yml",
            "head_branch": "main",
            "event": "workflow_dispatch",
            "repository": {"full_name": REPO},
            "head_repository": {"full_name": REPO},
        },
        "pulls/9": {
            "number": 9,
            "title": TITLE,
            "state": "closed",
            "merged": True,
            "merge_commit_sha": MERGE,
            "head": {"sha": HEAD, "ref": f"release/{TAG}", "repo": {"full_name": REPO}},
            "base": {"ref": "main", "repo": {"full_name": REPO}},
        },
        f"commits/{MERGE}/pulls?per_page=100": [
            {"number": 9, "merged_at": "2026-11-26", "merge_commit_sha": MERGE, "head": {"sha": HEAD}},
        ],
        f"commits/{HEAD}/status?per_page=100&page=1": {"sha": HEAD, "total_count": len(statuses), "statuses": statuses},
        f"commits/{HEAD}": commit(HEAD, candidate_message),
        f"commits/{MERGE}": commit(MERGE, MESSAGE),
        f"compare/{BASE}...{HEAD}": release_diff(),
    }


def release_diff(patch='@@ -1,3 +1,3 @@\n [project]\n-version = "0.9.55"\n+version = "0.9.56"'):
    """The release commit's diff on its parent, as GitHub's compare API answers it."""
    return {
        "total_commits": 1,
        "files": [
            {"filename": "pyproject.toml", "status": "modified", "patch": patch},
            {"filename": "CHANGELOG.md", "status": "modified", "patch": "@@ -1 +1,2 @@\n # Changelog\n+## [0.9.56]"},
        ],
    }


def receipt():
    return {
        "schema": 1,
        "version": TAG[1:],
        "head": HEAD,
        "tree": TREE,
        "pr": 9,
        "candidate_run": 77,
        "chain_run": 1729,
    }


def test_legacy_release_uses_the_default_even_without_the_chain_workflow(latest):
    def forbidden(*_args):
        pytest.fail("legacy release cannot depend on the new chain")

    assert not latest.defer_latest(TAG, MERGE, TITLE + " (#9)\n", lineage(marked=False).get, forbidden)


def test_isolated_launcher_loads_only_the_checked_out_chain(tmp_path):
    (tmp_path / "release_chain.py").write_text('raise AssertionError("untrusted chain module")\n', encoding="utf-8")
    gh = tmp_path / "gh"
    gh.write_text("#!/bin/sh\necho '[]'\n", encoding="utf-8")
    gh.chmod(0o755)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, timeout=scaled(15)).strip()
    result = subprocess.run(
        [sys.executable, "-I", str(ROOT / "scripts/release_latest.py"), TAG, head],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(tmp_path), "PATH": f"{tmp_path}:{os.environ['PATH']}"},
        text=True,
        capture_output=True,
        check=False,
        timeout=scaled(15),
    )
    assert result.returncode == 1
    assert "the tag commit has no unique merged release PR" in result.stderr


def test_the_official_first_attempt_receipt_binds_the_exact_release_squash(latest):
    fetched = []
    assert latest.defer_latest(TAG, MERGE, MESSAGE, lineage().get, lambda run: fetched.append(run) or receipt())
    assert fetched == [1729]


@pytest.mark.parametrize("status_state", ["success", "failure", "pending", "error"])
def test_same_head_manual_squash_is_held_even_if_the_workflow_and_receipt_are_gone(latest, status_state):
    facts = lineage()
    facts.pop("actions/runs/1729/attempts/1")
    facts[f"commits/{HEAD}/status?per_page=100&page=1"]["statuses"][0].update(
        context="HEINZEL/Release-Tail-Required", state=status_state
    )
    with pytest.raises(latest.ChainError, match="no verified defer-Latest merge trailer"):
        latest.defer_latest(TAG, MERGE, TITLE + " (#9)", facts.get, lambda *_: pytest.fail("no artifact can unhold it"))


def test_new_chain_cut_cannot_publish_in_the_gap_before_its_status_is_written(latest):
    facts = lineage(marked=False, candidate_message=TITLE + "\n\nHeinzel-Release-Candidate: hosted-chain")
    with pytest.raises(latest.ChainError, match="no verified defer-Latest merge trailer"):
        latest.defer_latest(TAG, MERGE, TITLE + " (#9)", facts.get, lambda *_: pytest.fail("no artifact can unhold it"))


def test_trailer_cannot_stand_in_for_the_durable_status(latest):
    with pytest.raises(latest.ChainError, match="no durable status"):
        latest.defer_latest(TAG, MERGE, MESSAGE, lineage(marked=False).get, lambda *_: pytest.fail("no durable status"))


@pytest.mark.parametrize(
    "defect", ["read-error", "direct-tag", "duplicate-pr", "head-changed", "missing-status", "incomplete-status"]
)
def test_unmarked_legacy_requires_complete_exact_pr_and_status_evidence(latest, defect):
    facts = lineage(marked=False)
    associated = f"commits/{MERGE}/pulls?per_page=100"
    status = f"commits/{HEAD}/status?per_page=100&page=1"
    if defect == "read-error":
        facts.pop(associated)
    elif defect == "direct-tag":
        facts[associated] = []
    elif defect == "duplicate-pr":
        facts[associated].append(facts[associated][0])
    elif defect == "head-changed":
        facts["pulls/9"]["head"]["sha"] = MERGE
    elif defect == "missing-status":
        facts.pop(status)
    else:
        facts[status]["total_count"] = 1
    with pytest.raises(latest.ChainError):
        latest.defer_latest(
            TAG, MERGE, TITLE, facts.get, lambda *_: pytest.fail("unmarked legacy must rule out a hold")
        )


@pytest.mark.parametrize("defect", [None, "expired", "duplicate", "different-run"])
def test_receipt_download_requires_the_unique_artifact_of_the_exact_run(latest, monkeypatch, defect):
    name = "release-defer-latest-1"
    artifact = {
        "name": name,
        "expired": defect == "expired",
        "workflow_run": {"id": 4 if defect == "different-run" else 1729},
    }
    artifacts = [artifact, artifact] if defect == "duplicate" else [artifact]
    monkeypatch.setattr(latest, "get", lambda _path: {"total_count": len(artifacts), "artifacts": artifacts})

    def download(args):
        assert not defect
        assert args[:8] == ["gh", "run", "download", "1729", "-R", REPO, "-n", name]
        (Path(args[-1]) / "release-defer-latest.json").write_text(json.dumps(receipt()), encoding="utf-8")

    monkeypatch.setattr(latest, "run", download)
    if defect:
        with pytest.raises(latest.ChainError, match="same-run defer-Latest artifact"):
            latest.receipt_for(1729)
    else:
        assert latest.receipt_for(1729) == receipt()


@pytest.mark.parametrize(
    "defect",
    [
        "unknown-run",
        "rerun",
        "wrong-workflow",
        "fork",
        "pull-request-run",
        "stale-receipt",
        "wrong-release",
        "wrong-tip",
        "changed-tree",
        "moved-parent",
        "wrong-branch",
        "duplicate",
        "malformed",
        "not-a-trailer",
    ],
)
def test_forged_or_unbound_deferral_cannot_fall_back_to_a_legacy_release(latest, defect):
    data, proof, tag, sha, message = lineage(), receipt(), TAG, MERGE, MESSAGE
    workflow = data["actions/runs/1729/attempts/1"]
    pr = data["pulls/9"]
    edits = {
        "unknown-run": lambda: data.pop("actions/runs/1729/attempts/1"),
        "rerun": lambda: workflow.update(run_attempt=2),
        "wrong-workflow": lambda: workflow.update(path=".github/workflows/release-tail.yml"),
        "fork": lambda: workflow.update(head_repository={"full_name": "other/heinzel"}),
        "pull-request-run": lambda: workflow.update(event="pull_request"),
        "stale-receipt": lambda: proof.update(chain_run=42),
        "wrong-release": lambda: proof.update(version="0.9.55"),
        "wrong-tip": lambda: pr.update(merge_commit_sha="e" * 40),
        "changed-tree": lambda: data[f"commits/{MERGE}"]["commit"].update(tree={"sha": "e" * 40}),
        "moved-parent": lambda: data[f"commits/{MERGE}"].update(parents=[{"sha": "e" * 40}]),
        "wrong-branch": lambda: pr["head"].update(ref="release/v0.9.55"),
    }
    if defect in edits:
        edits[defect]()
    elif defect == "duplicate":
        message += "Heinzel-Release-Tail: 1729\n"
    elif defect == "malformed":
        message = message.replace("1729", "fake")
    else:
        message += "replayed in prose\n"
    with pytest.raises(latest.ChainError):
        latest.defer_latest(tag, sha, message, data.get, lambda _run: proof)


def workflow_step(workflow, job, name):
    data = yaml.safe_load((ROOT / ".github/workflows" / workflow).read_text(encoding="utf-8"))
    return next(step for step in data["jobs"][job]["steps"] if step.get("name") == name)["run"]


@pytest.mark.parametrize(
    ("mode", "repository", "deferred"),
    [("true", REPO, True), ("false", REPO, False), ("", REPO, None), ("", "other/plugin", False)],
)
def test_actual_publish_shell_uses_the_verified_mode_only(tmp_path, mode, repository, deferred):
    script = workflow_step("publish.yml", "publish", "Create the GitHub release")
    gh = tmp_path / "gh"
    gh.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$@" >> "$TRACE"\necho -- >> "$TRACE"\n'
        'if [ "$2" = view ]; then for f in dist/*; do\n'
        'printf "%s %s\\n" "${f##*/}" "$(wc -c < "$f" | tr -d " ")"; done; fi\n',
        encoding="utf-8",
    )
    gh.chmod(0o755)
    trace, bundle = tmp_path / "trace", tmp_path / "bundle"
    bundle.write_text('{"dsseEnvelope": {}}', encoding="utf-8")
    (tmp_path / "dist").mkdir()
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "GITHUB_REPOSITORY": repository,
        "DEFER_LATEST": mode,
        "TAG": TAG,
        "TRACE": str(trace),
        "BUNDLE": str(bundle),
        "RUNNER_TEMP": str(tmp_path),
    }
    result = subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", script], cwd=tmp_path, env=env, check=False, timeout=scaled(15)
    )
    if deferred is None:
        assert result.returncode
        assert not trace.exists()
    else:
        assert result.returncode == 0
        create, view, edit = (
            call.strip("\n").splitlines() for call in trace.read_text(encoding="utf-8").split("--\n")[:3]
        )
        assert create[:3] == ["release", "create", TAG]
        assert "--verify-tag" in create
        assert "--draft" in create  # the draft is the staging area; the edit below is the commit point
        assert view[:3] == ["release", "view", TAG]
        assert edit[:4] == ["release", "edit", TAG, "--draft=false"]
        for args in (create, edit):
            assert ("--latest=false" in args) is deferred


def test_a_draft_missing_an_asset_is_never_published(tmp_path):
    script = workflow_step("publish.yml", "publish", "Create the GitHub release")
    gh = tmp_path / "gh"
    gh.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> "$TRACE"\nif [ "$2" = view ]; then echo partial 1; fi\n')
    gh.chmod(0o755)
    trace, bundle = tmp_path / "trace", tmp_path / "bundle"
    bundle.write_text('{"dsseEnvelope": {}}', encoding="utf-8")
    (tmp_path / "dist").mkdir()
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "GITHUB_REPOSITORY": "other/plugin",
        "DEFER_LATEST": "",
        "TAG": TAG,
        "TRACE": str(trace),
        "BUNDLE": str(bundle),
        "RUNNER_TEMP": str(tmp_path),
    }
    result = subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", script], cwd=tmp_path, env=env, check=False, timeout=scaled(15)
    )
    assert result.returncode
    assert "edit" not in trace.read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize(("ref", "requested"), [("refs/heads/other", MERGE), ("refs/heads/main", HEAD)])
def test_release_tag_dispatch_refuses_a_different_ref_or_commit(tmp_path, ref, requested):
    script = workflow_step("release-tag.yml", "tag", "Create and push the tag")
    env = {**os.environ, "GITHUB_REF": ref, "GITHUB_SHA": MERGE, "REQUESTED_SHA": requested}
    result = subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", "uv() { echo 0.9.56; }\n" + script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(15),
    )
    assert result.returncode == 1
    assert "Release tag dispatch does not bind the exact protected main merge" in result.stderr


@pytest.mark.parametrize(
    ("decision", "expect_tag", "pushes"),
    [
        ("noop", False, []),
        ("republish", True, []),
        ("republish-draft", True, []),
        ("create", True, ["refs/tags/v0.9.56"]),
        ("replace", True, [":refs/tags/v0.9.56", "refs/tags/v0.9.56"]),
        ("refuse", None, []),
    ],
)
def test_release_tag_applies_only_the_retag_decision(tmp_path, decision, expect_tag, pushes):
    """ADR 0172: release_retag.py decides; the step creates, keeps, publishes again or replaces, nothing else."""
    script = workflow_step("release-tag.yml", "tag", "Create and push the tag")
    commands = {
        "git": 'echo "$*" >> "$TRACE"\ncase "$*" in "rev-parse HEAD") echo "$GITHUB_SHA" ;; '
        'config*|tag*|push*) : ;; *) echo "unexpected git $*" >&2; exit 1 ;; esac\n',
        "uv": 'case "$*" in "version --short") echo 0.9.56 ;; *release_latest.py*) echo defer_latest=false ;; '
        '*release_retag.py*) case "$DECISION" in refuse) exit 1 ;; '
        'republish-draft) printf "action=republish\\ndelete_draft=true\\n" ;; *) echo "action=$DECISION" ;; esac ;; '
        "*) exit 1 ;; esac\n",
        "gh": 'echo "gh $*" >> "$TRACE"\n',
    }
    for name, command in commands.items():
        path = tmp_path / name
        path.write_text("#!/bin/sh\n" + command, encoding="utf-8")
        path.chmod(0o755)
    output, trace = tmp_path / "output", tmp_path / "trace"
    (tmp_path / "release-retag.json").write_text("{}", encoding="utf-8")
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_SHA": MERGE,
        "REQUESTED_SHA": MERGE,
        "MESSAGE": MESSAGE,
        "GITHUB_OUTPUT": str(output),
        "RUNNER_TEMP": str(tmp_path),
        "GH_TOKEN": "fixture",
        "DECISION": decision,
        "TRACE": str(trace),
    }
    result = subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", script], cwd=tmp_path, env=env, check=False, timeout=scaled(15)
    )
    assert (result.returncode == 0) is (expect_tag is not None)
    lines = output.read_text(encoding="utf-8").splitlines() if output.exists() else []
    assert (f"tag={TAG}" in lines) is (expect_tag is True)
    calls = trace.read_text(encoding="utf-8").splitlines() if trace.exists() else []
    assert [call.split()[-1] for call in calls if call.startswith("push")] == pushes
    assert any(call.startswith("tag -a") for call in calls) is bool(pushes)
    deleted = [call for call in calls if call.startswith("gh release delete")]
    assert deleted == ([f"gh release delete {TAG} -R {REPO} --yes"] if decision == "republish-draft" else [])


@pytest.mark.parametrize(
    ("marked", "configured", "defect"),
    [
        (True, "", ""),
        (False, "77", ""),
        (False, "", "missing"),
        (False, "77", "tree"),
        (True, "", "parent"),
        (True, "", "late"),
        (False, "77", "candidate"),
    ],
)
def test_signing_rechecks_the_pinned_original_candidate_before_merge(latest, monkeypatch, marked, configured, defect):
    rows = lineage(marked=marked)
    rows["pulls/9"]["merged_at"] = "2026-11-26T02:15:00Z"
    if defect == "tree":
        rows[f"commits/{MERGE}"]["commit"]["tree"]["sha"] = "e" * 40
    if defect == "parent":
        rows[f"commits/{HEAD}"]["parents"][0]["sha"] = "e" * 40
    monkeypatch.setattr(latest, "receipt_for", lambda run: receipt())
    candidate = latest.chain.load_candidate_module()
    monkeypatch.setattr(latest.chain, "load_candidate_module", lambda: candidate)
    monkeypatch.setattr(candidate, "source_bytes", lambda _get, path, ref: path.encode() if ref == MERGE else b"")

    def validate(_read, _download, expected, pins):
        assert (expected.run_id, expected.head, expected.tree, expected.pr_number, expected.merged) == (
            77,
            HEAD,
            TREE,
            9,
            (MERGE, BASE),
        )
        assert set(pins) == {candidate.WORKFLOW, candidate.RECORDER}
        if defect == "candidate":
            message = "incomplete original inventory"
            raise candidate.CandidateError(message)
        return {"run_id": 77, "updated_at": "2026-11-26T03:00:00Z" if defect == "late" else "2026-11-26T02:00:00Z"}

    monkeypatch.setattr(candidate, "verify", validate)
    gated = []
    monkeypatch.setattr(latest.chain, "main_gate", lambda _read, sha, attempts: gated.append((sha, attempts)))
    if defect:
        with pytest.raises((latest.ChainError, candidate.CandidateError)):
            latest.signing_candidate(TAG, MERGE, MESSAGE if marked else TITLE, read=rows.get, configured_run=configured)
    else:
        assert (
            latest.signing_candidate(
                TAG, MERGE, MESSAGE if marked else TITLE, read=rows.get, configured_run=configured
            )["run_id"]
            == 77
        )
        assert gated == [(BASE, 3)]  # main's lanes on exactly the release's parent, the candidate's base


def _ci_run(run_id, **changes):
    row = {
        "id": run_id,
        "head_sha": HEAD,
        "head_branch": f"release/{TAG}",
        "path": ".github/workflows/ci.yml",
        "event": "workflow_dispatch",
        "status": "completed",
    }
    row.update(changes)
    return row


@pytest.mark.parametrize(
    ("runs", "expected"),
    [
        ([_ci_run(77)], "77"),
        ([_ci_run(77), _ci_run(78)], ""),  # two candidates of one head: ambiguous, derive nothing
        ([_ci_run(77, head_branch="main")], ""),
        ([_ci_run(77, status="in_progress")], ""),
        ([_ci_run(77, event="schedule")], ""),
        ([_ci_run(77, head_sha=MERGE)], ""),
        ([], ""),
    ],
)
def test_the_candidate_run_is_derived_from_the_merged_head(latest, runs, expected):
    """ADR 0172: no operator-set HEINZEL_MAC_CANDIDATE_RUN; the one CI run of the release head is the candidate."""
    answers = {f"actions/workflows/ci.yml/runs?head_sha={HEAD}&per_page=100": {"workflow_runs": runs}}
    assert latest.derived_candidate_run(TAG, HEAD, answers.get) == expected


def test_signing_uses_the_derived_run_without_a_configured_one(latest, monkeypatch):
    rows = lineage(marked=False)
    rows["pulls/9"]["merged_at"] = "2026-11-26T02:15:00Z"
    rows[f"actions/workflows/ci.yml/runs?head_sha={HEAD}&per_page=100"] = {"workflow_runs": [_ci_run(77)]}
    candidate = latest.chain.load_candidate_module()
    monkeypatch.setattr(latest.chain, "load_candidate_module", lambda: candidate)
    monkeypatch.setattr(candidate, "source_bytes", lambda _get, path, ref: path.encode())
    seen = []

    def validate(_read, _download, expected, pins):
        seen.append(expected.run_id)
        return {"run_id": expected.run_id, "updated_at": "2026-11-26T02:00:00Z"}

    monkeypatch.setattr(candidate, "verify", validate)
    monkeypatch.setattr(latest.chain, "main_gate", lambda *_: None)
    assert latest.signing_candidate(TAG, MERGE, TITLE, read=rows.get, configured_run="")["run_id"] == 77
    assert seen == [77]


def candidate_attempts(latest):
    return latest.chain.load_candidate_module().MAX_ATTEMPTS


def _green_candidate(latest, monkeypatch):
    rows = lineage(marked=False)
    rows["pulls/9"]["merged_at"] = "2026-11-26T02:15:00Z"
    candidate = latest.chain.load_candidate_module()
    monkeypatch.setattr(latest.chain, "load_candidate_module", lambda: candidate)
    monkeypatch.setattr(candidate, "source_bytes", lambda _get, path, ref: path.encode())
    monkeypatch.setattr(candidate, "verify", lambda *_: {"run_id": 77, "updated_at": "2026-11-26T02:00:00Z"})
    return rows


@pytest.mark.parametrize(
    "refusal",
    [
        "Wait: main tip bbbbbbbbb has no macOS dispatch yet",
        "Wait: main tip bbbbbbbbb: macOS dispatch 9 is in_progress",
        "ChainError: main tip bbbbbbbbb: macOS dispatch 9 ended failure; fix main first",
        "ChainError: main run 9 (macos-latest): missing or ambiguous main job: End-to-end web-1 (macos-latest)",
    ],
)
def test_signing_refuses_a_candidate_without_main_green_macos_lane_on_its_base(latest, monkeypatch, refusal):
    rows = _green_candidate(latest, monkeypatch)
    kind, message = refusal.split(": ", 1)

    def gate(_read, sha, attempts):
        assert (sha, attempts) == (BASE, candidate_attempts(latest))
        raise getattr(latest.chain, kind)(message)

    monkeypatch.setattr(latest.chain, "main_gate", gate)
    with pytest.raises(latest.ChainError, match=r"macOS|macos"):
        latest.signing_candidate(TAG, MERGE, TITLE, read=rows.get, configured_run="77")


def test_signing_refuses_a_release_commit_that_changes_more_than_release_lines(latest, monkeypatch):
    rows = _green_candidate(latest, monkeypatch)
    rows[f"compare/{BASE}...{HEAD}"] = release_diff('@@ -9 +9 @@\n-dependencies = []\n+dependencies = ["x"]')
    monkeypatch.setattr(latest.chain, "main_gate", lambda *_: pytest.fail("judged lanes for foreign content"))
    with pytest.raises(latest.ChainError, match=r"pyproject\.toml changes more than its version"):
        latest.signing_candidate(TAG, MERGE, TITLE, read=rows.get, configured_run="77")


def test_signing_fails_closed_when_main_lanes_on_the_base_cannot_be_read(latest, monkeypatch):
    rows = _green_candidate(latest, monkeypatch)  # no CI run listing of BASE at all
    with pytest.raises(latest.ChainError, match="CI run listing"):
        latest.signing_candidate(TAG, MERGE, TITLE, read=rows.get, configured_run="77")


RERUN_EVIDENCE = {
    "run_id": 46150315101,
    "run_attempt": 2,
    "job_count": 65,
    "head": HEAD,
    "tree": TREE,
    "source_commit": MERGE,
    "reruns": [{"job": "Test (macos-latest, Python 3.15, integration)", "attempt": 2, "first_conclusion": "failure"}],
    "artifacts": {
        "notifier": {"id": 30, "digest": "sha256:" + "3" * 64, "job": "Heinzel Notifier (macOS app)", "attempt": 1},
        "release-candidate-source": {"id": 10, "job": "Release candidate source", "attempt": 1},
    },
}


def test_signing_outputs_name_the_attempt_reruns_and_admitted_artifacts(latest):
    lines = dict(line.split("=", 1) for line in latest.signing_outputs(RERUN_EVIDENCE).splitlines())
    assert lines["candidate_run"] == "46150315101"
    assert lines["candidate_attempt"] == "2"
    assert (lines["candidate_checkout"], lines["candidate_head"]) == (MERGE, HEAD)
    assert json.loads(lines["candidate_artifacts"]) == {
        "ids": {"notifier": 30, "release-candidate-source": 10},
        "digests": {"notifier": "sha256:" + "3" * 64},
    }
    assert json.loads(lines["candidate_reruns"]) == RERUN_EVIDENCE["reruns"]
    assert lines["candidate_provenance"] == (
        "Release candidate: CI run 46150315101 attempt 2 of the same head and tree, 65 jobs. "
        "Rerun jobs: Test (macos-latest, Python 3.15, integration) (failure on attempt 1, passed on attempt 2)."
    )
    original = RERUN_EVIDENCE | {"run_attempt": 1, "reruns": []}
    assert "candidate_provenance=\n" in latest.signing_outputs(original)


@pytest.mark.parametrize("provenance", ["", "Release candidate: CI run 7 attempt 2, rerun jobs: CI OK."])
def test_release_notes_carry_the_rerun_provenance_only_when_there_was_one(tmp_path, provenance):
    script = workflow_step("publish.yml", "publish", "Write release notes")
    uv = tmp_path / "uv"
    uv.write_text("#!/bin/sh\necho '## Notes'\n", encoding="utf-8")
    uv.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "TAG": TAG, "CANDIDATE_PROVENANCE": provenance}
    subprocess.run(["bash", "-e", "-c", script], cwd=tmp_path, env=env, check=True, timeout=scaled(15))
    notes = (tmp_path / "release-notes.md").read_text(encoding="utf-8")
    assert notes == ("## Notes\n" + (f"\n{provenance}\n" if provenance else ""))
    jobs = yaml.safe_load((ROOT / ".github/workflows/publish.yml").read_text(encoding="utf-8"))["jobs"]
    promote = jobs["promote"]
    assert promote["outputs"]["candidate_provenance"] == "${{ steps.signing-source.outputs.candidate_provenance }}"
    step = next(step for step in promote["steps"] if step.get("id") == "promote")
    assert step["env"]["APPROVED_ARTIFACTS"] == "${{ steps.signing-source.outputs.candidate_artifacts }}"
