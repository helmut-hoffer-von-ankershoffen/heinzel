"""The on-demand candidate base (ADR 0114): a merged main commit whose tree is tested, never one on a red main."""

import importlib.util
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
import yaml

from heinzel.testing import scaled

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("release_base", ROOT / "scripts/release_base.py")
assert SPEC
assert SPEC.loader
base = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = base
SPEC.loader.exec_module(base)
Run, Commit = base.Run, base.Commit
PINS = {base.WORKFLOW: "e" * 64, base.RECORDER: "f" * 64}


def passed(run_id=1, attempt=1):
    return Run(run_id, attempt, "completed", "success", gate=True)


def failed(run_id=1, attempt=2):
    return Run(run_id, attempt, "completed", "failure")


def commit(n, *, push=(), macos=(), receipt=False):
    return Commit(f"{n:040x}", f"{n + 1000:040x}", list(push), list(macos), receipt)


def test_a_chain_of_tree_identical_receipts_from_a_passed_push_run_is_the_base():
    commits = [commit(1, push=[passed()], macos=[passed(2)]), commit(2, receipt=True), commit(3, receipt=True)]
    assert base.choose(commits) is commits[2]  # no wait for main's own push run or macOS lane on it


def test_one_commit_without_a_receipt_breaks_the_chain_until_a_push_run_passes_at_or_after_it():
    commits = [commit(1, push=[passed()]), commit(2), commit(3, receipt=True)]
    assert base.choose(commits) is commits[0]
    with pytest.raises(base.Wait, match="no tested base contains"):
        base.choose(commits, contains=commits[2].sha)
    commits[2].push = [passed(9)]
    assert base.choose(commits, contains=commits[1].sha) is commits[2]  # that run's commit becomes the base


def test_a_delegated_batch_commit_passes_without_ci_ok_and_anchors_nothing():
    delegated = Run(5, 1, "completed", "success", gate=False)
    commits = [commit(1, push=[passed()]), commit(2, push=[delegated]), commit(3, push=[passed(6)])]
    assert base.tested(commits) == [True, False, True]


def test_no_passed_push_run_in_the_window_waits():
    with pytest.raises(base.Wait, match="no passed main push run"):
        base.choose([commit(1, receipt=True)])


@pytest.mark.parametrize("kind", ["push", "macos"])
def test_a_failed_retry_on_an_ancestor_after_the_last_pass_refuses(kind):
    commits = [commit(1, push=[passed()], macos=[passed(2)]), commit(2, **{kind: [failed()]}), commit(3, receipt=True)]
    commits[1].receipt = True
    with pytest.raises(base.BaseError, match="red"):
        base.choose(commits)


def test_a_later_pass_of_the_same_kind_clears_an_older_failure():
    commits = [
        commit(1, push=[passed()], macos=[failed(2)]),
        commit(2, receipt=True, macos=[passed(3)]),
        commit(3, receipt=True),
    ]
    assert base.choose(commits) is commits[2]


def test_a_failed_coalesced_lane_on_a_descendant_covers_the_base():
    # The macOS lane last passed on 1; it ran next on 4 (coalesced over 2 and 3) and failed. A base at 3 is refused.
    commits = [commit(1, push=[passed()], macos=[passed(2)]), commit(2, receipt=True), commit(3, receipt=True)]
    commits.append(commit(4, macos=[failed(7)]))
    with pytest.raises(base.BaseError, match="covering"):
        base.red(commits, 2)


def test_a_descendant_does_not_cover_a_base_with_its_own_decisive_run():
    commits = [commit(1, push=[passed()], macos=[passed(2)]), commit(2, push=[failed(3)])]
    base.red(commits, 0)


@pytest.mark.parametrize(
    "run",
    [
        Run(3, 1, "completed", "failure"),  # its one retry is due
        Run(3, 2, "in_progress", None),  # its retry runs
    ],
)
def test_a_first_attempt_failure_waits_for_its_retry_instead_of_spending_a_candidate(run):
    commits = [commit(1, push=[passed()], macos=[passed(2)]), commit(2, macos=[run], receipt=True)]
    with pytest.raises(base.Wait, match="retry"):
        base.choose(commits)


def test_cancelled_and_running_first_attempts_say_nothing():
    assert base.verdict([Run(1, 1, "completed", "cancelled")]) is None
    assert base.verdict([Run(1, 1, "in_progress", None)]) == "running"
    assert base.verdict([]) is None
    assert base.verdict([failed(1), passed(2)]) == "pass"  # the newest run decides


def test_a_requested_commit_outside_the_window_is_refused():
    with pytest.raises(base.BaseError, match="not among"):
        base.choose([commit(1, push=[passed()])], contains="9" * 40)


def receipt(**change):
    value = {
        "schema": 1,
        "repository": base.REPOSITORY,
        "pr": 7,
        "head": "a" * 40,
        "commit": "b" * 40,
        "tree": "c" * 40,
        "run_id": 11,
        "run_attempt": 1,
        "sources": PINS,
    }
    return value | change


RUN = {"id": 11, "head_sha": "a" * 40}


