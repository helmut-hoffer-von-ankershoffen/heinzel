"""The on-demand candidate base (ADR 0114): a merged main commit whose tree is tested, never one on a red main."""

import base64
import hashlib
import importlib.util
import io
import json
import re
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


@pytest.mark.parametrize("conclusion", sorted(base.SILENT))
def test_a_retry_that_ends_without_a_result_is_a_failure_not_a_silence(conclusion):
    """GitHub lists only the latest attempt: the red first attempt is no longer to be seen."""
    retry = Run(5, 2, "completed", conclusion)
    assert base.verdict([retry]) == base.verdict([passed(4), retry]) == "fail"
    assert base.verdict([retry, running(9)]) == "retry"
    assert base.verdict([retry, passed(9)]) == "pass"
    commits = [commit(1, push=[passed()], macos=[passed(2)]), commit(2, push=[retry], receipt=True)]
    commits.append(commit(3, push=[passed(9)]))  # another tree passed: that does not decide the base's own failure
    with pytest.raises(base.BaseError, match="main is red"):
        base.red(commits, 1)


def test_a_requested_commit_outside_the_window_is_refused():
    with pytest.raises(base.BaseError, match="not among"):
        base.choose([commit(1, push=[passed()])], contains="9" * 40)


def running(run_id, attempt=1):
    return Run(run_id, attempt, "in_progress", None)


def cancelled(run_id):
    return Run(run_id, 1, "completed", "cancelled")


@pytest.mark.parametrize(
    ("runs", "expected"),
    [
        ([failed(5), running(9)], "retry"),  # a newer run still going never clears a failed retry: wait
        ([failed(5), Run(9, 1, "queued", None)], "retry"),
        ([failed(5), cancelled(9)], "fail"),  # a cancelled newer run says nothing
        ([failed(5), cancelled(9), running(10)], "retry"),
        ([passed(5), running(9)], "pass"),
        ([running(9)], "running"),  # only runs still going: never green
        ([passed(5), Run(9, 1, "completed", "success", gate=False)], "pass"),  # delegated says nothing
        ([failed(5), Run(9, 1, "completed", "success", gate=False)], "fail"),
    ],
)
def test_the_newest_completed_not_cancelled_run_decides(runs, expected):
    assert base.verdict(runs) == expected


@pytest.mark.parametrize("newer", [running(9), Run(9, 1, "queued", None), cancelled(9)])
@pytest.mark.parametrize("on_ancestor", [False, True])
def test_dispatching_the_lane_again_never_turns_a_red_main_into_a_base(newer, on_ancestor):
    commits = [commit(1, push=[passed()], macos=[passed(2)]), commit(2, receipt=True), commit(3, receipt=True)]
    commits[1].macos = [failed(5), newer]
    if not on_ancestor:
        commits.pop()
    with pytest.raises((base.BaseError, base.Wait)):
        base.choose(commits)


HEAD, BASE, MERGE, TREE, MERGED = (c * 40 for c in "abcde")
PULL = {
    "number": 7,
    "merge_commit_sha": MERGED,
    "merged_at": "2026-12-13T10:00:00Z",
    "base": {"ref": "main"},
    "head": {"sha": HEAD, "ref": "feat/x"},
}
RUN = {
    "id": 11,
    "event": "pull_request",
    "head_sha": HEAD,
    "run_attempt": 1,
    "status": "completed",
    "conclusion": "success",
    "path": base.WORKFLOW,
    "head_repository": {"full_name": base.REPOSITORY},
    "head_branch": "feat/x",
    "pull_requests": [],  # what GitHub returns once the pull request merged
}
FILES = {base.WORKFLOW: b"workflow", base.RECORDER: b"recorder"}
PINS = {path: hashlib.sha256(data).hexdigest() for path, data in FILES.items()}