def test_a_receipt_admits_only_its_own_first_attempt_on_exactly_the_merged_tree():
    base.check_receipt(receipt(), RUN, "c" * 40, PINS)
    for change, message in [
        ({"tree": "d" * 40}, "tree differs"),
        ({"run_attempt": 2}, "another attempt"),
        ({"run_id": 12}, "another attempt"),
        ({"head": "d" * 40}, "another head"),
        ({"sources": {**PINS, base.RECORDER: "0" * 64}}, "differs from main"),
        ({"repository": "someone/else"}, "another repository"),
        ({"schema": 2}, "malformed"),
    ]:
        with pytest.raises(base.BaseError, match=message):
            base.check_receipt(receipt(**change), RUN, "c" * 40, PINS)


def zipped(payload):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr(base.RECEIPT_FILE, json.dumps(payload))
    return data.getvalue()


class Api:
    """A fake GitHub: one merged PR for commit B with one green first-attempt run and its receipt."""

    def __init__(self, run, artifact=b""):
        self.run, self.artifact = run, artifact

    def read(self, path):
        if path.startswith("commits/") and path.endswith("/pulls"):
            return [{"merge_commit_sha": "b" * 40, "merged_at": "x", "head": {"sha": "a" * 40}}]
        if path.startswith("actions/workflows/ci.yml/runs?event=pull_request"):
            return {"workflow_runs": [self.run]}
        if path.startswith("actions/runs/11/attempts/1/jobs"):
            jobs = [
                {"id": 1, "name": "CI OK", "conclusion": "success"},
                {"id": 2, "name": "x", "conclusion": "skipped"},
            ]
            return {"total_count": 2, "jobs": jobs}
        if path.startswith("actions/runs/11/artifacts"):
            return {"artifacts": [{"id": 5, "name": base.ARTIFACT, "expired": False}]}
        raise AssertionError(path)

    def download(self, artifact):
        assert artifact == 5
        return self.artifact


GREEN = {
    "id": 11,
    "head_sha": "a" * 40,
    "run_attempt": 1,
    "status": "completed",
    "conclusion": "success",
    "path": base.WORKFLOW,
    "head_repository": {"full_name": base.REPOSITORY},
}


@pytest.mark.parametrize(
    ("run", "tree", "found"),
    [
        (GREEN, "c" * 40, True),
        (GREEN, "d" * 40, False),  # main moved between the run and the merge: another tree
        (GREEN | {"run_attempt": 2}, "c" * 40, False),  # only the first attempt counts
        (GREEN | {"conclusion": "failure"}, "c" * 40, False),
        (GREEN | {"head_repository": {"full_name": "fork/heinzel"}}, "c" * 40, False),
    ],
)
def test_has_receipt_reads_the_merged_pull_requests_green_first_attempt(run, tree, found):
    api = Api(run, zipped(receipt()))
    merged = Commit("b" * 40, tree)
    assert base.has_receipt(api.read, api.download, merged, PINS) is found


def test_record_binds_the_checkout_tree_of_a_same_repository_pull_request_run(tmp_path, monkeypatch):
    for path in (base.WORKFLOW, base.RECORDER):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(path)
    event = tmp_path / "event.json"
    pull = {"number": 7, "head": {"sha": "a" * 40, "repo": {"full_name": base.REPOSITORY}}}
    event.write_text(json.dumps({"pull_request": pull}))
    answers = {("rev-parse", "HEAD"): "b" * 40, ("rev-parse", "HEAD^{tree}"): "c" * 40}
    monkeypatch.setattr(base, "git", lambda *args: answers[args])
    env = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_REPOSITORY": base.REPOSITORY,
        "GITHUB_EVENT_PATH": str(event),
        "GITHUB_SHA": "b" * 40,
        "GITHUB_RUN_ID": "11",
        "GITHUB_RUN_ATTEMPT": "1",
    }
    proof = base.record(tmp_path, env)
    assert proof["tree"] == "c" * 40
    assert proof["commit"] == "b" * 40
    assert proof["head"] == "a" * 40
    assert proof["sources"] == base.sources(tmp_path)
    base.check_receipt(proof, RUN, "c" * 40, base.sources(tmp_path))
    with pytest.raises(base.BaseError, match="pull requests only"):
        base.record(tmp_path, env | {"GITHUB_EVENT_NAME": "push"})
    with pytest.raises(base.BaseError, match="differs from the run"):
        base.record(tmp_path, env | {"GITHUB_SHA": "d" * 40})
    pull["head"]["repo"]["full_name"] = "fork/heinzel"
    event.write_text(json.dumps({"pull_request": pull}))
    with pytest.raises(base.BaseError, match="fork"):
        base.record(tmp_path, env)


def test_git_reads_the_checkout_it_runs_in(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, timeout=scaled(30))
    (tmp_path / "f").write_text("x")
    subprocess.run(["git", "-C", str(tmp_path), "add", "f"], check=True, timeout=scaled(30))
    subprocess.run(
        ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "c"],
        check=True,
        timeout=scaled(30),
    )
    monkeypatch.chdir(tmp_path)
    assert base.SHA.fullmatch(base.git("rev-parse", "HEAD^{tree}"))