def receipt(**change):
    value = {
        "schema": 1,
        "repository": base.REPOSITORY,
        "pr": 7,
        "head": HEAD,
        "base": BASE,
        "base_ref": "main",
        "commit": MERGE,
        "tree": TREE,
        "run_id": 11,
        "run_attempt": 1,
        "sources": PINS,
    }
    return value | change


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"tree": "f" * 40}, "tree differs"),
        ({"run_attempt": 2}, "another attempt"),  # later than the run's own latest attempt
        ({"run_attempt": 0}, "another attempt"),
        ({"run_attempt": True}, "another attempt"),
        ({"run_id": 12}, "another attempt"),
        ({"head": "f" * 40}, "another head"),
        ({"pr": 8}, "another pull request"),
        ({"base_ref": "stack"}, "another branch"),
        ({"commit": "not-a-sha"}, "malformed receipt identities"),
        ({"repository": "someone/else"}, "another repository"),
        ({"schema": 2}, "malformed"),
    ],
)
def test_a_receipt_binds_pull_request_head_base_attempt_and_tree(change, message):
    base.check_receipt(receipt(), RUN, PULL, TREE)
    with pytest.raises(base.BaseError, match=message):
        base.check_receipt(receipt(**change), RUN, PULL, TREE)


def zipped(payload, name=None, extra=False):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr(name or base.RECEIPT_FILE, payload if isinstance(payload, str) else json.dumps(payload))
        if extra:
            archive.writestr("other", "x")
    return data.getvalue()


JOBS = [
    {"id": 1, "name": "CI OK", "conclusion": "success"},
    {
        "id": 2,
        "name": base.RECEIPT_JOB,
        "conclusion": "success",
        "started_at": "2026-12-13T09:00:00Z",
        "completed_at": "2026-12-13T09:02:00Z",
    },
]
ARTIFACT = {
    "id": 5,
    "name": base.ARTIFACT,
    "expired": False,
    "created_at": "2026-12-13T09:01:00Z",
}


class Api:
    """A fake GitHub around merged commit MERGED of pull request 7, tested as merge commit MERGE."""

    def __init__(self, **change):
        self.pulls = change.get("pulls", [PULL])
        self.runs = change.get("runs", [RUN])
        self.jobs = change.get("jobs", JOBS)
        self.earlier = change.get("earlier", {})
        self.artifacts = change.get("artifacts", [ARTIFACT])
        self.archive = change.get("archive", zipped(receipt()))
        tested = {"sha": MERGE, "commit": {"tree": {"sha": TREE}}, "parents": [{"sha": BASE}, {"sha": HEAD}]}
        self.tested = change.get("tested", tested)
        self.files = change.get("files", FILES)

    def read(self, path):
        if path == f"commits/{MERGED}/pulls":
            return self.pulls
        if path.startswith("actions/workflows/ci.yml/runs?event=pull_request"):
            return {"total_count": len(self.runs), "workflow_runs": self.runs}
        if attempt := re.match(r"actions/runs/1[12]/attempts/(\d)/jobs", path):
            jobs = self.earlier.get(int(attempt[1]), self.jobs)
            return {"total_count": len(jobs), "jobs": jobs}
        if re.match(r"actions/runs/1[12]/artifacts", path):
            return {"total_count": len(self.artifacts), "artifacts": self.artifacts}
        if path == f"commits/{MERGE}":
            return self.tested
        if path.startswith("contents/"):
            name = path.removeprefix("contents/").split("?")[0]
            return {"encoding": "base64", "type": "file", "content": base64.b64encode(self.files[name]).decode()}
        raise AssertionError(path)

    def download(self, artifact):
        assert artifact == 5
        return self.archive


def found(api, tree=TREE, walked=frozenset({BASE})):
    return base.has_receipt(api.read, api.download, Commit(MERGED, tree), PINS, walked)


def test_has_receipt_accepts_the_merged_pull_requests_own_green_first_attempt():
    assert found(Api())


@pytest.mark.parametrize(
    "api",
    [
        Api(runs=[RUN | {"conclusion": "failure"}]),
        Api(runs=[RUN | {"head_repository": {"full_name": "fork/heinzel"}}]),
        Api(runs=[RUN | {"event": "workflow_dispatch"}]),
        Api(runs=[RUN | {"head_branch": "other"}]),  # a run of another branch at the same head
        Api(runs=[RUN, RUN | {"id": 12}], archive=zipped(receipt(run_id=12, pr=8))),  # newest run: a stacked PR's
        Api(runs=[RUN, RUN | {"id": 12}]),  # the newest run of the head has no receipt of its own
        Api(runs=[RUN, RUN | {"id": 12, "conclusion": "failure"}]),  # the newest run of that head decides
        Api(pulls=[PULL, PULL | {"number": 9}]),  # two merged pull requests: ambiguous
        Api(pulls=[PULL | {"base": {"ref": "stack"}}]),
        Api(pulls=[]),
        Api(jobs=[{"id": 1, "name": "CI OK", "conclusion": "success"}, JOBS[1] | {"conclusion": "failure"}]),
        Api(jobs=JOBS[1:]),  # no CI OK
        Api(artifacts=[]),
        Api(artifacts=[ARTIFACT, ARTIFACT | {"id": 6}]),
        Api(artifacts=[ARTIFACT | {"expired": True}]),
        Api(artifacts=[ARTIFACT | {"created_at": "2026-12-13T08:00:00Z"}]),  # not from the receipt job's attempt
        Api(archive=zipped(receipt(), extra=True)),
        Api(archive=zipped("x" * (base.MAX_RECEIPT + 1))),
        Api(archive=b"not a zip"),
        Api(archive=b"x" * (base.MAX_ARCHIVE + 1)),
        Api(archive=zipped("{not json")),
        Api(archive=zipped('{"schema": 1, "schema": 1}')),  # duplicate keys
        Api(archive=zipped(receipt(pr=8))),
        Api(archive=zipped(receipt(sources={**PINS, base.RECORDER: "0" * 64}))),
        Api(tested={"sha": MERGE, "commit": {"tree": {"sha": "f" * 40}}, "parents": [{"sha": BASE}, {"sha": HEAD}]}),
        Api(tested={"sha": MERGE, "commit": {"tree": {"sha": TREE}}, "parents": [{"sha": "f" * 40}, {"sha": HEAD}]}),
        Api(tested=[]),
        # R6: the receipt's recorded parent is not the tested merge's first parent, or the merge is not [base, head]
        Api(archive=zipped(receipt(base="f" * 40))),
        Api(tested={"sha": MERGE, "commit": {"tree": {"sha": TREE}}, "parents": [{"sha": HEAD}, {"sha": BASE}]}),
        Api(tested={"sha": MERGE, "commit": {"tree": {"sha": TREE}}, "parents": [{"sha": BASE}]}),  # merge queue
        Api(tested={"sha": MERGE, "commit": {"tree": {"sha": TREE}}, "parents": []}),
        Api(
            tested={
                "sha": MERGE,
                "commit": {"tree": {"sha": TREE}},
                "parents": [{"sha": BASE}, {"sha": HEAD}, {"sha": "f" * 40}],
            }
        ),
        Api(files={**FILES, base.RECORDER: b"changed"}),  # the merged recorder is not main's
    ],
)
def test_has_receipt_fails_closed(api):
    assert not found(api)


def job(number, name, conclusion):
    return {"id": number, "name": name, "conclusion": conclusion}


UNIT = "Test (ubuntu-24.04, Python 3.15, unit)"
FAILED = [job(1, "CI OK", "failure"), JOBS[1], job(3, UNIT, "failure"), job(4, "Sonar scan", "failure")]
"""Attempt 1 of the CI run 50976240794 of pull request 1452, 22 December 2026; its attempt 2 passed all of it."""
PASSED_AGAIN = [*JOBS, job(3, UNIT, "success"), job(4, "Sonar scan", "success")]
MATRIX = job(5, "Consumer (${{ matrix.name }})", "cancelled")