def test_ci_records_and_uploads_the_receipt_on_same_repository_pull_requests_only():
    workflow = yaml.safe_load((ROOT / base.WORKFLOW).read_text())
    steps = workflow["jobs"]["changes"]["steps"]
    assert workflow["jobs"]["changes"]["name"] == base.RECEIPT_JOB
    record_step = next(step for step in steps if "release_base.py record" in step.get("run", ""))
    upload = next(step for step in steps if step.get("with", {}).get("name") == base.ARTIFACT)
    for step in (record_step, upload):
        assert "github.event_name == 'pull_request'" in step["if"]
        assert "github.event.pull_request.head.repo.full_name == github.repository" in step["if"]
    assert record_step["run"].startswith("python3 -I ")
    assert upload["with"]["path"] == f"reports/{base.RECEIPT_FILE}"
    assert upload["with"]["if-no-files-found"] == "error"


def main_row(run_id, sha, event="push", **change):
    title = f"{base.MACOS_TITLE}{sha}" if event == "workflow_dispatch" else "CI"
    row = {
        "id": run_id,
        "head_sha": sha,
        "head_branch": "main",
        "event": event,
        "display_title": title,
        "path": base.WORKFLOW,
        "head_repository": {"full_name": base.REPOSITORY},
        "run_attempt": 1,
        "status": "completed",
        "conclusion": "success",
    }
    return row | change


class Main:
    """A fake main: three first-parent commits, 1 with passed lanes, 2 and 3 merged with receipts."""

    def __init__(self, rows):
        self.shas = [f"{n:040x}" for n in (1, 2, 3)]
        self.rows = rows
        self.seen = []

    def read(self, path):
        self.seen.append(path)
        for index, sha in enumerate(self.shas):
            if path == f"commits/{sha}":
                parents = [{"sha": self.shas[index - 1]}] if index else []
                return {"sha": sha, "commit": {"tree": {"sha": f"{index + 1000:040x}"}}, "parents": parents}
            if path.startswith(f"actions/workflows/ci.yml/runs?head_sha={sha}"):
                return {"workflow_runs": self.rows.get(sha, [])}
        if "/attempts/" in path:
            return {"total_count": 1, "jobs": [{"id": 1, "name": "CI OK", "conclusion": "success"}]}
        if path.endswith("/pulls"):
            return []
        raise AssertionError(path)


def test_collect_reads_runs_and_only_the_receipts_after_the_newest_passed_push_run():
    sha = f"{1:040x}"
    fake = Main({sha: [main_row(1, sha), main_row(2, sha, "workflow_dispatch"), main_row(3, sha, "pull_request")]})
    commits = base.collect(fake.read, lambda _: b"", f"{3:040x}", PINS)
    assert [c.sha for c in commits] == fake.shas
    assert [len(c.push) for c in commits] == [1, 0, 0]
    assert [len(c.macos) for c in commits] == [1, 0, 0]
    assert commits[0].push[0].gate is True
    assert not any(path.startswith(f"commits/{sha}/pulls") for path in fake.seen)
    assert base.choose(commits) is commits[0]  # 2 and 3 have no receipt


def test_main_runs_skip_foreign_rows_and_refuse_a_malformed_one():
    sha = f"{1:040x}"
    rows = [
        main_row(1, sha, head_branch="other"),
        main_row(2, sha, path="x.yml"),
        main_row(3, sha, "workflow_dispatch", display_title="CI macOS main other"),
        main_row(4, sha, status="in_progress", conclusion=None),
    ]
    push, macos = base.main_runs(Main({sha: rows}).read, sha)
    assert push == [Run(4, 1, "in_progress", None, None)]
    assert macos == []
    with pytest.raises(base.BaseError, match="malformed run"):
        base.main_runs(Main({sha: [main_row(5, sha, run_attempt=0)]}).read, sha)
    with pytest.raises(base.BaseError, match="cannot read"):
        base.main_runs(lambda _: None, sha)


def test_the_cli_prints_the_base_waits_or_refuses(monkeypatch, capsys):
    head = f"{3:040x}"
    commits = [commit(1, push=[passed()]), commit(2, receipt=True)]
    monkeypatch.setattr(base, "collect", lambda *_: commits)
    monkeypatch.setattr(sys, "argv", ["release_base.py", "base", "--head", head])
    assert base.main() == 0
    assert json.loads(capsys.readouterr().out)["base"] == commits[1].sha
    commits[1].macos = [Run(9, 1, "completed", "failure")]
    assert base.main() == base.WAIT
    commits[1].macos = [failed(9)]
    assert base.main() == 1
    assert "refused: main is red" in capsys.readouterr().err


def test_the_cli_records_a_receipt(monkeypatch, tmp_path):
    monkeypatch.setattr(base, "record", lambda root, env: {"tree": "c" * 40})
    output = tmp_path / "reports" / base.RECEIPT_FILE
    monkeypatch.setattr(sys, "argv", ["release_base.py", "record", "--output", str(output)])
    assert base.main() == 0
    assert json.loads(output.read_text()) == {"tree": "c" * 40}