@pytest.mark.parametrize(
    ("attempts", "jobs", "earlier", "counts"),
    [
        (2, PASSED_AGAIN, {1: FAILED}, True),
        (3, PASSED_AGAIN, {1: FAILED, 2: FAILED}, True),
        (4, PASSED_AGAIN, {1: FAILED, 2: FAILED, 3: FAILED}, False),  # past the limit
        (2, [*JOBS, job(3, UNIT, "skipped"), job(4, "Sonar scan", "success")], {1: FAILED}, False),  # a hidden failure
        (2, [*JOBS, job(4, "Sonar scan", "success")], {1: FAILED}, False),
        (3, PASSED_AGAIN, {1: FAILED, 2: [*JOBS, job(6, "macOS tests", "failure")]}, False),  # any earlier attempt
        (2, JOBS, {1: [*JOBS, job(6, "macOS tests", "cancelled")]}, False),
        (2, PASSED_AGAIN, {1: [*FAILED, MATRIX]}, True),  # a matrix that attempt never expanded
        (2, [job(1, "CI OK", "success"), JOBS[1], job(3, UNIT, "failure")], {1: FAILED}, False),
        (True, JOBS, {}, False),
        (None, JOBS, {}, False),
    ],
    ids=[
        "green-rerun",
        "third",
        "fourth",
        "skipped",
        "absent",
        "second-failed",
        "cancelled",
        "matrix",
        "red",
        "bool",
        "none",
    ],
)
def test_a_pull_request_that_passed_on_a_rerun_counts_when_nothing_red_was_left_out(attempts, jobs, earlier, counts):
    api = Api(runs=[RUN | {"run_attempt": attempts}], jobs=jobs, earlier=earlier)
    assert found(api) is counts


def test_the_receipt_of_a_rerun_is_the_one_its_job_uploaded_last():
    late = JOBS[1] | {"started_at": "2026-12-13T11:00:00Z", "completed_at": "2026-12-13T11:02:00Z"}
    both = [ARTIFACT | {"id": 6}, ARTIFACT | {"created_at": "2026-12-13T11:01:00Z"}]
    rerun = {"runs": [RUN | {"run_attempt": 2}], "jobs": [JOBS[0], late], "earlier": {1: FAILED[:2]}}
    assert found(Api(**rerun, artifacts=both, archive=zipped(receipt(run_attempt=2))))
    assert not found(Api(**rerun, artifacts=both[:1]))  # only the earlier attempt's upload


def test_has_receipt_needs_the_merged_tree_and_a_main_base():
    assert not found(Api(), tree="f" * 40)  # main moved between the run and the merge
    assert not found(Api(), walked=frozenset({"f" * 40}))  # the tested base is no main commit before this one
    # a recorded parent that is a walked main commit but not the tested merge's first parent is still refused
    assert not found(Api(archive=zipped(receipt(base="f" * 40))), walked=frozenset({BASE, "f" * 40}))


@pytest.mark.parametrize("error", [NotImplementedError, RuntimeError, __import__("zlib").error, EOFError])
def test_unreadable_archive_shapes_are_no_receipt(monkeypatch, error):
    def broken(*_, **__):
        raise error

    api = Api()
    monkeypatch.setattr(base.zipfile, "ZipFile", broken)
    assert not found(api)


def test_a_cut_off_listing_is_a_tool_error():
    with pytest.raises(base.ToolError, match="incomplete"):
        base.listing({"total_count": 2, "workflow_runs": [{}]}, "workflow_runs")
    with pytest.raises(base.ToolError):
        base.listing(None, "artifacts")


def event_file(tmp_path, *, repo=base.REPOSITORY, base_ref="main", base_sha=BASE, head=HEAD):
    event = tmp_path / f"event-{len(list(tmp_path.glob('event-*.json')))}.json"  # each call its own payload
    pull = {
        "number": 7,
        "head": {"sha": head, "repo": {"full_name": repo}},
        "base": {"sha": base_sha, "ref": base_ref},
    }
    event.write_text(json.dumps({"pull_request": pull}))
    return event


def test_record_binds_the_checkout_tree_of_a_same_repository_pull_request_into_main(tmp_path, monkeypatch):
    for path in (base.WORKFLOW, base.RECORDER):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(path)
    stale = "f" * 40  # the payload's base.sha: main moved since the branch was cut
    answers = {
        ("rev-parse", "HEAD"): MERGE,
        ("rev-parse", "HEAD^{tree}"): TREE,
        ("rev-list", "--parents", "-n", "1", MERGE): f"{MERGE} {BASE} {HEAD}",
        ("cat-file", "-t", BASE): "commit",
        ("cat-file", "-t", HEAD): "commit",
    }
    monkeypatch.setattr(base, "git", lambda *args: answers[args])
    env = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_REPOSITORY": base.REPOSITORY,
        "GITHUB_EVENT_PATH": str(event_file(tmp_path, base_sha=stale)),
        "GITHUB_SHA": MERGE,
        "GITHUB_RUN_ID": "11",
        "GITHUB_RUN_ATTEMPT": "1",
    }
    proof = base.record(tmp_path, env)  # the base is the tested merge's first parent, not the stale payload base
    assert (proof["tree"], proof["commit"], proof["head"], proof["base"], proof["pr"]) == (TREE, MERGE, HEAD, BASE, 7)
    assert proof["sources"] == base.sources(tmp_path)
    base.check_receipt(proof, RUN, PULL, TREE)
    with pytest.raises(base.BaseError, match="pull requests only"):
        base.record(tmp_path, env | {"GITHUB_EVENT_NAME": "push"})
    with pytest.raises(base.BaseError, match="canonical"):
        base.record(tmp_path, env | {"GITHUB_REPOSITORY": "fork/heinzel"})
    with pytest.raises(base.BaseError, match="differs from the run"):
        base.record(tmp_path, env | {"GITHUB_SHA": "f" * 40})
    with pytest.raises(base.BaseError, match="fork"):
        base.record(tmp_path, env | {"GITHUB_EVENT_PATH": str(event_file(tmp_path, repo="fork/heinzel"))})
    with pytest.raises(base.BaseError, match="into main"):
        base.record(tmp_path, env | {"GITHUB_EVENT_PATH": str(event_file(tmp_path, base_ref="stack"))})


def run_git(repo, *args):
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    return subprocess.run(
        ["git", "-C", str(repo), *identity, *args], check=True, capture_output=True, text=True, timeout=scaled(30)
    ).stdout.strip()


def commit_file(repo, name, text):
    (repo / name).write_text(text)
    run_git(repo, "add", name)
    run_git(repo, "commit", "-qm", name)
    return run_git(repo, "rev-parse", "HEAD")


@pytest.fixture
def checkout(tmp_path):
    """A pull request run's checkout: main moved after the branch was cut, HEAD is the test merge onto main's head."""
    repo = tmp_path / "repo"
    repo.mkdir()
    run_git(repo, "init", "-q", "-b", "main")
    for path in (base.WORKFLOW, base.RECORDER):
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(path)
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-qm", "root")
    cut = run_git(repo, "rev-parse", "HEAD")
    run_git(repo, "checkout", "-qb", "feat/x")
    head = commit_file(repo, "feature", "x")
    run_git(repo, "checkout", "-q", "main")
    moved = commit_file(repo, "other", "y")
    run_git(repo, "merge", "-q", "--no-ff", "-m", "test merge", "feat/x")
    merge = run_git(repo, "rev-parse", "HEAD")
    env = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_REPOSITORY": base.REPOSITORY,
        "GITHUB_EVENT_PATH": str(event_file(tmp_path, base_sha=cut, head=head)),
        "GITHUB_SHA": merge,
        "GITHUB_RUN_ID": "11",
        "GITHUB_RUN_ATTEMPT": "1",
    }
    return repo, env, {"cut": cut, "head": head, "moved": moved, "merge": merge}


def test_record_names_the_tested_merges_first_parent_not_the_stale_payload_base(checkout, monkeypatch):
    repo, env, sha = checkout
    monkeypatch.chdir(repo)
    proof = base.record(repo, env)
    assert proof["base"] == sha["moved"] != sha["cut"]  # HEAD^1 of the test merge, the main it was tested on
    assert (proof["commit"], proof["head"]) == (sha["merge"], sha["head"])
    assert proof["tree"] == run_git(repo, "rev-parse", "HEAD^{tree}")
    # the reader's binding holds for exactly this receipt: GitHub shows the merge as [receipt.base, head]
    assert [proof["base"], proof["head"]] == run_git(repo, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:]


def test_record_fails_closed_on_a_merge_queue_commit(checkout, monkeypatch, tmp_path):
    repo, env, sha = checkout
    monkeypatch.chdir(repo)
    with pytest.raises(base.BaseError, match="pull requests only"):
        base.record(repo, env | {"GITHUB_EVENT_NAME": "merge_group"})
    run_git(repo, "reset", "-q", "--hard", sha["moved"])  # a queue's squash: one parent, the head's tree
    run_git(repo, "merge", "-q", "--squash", "feat/x")
    run_git(repo, "commit", "-qm", "queue")
    squash = run_git(repo, "rev-parse", "HEAD")
    with pytest.raises(base.BaseError, match="two parents"):
        base.record(repo, env | {"GITHUB_SHA": squash})


def test_record_fails_closed_when_the_second_parent_is_not_the_pull_requests_head(checkout, monkeypatch, tmp_path):
    repo, env, sha = checkout
    monkeypatch.chdir(repo)
    other = event_file(tmp_path, base_sha=sha["cut"], head=sha["moved"])
    with pytest.raises(base.BaseError, match="second parent"):
        base.record(repo, env | {"GITHUB_EVENT_PATH": str(other)})
    reversed_merge = run_git(repo, "commit-tree", "HEAD^{tree}", "-p", sha["head"], "-p", sha["moved"], "-m", "r")
    run_git(repo, "reset", "-q", "--hard", reversed_merge)
    with pytest.raises(base.BaseError, match="second parent"):
        base.record(repo, env | {"GITHUB_SHA": reversed_merge})


def test_record_fails_closed_on_a_pull_request_into_another_branch(checkout, monkeypatch, tmp_path):
    repo, env, sha = checkout
    monkeypatch.chdir(repo)
    stacked = event_file(tmp_path, base_ref="stack", base_sha=sha["cut"], head=sha["head"])
    with pytest.raises(base.BaseError, match="into main"):
        base.record(repo, env | {"GITHUB_EVENT_PATH": str(stacked)})


def test_record_fails_closed_on_a_missing_parent(checkout, monkeypatch, tmp_path):
    repo, env, sha = checkout
    shallow = tmp_path / "shallow"
    subprocess.run(
        ["git", "clone", "-q", "--depth", "1", f"file://{repo}", str(shallow)],
        check=True,
        capture_output=True,
        timeout=scaled(30),
    )
    monkeypatch.chdir(shallow)
    with pytest.raises(base.BaseError, match="two parents"):  # a shallow checkout shows the merge without parents
        base.record(shallow, env)
    monkeypatch.chdir(repo)
    answers = {
        ("rev-parse", "HEAD"): sha["merge"],
        ("rev-list", "--parents", "-n", "1", sha["merge"]): f"{sha['merge']} {sha['moved']} {sha['head']}",
    }

    def missing(*args):
        if args[0] == "cat-file":
            raise subprocess.CalledProcessError(128, ["git", *args])
        return answers[args]

    monkeypatch.setattr(base, "git", missing)
    with pytest.raises(base.BaseError, match="cannot read the tested merge"):
        base.record(repo, env)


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


def test_ci_records_and_uploads_the_receipt_on_canonical_same_repository_pull_requests_only():
    workflow = yaml.safe_load((ROOT / base.WORKFLOW).read_text())
    job = workflow["jobs"]["changes"]
    steps = job["steps"]
    assert job["name"] == base.RECEIPT_JOB
    # actions: read lets a focused release candidate read its base's main runs (scripts/release_candidate.py select).
    assert job["permissions"] == {"actions": "read", "contents": "read", "pull-requests": "read"}
    checkout = next(i for i, step in enumerate(steps) if "actions/checkout" in step.get("uses", ""))
    record_at = next(i for i, step in enumerate(steps) if "release_base.py record" in step.get("run", ""))
    upload_at = next(i for i, step in enumerate(steps) if step.get("with", {}).get("name") == base.ARTIFACT)
    assert checkout < record_at < upload_at
    for step in (steps[record_at], steps[upload_at]):
        assert "github.event_name == 'pull_request'" in step["if"]
        assert f"github.repository == '{base.REPOSITORY}'" in step["if"]
        assert "github.base_ref == 'main'" in step["if"]  # a pull request into another branch records nothing
        assert "github.event.pull_request.head.repo.full_name == github.repository" in step["if"]
        assert "continue-on-error" not in step  # a required job: a broken recorder fails the run, never hides
    assert steps[record_at]["run"].startswith("python3 -I ")
    assert steps[upload_at]["with"]["path"] == f"reports/{base.RECEIPT_FILE}"
    uploads = [
        step
        for each in workflow["jobs"].values()
        for step in each.get("steps", [])
        if step.get("with", {}).get("name") == base.ARTIFACT
    ]
    assert len(uploads) == 1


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
    """A fake main of first-parent commits 1..n; `rows` holds each commit's CI runs."""

    def __init__(self, rows, n=3, head=None):
        self.shas = [f"{i:040x}" for i in range(1, n + 1)]
        self.rows = rows
        self.head = head or self.shas[-1]
        self.seen = []

    def read(self, path):
        self.seen.append(path)
        if path == "branches/main":
            return {"commit": {"sha": self.head}}
        for index, sha in enumerate(self.shas):
            if path == f"commits/{sha}":
                parents = [{"sha": self.shas[index - 1]}] if index else []
                return {"sha": sha, "commit": {"tree": {"sha": f"{index + 1000:040x}"}}, "parents": parents}
            if path.startswith(f"actions/workflows/ci.yml/runs?head_sha={sha}"):
                rows = self.rows.get(sha, [])
                return {"total_count": len(rows), "workflow_runs": rows}
        if "/attempts/" in path:
            return {"total_count": 1, "jobs": [{"id": 1, "name": "CI OK", "conclusion": "success"}]}
        if path.endswith("/pulls"):
            return []
        if path.startswith("contents/"):
            return {"encoding": "base64", "type": "file", "content": base64.b64encode(b"x").decode()}
        raise AssertionError(path)


def test_collect_stops_at_the_newest_passes_and_reads_receipts_only_after_the_anchor():
    first, second = f"{1:040x}", f"{2:040x}"
    rows = {
        first: [main_row(1, first), main_row(2, first, "workflow_dispatch")],
        second: [main_row(3, second), main_row(4, second, "workflow_dispatch"), main_row(5, second, "pull_request")],
    }
    fake = Main(rows)
    commits = base.collect(fake.read, lambda _: b"", fake.shas[-1], PINS)
    assert [c.sha for c in commits] == fake.shas[1:]  # commit 1 is never read: 2 already decides both kinds
    assert not any(path.startswith(f"commits/{first}") for path in fake.seen)
    assert [len(c.push) for c in commits] == [1, 0]
    assert not any(path.startswith(f"commits/{second}/pulls") for path in fake.seen)
    assert base.choose(commits) is commits[0]  # 3 has no receipt


def test_without_a_recorder_on_main_only_own_push_runs_prove_a_base(capsys):
    sha = f"{1:040x}"

    class NoRecorder(Main):
        def read(self, path):
            if path.startswith("contents/"):
                return {"message": "Not Found"}
            return super().read(path)

    fake = NoRecorder({sha: [main_row(1, sha), main_row(2, sha, "workflow_dispatch")]}, n=2)
    assert base.decide(fake.read, lambda _: b"", fake.shas[-1], None).sha == sha
    assert not any(path.endswith("/pulls") for path in fake.seen)
    assert "no recorder readable" in capsys.readouterr().err


def test_collect_stops_at_the_window(monkeypatch):
    monkeypatch.setattr(base, "WINDOW", 2)
    fake = Main({}, n=5)
    assert len(base.collect(fake.read, lambda _: b"", fake.shas[-1], PINS)) == 2


def test_collect_refuses_a_commit_github_answers_for_another_sha():
    with pytest.raises(base.ToolError, match="cannot read commit"):
        base.collect(lambda _: {"sha": "f" * 40}, lambda _: b"", "a" * 40, PINS)


def test_main_runs_read_ci_ok_only_for_the_deciding_run():
    sha = f"{1:040x}"
    rows = [
        main_row(1, sha, head_branch="other"),
        main_row(2, sha, path="x.yml"),
        main_row(3, sha, "workflow_dispatch", display_title="CI macOS main other"),
        main_row(4, sha, status="in_progress", conclusion=None),
        main_row(6, sha),
        main_row(7, sha),
    ]
    fake = Main({sha: rows})
    push, macos = base.main_runs(fake.read, sha)
    assert [run.id for run in push] == [7, 6, 4]
    assert [run.gate for run in push] == [True, None, None]
    assert macos == []
    assert [path for path in fake.seen if "/attempts/" in path] == [
        "actions/runs/7/attempts/1/jobs?per_page=100&page=1"
    ]
    with pytest.raises(base.ToolError, match="malformed run"):
        base.main_runs(Main({sha: [main_row(5, sha, run_attempt=0)]}).read, sha)
    with pytest.raises(base.ToolError, match="incomplete"):
        base.main_runs(lambda _: None, sha)


def test_a_red_run_that_vanishes_is_remembered_until_the_commit_passes():
    sha, lost = f"{1:040x}", f"{2:040x}"
    rows = [
        main_row(1, sha, conclusion="failure"),
        main_row(2, sha, "workflow_dispatch"),
        main_row(3, sha, conclusion="cancelled"),
    ]
    fake = Main({sha: rows})
    read = base.remembering(fake.read)

    def verdicts():
        return tuple(base.verdict(runs) for runs in base.main_runs(read, sha))

    assert verdicts() == ("retry", "pass")
    fake.rows = {}  # all three are deleted: only the red one is remembered, on its own commit
    assert [run.id for run in base.main_runs(read, sha)[0]] == [1]
    assert verdicts() == ("retry", None)
    assert base.main_runs(read, lost) == ([], [])
    fake.rows = {sha: [main_row(1, sha, run_attempt=2, status="in_progress", conclusion=None)]}
    assert verdicts()[0] == "retry"
    fake.rows = {}  # its retry is deleted while it runs
    assert verdicts()[0] == "retry"
    fake.rows = {sha: [main_row(9, sha)]}
    assert verdicts()[0] == "pass"  # a newer run on that commit
    fake.rows = {sha: [main_row(1, sha, run_attempt=2)]}
    assert verdicts()[0] == "pass"
    fake.rows = {}
    assert verdicts()[0] is None  # it passed in the end: nothing red is left to remember


def test_decide_waits_when_head_is_not_mains_head_or_moves():
    fake = Main({f"{1:040x}": [main_row(1, f"{1:040x}")]}, n=1)
    head = fake.shas[0]
    assert base.decide(fake.read, lambda _: b"", head, None).sha == head
    with pytest.raises(base.Wait, match="no longer at"):
        base.decide(Main({}, n=1, head="f" * 40).read, lambda _: b"", head, None)

    class Moving(Main):
        def read(self, path):
            if path == "branches/main" and self.seen.count("branches/main") >= 1:
                self.seen.append(path)
                return {"commit": {"sha": "f" * 40}}
            return super().read(path)

    moving = Moving({head: [main_row(1, head)]}, n=1)
    with pytest.raises(base.Wait, match="moved past"):
        base.decide(moving.read, lambda _: b"", head, None)
    with pytest.raises(base.ToolError, match="main's head"):
        base.main_head(lambda _: {})


def test_the_cli_prints_the_base_waits_refuses_or_reports_a_tool_error(monkeypatch, capsys):
    head = "a" * 40
    commits = [commit(1, push=[passed()]), commit(2, receipt=True)]
    monkeypatch.setattr(base, "decide", lambda *_: base.choose(commits))
    monkeypatch.setattr(sys, "argv", ["release_base.py", "base", "--head", head])
    assert base.main() == 0
    assert json.loads(capsys.readouterr().out)["base"] == commits[1].sha
    commits[1].macos = [Run(9, 1, "completed", "failure")]
    assert base.main() == base.WAIT
    commits[1].macos = [failed(9)]
    assert base.main() == 1
    assert "refused: main is red" in capsys.readouterr().err

    def broken(*_):
        message = "cut off"
        raise base.ToolError(message)

    monkeypatch.setattr(base, "decide", broken)
    assert base.main() == base.TOOL_ERROR
    assert "tool error: cut off" in capsys.readouterr().err


def test_a_malformed_head_is_a_usage_error_not_a_red_main(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["release_base.py", "base", "--head", "short"])
    with pytest.raises(SystemExit) as exit_info:
        base.main()
    assert exit_info.value.code == 2


def test_the_cli_records_a_receipt(monkeypatch, tmp_path):
    monkeypatch.setattr(base, "record", lambda root, env: {"tree": TREE})
    output = tmp_path / "reports" / base.RECEIPT_FILE
    monkeypatch.setattr(sys, "argv", ["release_base.py", "record", "--output", str(output)])
    assert base.main() == 0
    assert json.loads(output.read_text()) == {"tree": TREE}
