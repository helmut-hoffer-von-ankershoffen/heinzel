# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""The base of an on-demand release candidate: the newest merged `main` commit whose tree is tested (ADR 0114).

A commit's tree is tested when a `main` push run passed `CI OK` on it, or when the pull request that merged it has, as
its newest run on its final head, a run that passed `CI OK` on a tree with that commit's own git tree hash,
and its parent's tree is tested the same way. One commit without either breaks the chain: the base is then the newest
commit at or after the break that has its own passed push run, and until that run exists there is no base after the
break. A merged change to `ci.yml` or this recorder breaks the chain the same way, on purpose: a receipt counts only
when the workflow and the recorder that wrote it are byte-identical to the ones at `main`'s head. A rerun counts: the
run's latest attempt decides, at most the third, when every job of it is green and each job that did not pass on an
earlier attempt ran again and passed.

`record` runs inside every pull request CI run and writes the tested-tree receipt: `HEAD^{tree}` of the run's own
checkout (the merge commit it tested, never the API's `head_sha`) and that merge's first parent `HEAD^1` as its base
(never the payload's `base.sha`, stale once `main` moved); a checkout that is not a two-parent merge onto the pull
request's head records nothing and fails the run. `base` reads the receipts and `main`'s runs and prints the base, or
waits (exit 75), or refuses (exit 1) while `main` is known red at the base: the newest completed push run or macOS main
lane that covers the base (on it, or on the first descendant that kind ran on), or one on an ancestor after the last
commit that kind passed on, failed its one retry. A failed first attempt waits for its retry, and so does a failure with
a newer run of the same kind still going; a cancelled run never clears one, and a retry that ended cancelled or skipped
is a failed one: GitHub lists a run by its latest attempt only, so the first attempt's failure is no longer in the
listing. A caller sets its own ceiling on waiting and reads through one `remembering`, so a red run that somebody
deletes meanwhile still counts. Evidence it cannot read is a tool error (exit 70), never a base.

Nothing here signs, tags or publishes; the candidate workflow (ADR 0114 build step 14) calls `base`.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

REPOSITORY = "helmut-hoffer-von-ankershoffen/heinzel"
WORKFLOW = ".github/workflows/ci.yml"
RECORDER = "scripts/release_base.py"
ARTIFACT = "tested-tree"
RECEIPT_FILE = "tested-tree.json"
RECEIPT_JOB = "Changed paths"
"""The job that uploads the receipt: the artifact must fall inside its execution window."""
GATE_JOB = "CI OK"
MACOS_TITLE = "CI macOS main "
SHA = re.compile(r"[0-9a-f]{40}")
MAX_RECEIPT = 16 * 1024
MAX_ARCHIVE = 1024 * 1024
WINDOW = 100
"""First-parent commits read back from `main`'s head at most; the walk stops at the newest passes of both kinds."""
MAIN_RETRIES = 2
"""A failed `main` run is retried once, failed jobs only: its second attempt is the last that counts."""
WAIT = 75
"""Exit status: try again later (EX_TEMPFAIL, as `sm`)."""
TOOL_ERROR = 70
"""Exit status: the evidence could not be read (EX_SOFTWARE, as `sm`)."""
PASSED = frozenset({"success", "skipped", "neutral"})
SILENT = frozenset({"cancelled", "skipped", "stale"})


class BaseError(ValueError):
    """The cut must not take a base: `main` is known red, or the request is outside what can be proven."""


class ToolError(RuntimeError):
    """GitHub's answer is malformed or incomplete: neither a base nor a red `main`."""


class Wait(Exception):  # noqa: N818 - a state, as in scripts/release_chain.py
    """No base yet: a run or its one retry is still going, or no tested base contains the requested commit."""


def require(condition: object, message: str) -> None:
    """Refuse instead of inferring a passed run.

    Raises:
        BaseError: The condition does not hold.
    """
    if not condition:
        raise BaseError(message)


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Refuse a receipt that hides a repeated field behind duplicate JSON keys.

    Raises:
        BaseError: A key repeats.
    """
    result: dict[str, Any] = {}
    for key, value in pairs:
        require(key not in result, f"duplicate receipt key {key}")
        result[key] = value
    return result


# ------------------------------------------------------------------------------------------------ the receipt


def git(*args: str) -> str:
    """Read the checkout's identity; nothing is changed or executed from it."""
    return subprocess.run(  # noqa: S603 - fixed git arguments, no shell
        ["git", *args],  # noqa: S607 - the runner's git, as scripts/release_candidate.py
        capture_output=True,
        check=True,
        text=True,
        timeout=30,
    ).stdout.strip()


def sources(root: Path) -> dict[str, str]:
    """sha256 of the workflow and this recorder as the run executed them."""
    return {path: hashlib.sha256((root / path).read_bytes()).hexdigest() for path in (WORKFLOW, RECORDER)}


def tested_parents(commit: str) -> tuple[str, str]:
    """The two parents of the test merge `commit`: the `main` commit it merged onto (`HEAD^1`), and the head.

    The payload's `base.sha` is not that parent once `main` moved after the branch was cut, so it is never recorded.

    Raises:
        BaseError: The checkout is not a merge of exactly two parents present in it (a squash or merge-queue commit,
            an octopus, a shallow checkout).
    """
    itself, *parents = git("rev-list", "--parents", "-n", "1", commit).split()
    require(
        itself == commit and len(parents) == len(("base", "head")) and all(SHA.fullmatch(sha) for sha in parents),
        "the checkout is not a test merge of two parents",
    )
    for parent in parents:
        require(git("cat-file", "-t", parent) == "commit", f"parent {parent[:9]} is missing from the checkout")
    return parents[0], parents[1]


def record(root: Path, env: dict[str, str]) -> dict[str, Any]:
    """The tested-tree receipt of one pull request run: the tree of the checkout it tested.

    Raises:
        BaseError: Not a pull request run of this repository, or the checkout is not the run's commit.
    """
    require(env.get("GITHUB_EVENT_NAME") == "pull_request", "a tested-tree receipt is recorded on pull requests only")
    require(env.get("GITHUB_REPOSITORY") == REPOSITORY, "not the canonical repository")
    payload = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text())
    pull = payload["pull_request"]
    require(pull["head"]["repo"]["full_name"] == REPOSITORY, "a fork's pull request records no receipt")
    require(pull["base"]["ref"] == "main", "only a pull request into main records a receipt")
    try:
        commit = git("rev-parse", "HEAD")
        require(commit == env.get("GITHUB_SHA"), "checkout differs from the run's commit")
        first, second = tested_parents(commit)
        tree = git("rev-parse", "HEAD^{tree}")
    except (subprocess.SubprocessError, OSError) as exc:
        msg = f"cannot read the tested merge: {exc}"
        raise BaseError(msg) from exc
    require(second == pull["head"]["sha"], "the tested merge's second parent is not the pull request's head")
    return {
        "schema": 1,
        "repository": REPOSITORY,
        "pr": pull["number"],
        "head": pull["head"]["sha"],
        "base": first,
        "base_ref": pull["base"]["ref"],
        "commit": commit,
        "tree": tree,
        "run_id": int(env["GITHUB_RUN_ID"]),
        "run_attempt": int(env["GITHUB_RUN_ATTEMPT"]),
        "sources": sources(root),
    }


def check_receipt(receipt: object, run: dict[str, Any], pull: dict[str, Any], tree: str) -> None:
    """A receipt admits a merged commit only from this pull request's green run, on exactly its tree.

    The tested commit itself (tree and parents) and the executed sources are checked against GitHub by `has_receipt`.

    Raises:
        BaseError: Any field differs or is malformed.
    """
    require(isinstance(receipt, dict) and receipt.get("schema") == 1, "malformed tested-tree receipt")
    assert isinstance(receipt, dict)  # noqa: S101 - narrowed by the require above
    require(receipt.get("repository") == REPOSITORY, "receipt of another repository")
    require(
        all(
            isinstance(receipt.get(key), str) and SHA.fullmatch(receipt[key])
            for key in ("head", "base", "commit", "tree")
        ),
        "malformed receipt identities",
    )
    require(type(receipt.get("pr")) is int and receipt["pr"] == pull.get("number"), "receipt of another pull request")
    require(receipt.get("base_ref") == "main", "receipt of a pull request into another branch")
    require(
        type(receipt.get("run_id")) is int
        and receipt["run_id"] == run.get("id")
        and type(receipt.get("run_attempt")) is int
        and 1 <= receipt["run_attempt"] <= run["run_attempt"],
        "receipt of another attempt",
    )
    require(receipt["head"] == run.get("head_sha") == pull.get("head", {}).get("sha"), "receipt of another head")
    require(receipt["tree"] == tree, "tested tree differs from the merged tree")


# ------------------------------------------------------------------------------------------------ the rule


@dataclass(frozen=True)
class Run:
    """One CI run on a `main` commit: a push run or the macOS main lane."""

    id: int
    attempt: int
    status: str
    conclusion: str | None
    gate: bool | None = None
    """`CI OK` passed in the latest attempt; None until read (a delegated batch commit has it skipped: False)."""


@dataclass
class Commit:
    """One first-parent `main` commit and what is known about it."""

    sha: str
    tree: str
    push: list[Run] = field(default_factory=list)
    macos: list[Run] = field(default_factory=list)
    receipt: bool = False


def undecided(run: Run) -> bool:
    """A completed first attempt that was cancelled or skipped: it says nothing, unlike a retry that ended so."""
    return run.conclusion in SILENT and run.attempt < MAIN_RETRIES


def verdict(runs: Iterable[Run]) -> str | None:
    """One kind's verdict on one commit: pass, fail, retry, running or None (nothing decided).

    The newest completed run that is not cancelled decides; a cancelled one never clears an older failure. A retry that
    ended cancelled, skipped or stale is itself a failure: only a first attempt that was not good is ever retried. A run
    whose latest attempt passed without `CI OK` (a delegated batch commit) decides nothing either. A failure waits
    (retry) while its retry, or any newer run of the kind, is still going; only runs still going is `running`, never a
    pass.
    """
    going = False
    for run in sorted(runs, key=lambda run: run.id, reverse=True):
        if run.status != "completed":
            if run.attempt > 1:
                return "retry"
            going = True
        elif undecided(run) or (run.conclusion == "success" and not run.gate):
            continue
        elif run.conclusion == "success":
            return "pass"
        else:
            return "fail" if run.attempt >= MAIN_RETRIES and not going else "retry"
    return "running" if going else None


def deciding_pass(runs: list[Run]) -> Run | None:
    """The run whose pass decides `verdict(runs) == "pass"`: the newest completed one that passed with `CI OK`."""
    if verdict(runs) != "pass":
        return None
    return next(
        run
        for run in sorted(runs, key=lambda run: run.id, reverse=True)
        if run.status == "completed" and run.conclusion == "success" and run.gate
    )


def anchor(commit: Commit) -> bool:
    """A passed `main` push run with `CI OK` on this commit itself."""
    return verdict(commit.push) == "pass"


def tested(commits: list[Commit]) -> list[bool]:
    """For each commit (oldest first), whether its tree is tested by the chain rule."""
    result, chain = [], False
    for commit in commits:
        chain = anchor(commit) or (chain and commit.receipt)
        result.append(chain)
    return result


def red(commits: list[Commit], at: int) -> None:
    """Refuse while `main` is known red at `commits[at]` (oldest first); wait while a covering retry runs.

    Raises:
        BaseError: The covering run, or the newest decisive run on an ancestor, failed its retry.
        Wait: That run's first attempt failed and its retry is due or running.
    """
    for kind in ("push", "macos"):
        own = verdict(getattr(commits[at], kind))
        covering = own
        if own in {None, "running"}:  # the first descendant this kind ran on covers the base
            covering = next(
                (found for later in commits[at + 1 :] if (found := verdict(getattr(later, kind))) is not None), None
            )
        sha = commits[at].sha[:9]
        if covering == "fail":
            msg = f"main is red at {sha}: the {kind} run covering it failed its retry; fix main first"
            raise BaseError(msg)
        if covering == "retry":
            msg = f"the {kind} run covering {sha} failed its first attempt; waiting for its retry"
            raise Wait(msg)
        if covering == "pass":
            continue
        for earlier in reversed(commits[:at]):  # the newest decisive run of this kind at or before the base
            found = verdict(getattr(earlier, kind))
            if found == "fail":
                msg = f"main is red at {earlier.sha[:9]}, an ancestor of {sha}, for {kind}; fix main first"
                raise BaseError(msg)
            if found == "retry":
                msg = f"the {kind} run on {earlier.sha[:9]} failed its first attempt; waiting for its retry"
                raise Wait(msg)
            if found == "pass":
                break


def choose(commits: list[Commit], contains: str | None = None) -> Commit:
    """The newest tested commit (oldest-first list), checked for known red, that contains `contains` if given.

    Raises:
        BaseError: `main` is known red at that base.
        Wait: No tested base yet, or none that contains the requested commit.
    """
    flags = tested(commits)
    newest = next((index for index in reversed(range(len(commits))) if flags[index]), None)
    if newest is None:
        msg = f"no passed main push run in the last {len(commits)} commits"
        raise Wait(msg)
    if contains is not None:
        wanted = next((index for index, commit in enumerate(commits) if commit.sha == contains), None)
        if wanted is None:
            msg = f"{contains[:9]} is not among main's last {len(commits)} first-parent commits"
            raise BaseError(msg)
        if wanted > newest:
            msg = f"no tested base contains {contains[:9]} yet; waiting for a push run at or after it"
            raise Wait(msg)
    red(commits, newest)
    return commits[newest]


# ------------------------------------------------------------------------------------------------ reading GitHub


def candidate_module() -> Any:  # noqa: ANN401 - the reviewed evidence reader, loaded by path
    """scripts/release_candidate.py, for its retried read-only `gh` calls and the job inventory."""
    spec = importlib.util.spec_from_file_location("release_candidate", Path(__file__).with_name("release_candidate.py"))
    assert spec  # noqa: S101 - the file is part of this checkout
    assert spec.loader  # noqa: S101
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def listing(data: object, key: str) -> list[dict[str, Any]]:
    """The rows of one complete GitHub listing.

    Raises:
        ToolError: The answer is not an object, or a page is cut off.
    """
    if not isinstance(data, dict) or not isinstance(data.get(key), list) or data.get("total_count") != len(data[key]):
        msg = f"incomplete or malformed {key} listing"
        raise ToolError(msg)
    return [row for row in data[key] if isinstance(row, dict)]


def gate_passed(read: Callable[[str], Any], run: dict[str, Any], attempt: int) -> list[dict[str, Any]] | None:
    """The attempt's jobs when every one passed or was skipped and `CI OK` passed, else None."""
    jobs = candidate_module().job_inventory(read, run["id"], attempt)
    green = all(job.get("conclusion") in PASSED for job in jobs) and any(
        job.get("name") == GATE_JOB and job.get("conclusion") == "success" for job in jobs
    )
    return jobs if green else None


def kind_of(row: dict[str, Any], sha: str) -> str | None:
    """`push` or `macos` for a canonical `main` run on `sha`, else None."""
    if row.get("head_sha") != sha or row.get("head_branch") != "main":
        return None
    if row.get("head_repository", {}).get("full_name") != REPOSITORY or row.get("path") != WORKFLOW:
        return None
    if row.get("event") == "push":
        return "push"
    if row.get("event") == "workflow_dispatch" and row.get("display_title") == f"{MACOS_TITLE}{sha}":
        return "macos"
    return None


def remembering(read: Callable[[str], Any]) -> Callable[[str], Any]:
    """`read` for a caller that asks again and again: a red run of `main` that vanished is listed as it was last seen.

    A run counts as red from its first failed attempt until the listing shows it passed: a deleted run then stays a
    failure that waits for its retry, and only a pass on that commit, by the same rule as ever, clears it.
    """
    red: dict[str, dict[int, dict[str, Any]]] = {}

    def not_good(row: dict[str, Any]) -> bool:
        first = row.get("run_attempt") == 1
        if row.get("status") != "completed":
            return not first
        return row.get("conclusion") != "success" and not (first and row.get("conclusion") in SILENT)

    def again(path: str) -> Any:  # noqa: ANN401 - GitHub JSON, validated by each reader
        data = read(path)
        if not path.startswith("actions/workflows/ci.yml/runs?head_sha="):
            return data
        rows = listing(data, "workflow_runs")
        known = red.setdefault(path, {})
        for row in rows:
            known.pop(row.get("id", 0), None)
        rows += [dict(row) for row in known.values()]
        known.update({row["id"]: dict(row) for row in rows if type(row.get("id")) is int and not_good(row)})
        return {"total_count": len(rows), "workflow_runs": rows}

    return again


def main_runs(read: Callable[[str], Any], sha: str) -> tuple[list[Run], list[Run]]:
    """The push runs and macOS main lanes of one `main` commit.

    `CI OK` is read only for the passed runs that decide the verdict: newest first, until one passed with it or a
    completed run failed.

    Raises:
        ToolError: The listing or a run's identity is malformed.
    """
    rows = listing(read(f"actions/workflows/ci.yml/runs?head_sha={sha}&per_page=100"), "workflow_runs")
    kinds: dict[str, list[Run]] = {"push": [], "macos": []}
    decided: set[str] = set()

    def newest(row: dict[str, Any]) -> int:
        return row["id"] if type(row.get("id")) is int else 0

    for row in sorted(rows, key=newest, reverse=True):
        kind = kind_of(row, sha)
        if kind is None:
            continue
        attempt = row.get("run_attempt")
        if type(row.get("id")) is not int or type(attempt) is not int or attempt < 1:
            msg = f"malformed run on {sha}"
            raise ToolError(msg)
        status, conclusion = str(row.get("status")), row.get("conclusion")
        gate = None
        if status == "completed" and conclusion == "success" and kind not in decided:
            gate = gate_passed(read, row, attempt) is not None
            if gate:
                decided.add(kind)
        run = Run(row["id"], attempt, status, conclusion, gate)
        if status == "completed" and conclusion != "success" and not undecided(run):
            decided.add(kind)
        kinds[kind].append(run)
    return kinds["push"], kinds["macos"]


def blob_digests(read: Callable[[str], Any], ref: str) -> dict[str, str]:
    """sha256 of the workflow and the recorder at commit `ref`, read from GitHub.

    Raises:
        ToolError: A file is missing or not a base64 blob.
    """
    found = {}
    for path in (WORKFLOW, RECORDER):
        data = read(f"contents/{path}?ref={ref}")
        if not (isinstance(data, dict) and data.get("encoding") == "base64" and data.get("type") == "file"):
            msg = f"cannot read {path} at {ref[:9]}"
            raise ToolError(msg)
        found[path] = hashlib.sha256(base64.b64decode("".join(data["content"].split()), validate=True)).hexdigest()
    return found


def green_jobs(read: Callable[[str], Any], run: dict[str, Any]) -> list[dict[str, Any]]:
    """The jobs of the run's latest attempt, all green with `CI OK`, after every earlier attempt was made good.

    A rerun that skipped a job which had failed (or was cancelled) would hide it, so each such job must have passed in
    the latest attempt. Only a matrix that was never expanded has no job of that name later.

    Raises:
        BaseError: The run is not green in the end, or an earlier attempt's failure was not repeated and passed.
    """
    final = run["run_attempt"]
    jobs = gate_passed(read, run, final)
    require(jobs is not None, "the latest attempt is not green with CI OK")
    assert jobs is not None  # noqa: S101 - narrowed by the require above
    passed = {job.get("name") for job in jobs if job.get("conclusion") == "success"}
    for number in range(1, final):
        hidden = sorted(
            str(job.get("name"))
            for job in candidate_module().job_inventory(read, run["id"], number)
            if job.get("conclusion") not in PASSED
            and job.get("name") not in passed
            and not (job.get("conclusion") == "cancelled" and "${{" in str(job.get("name")))
        )
        require(not hidden, f"attempt {number} did not pass {', '.join(hidden)}, and no later attempt did")
    return jobs


def receipt_of(read: Callable[[str], Any], download: Callable[[int], bytes], run: dict[str, Any]) -> object:
    """The receipt this run's `Changed paths` job uploaded, in the attempt that job last ran in.

    Raises:
        BaseError: Missing, duplicated, expired, oversized or malformed: the run admits nothing.
    """
    jobs = green_jobs(read, run)
    artifacts = listing(read(f"actions/runs/{run['id']}/artifacts?per_page=100"), "artifacts")
    producer = next((job for job in jobs if job.get("name") == RECEIPT_JOB), None)
    candidate = candidate_module()
    try:
        artifact = candidate.produced_artifact(artifacts, ARTIFACT, producer)
    except candidate.CandidateError as exc:
        raise BaseError(str(exc)) from exc
    require(type(artifact.get("id")) is int, "malformed receipt artifact")
    archive = download(artifact["id"])
    require(len(archive) <= MAX_ARCHIVE, "receipt archive too large")
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
            require(zipped.namelist() == [RECEIPT_FILE], "unexpected receipt archive contents")
            require(zipped.getinfo(RECEIPT_FILE).file_size <= MAX_RECEIPT, "receipt too large")
            return json.loads(zipped.read(RECEIPT_FILE), object_pairs_hook=unique_object)
    except (
        zipfile.BadZipFile,
        zlib.error,
        NotImplementedError,
        RuntimeError,
        EOFError,
        json.JSONDecodeError,
        UnicodeDecodeError,
    ) as exc:
        msg = f"unreadable receipt: {exc}"
        raise BaseError(msg) from exc


def has_receipt(
    read: Callable[[str], Any],
    download: Callable[[int], bytes],
    commit: Commit,
    approved: dict[str, str],
    walked: frozenset[str],
) -> bool:
    """Whether the merged pull request's newest run on its final head is green in the end and tested this tree.

    The receipt must name this commit's tree, a tested merge of exactly that head onto its recorded base, and the
    workflow and recorder of `main`'s head; its base must be one of the walked first-parent `main` commits. Anything
    missing or malformed is no receipt: the chain breaks (fail closed).
    """
    pulls = read(f"commits/{commit.sha}/pulls")
    merged = [
        pull
        for pull in (pulls if isinstance(pulls, list) else [])
        if isinstance(pull, dict)
        and pull.get("merge_commit_sha") == commit.sha
        and pull.get("merged_at")
        and pull.get("base", {}).get("ref") == "main"
        and type(pull.get("number")) is int
    ]
    if len(merged) != 1:
        return False
    pull = merged[0]
    head = pull.get("head", {}).get("sha")
    if not (isinstance(head, str) and SHA.fullmatch(head)):
        return False
    rows = listing(
        read(f"actions/workflows/ci.yml/runs?event=pull_request&head_sha={head}&per_page=100"), "workflow_runs"
    )
    mine = [
        row
        for row in rows
        if row.get("event") == "pull_request"
        and row.get("head_sha") == head
        and row.get("path") == WORKFLOW
        and row.get("head_repository", {}).get("full_name") == REPOSITORY
        and type(row.get("id")) is int
        # `pull_requests` of a run is empty once its pull request merged, so the number is bound by the receipt
        # (written from the event payload by recorder bytes equal to main's) and checked by check_receipt.
        and row.get("head_branch") == pull.get("head", {}).get("ref")
    ]
    if not mine:
        return False
    run = max(mine, key=lambda row: row["id"])  # the newest run of the head decides; a stacked PR's run names another
    attempt = run.get("run_attempt")
    counts = type(attempt) is int and 1 <= attempt <= candidate_module().MAX_ATTEMPTS
    if not (counts and run.get("status") == "completed" and run.get("conclusion") == "success"):
        return False
    try:
        receipt = receipt_of(read, download, run)
        check_receipt(receipt, run, pull, commit.tree)
        assert isinstance(receipt, dict)  # noqa: S101 - check_receipt proved it
        tested = read(f"commits/{receipt['commit']}")
        parents = [parent.get("sha") for parent in tested.get("parents", []) if isinstance(parent, dict)]
        require(
            tested.get("sha") == receipt["commit"]
            and tested.get("commit", {}).get("tree", {}).get("sha") == commit.tree
            and parents == [receipt["base"], head],
            "the tested merge commit is not this head on its base with this tree",
        )
        require(receipt["base"] in walked, "the tested base is not a main commit before this one")
        require(receipt.get("sources") == approved, "the run's workflow or recorder differs from main's head")
        require(blob_digests(read, commit.sha) == approved, "the merged workflow or recorder differs from main's head")
    except (BaseError, ToolError, AttributeError, TypeError, KeyError):
        return False
    return True


def main_head(read: Callable[[str], Any]) -> str:
    """`main`'s head commit now.

    Raises:
        ToolError: The branch cannot be read.
    """
    data = read("branches/main")
    sha = data.get("commit", {}).get("sha") if isinstance(data, dict) else None
    if not (isinstance(sha, str) and SHA.fullmatch(sha)):
        msg = "cannot read main's head"
        raise ToolError(msg)
    return sha


def collect(
    read: Callable[[str], Any], download: Callable[[int], bytes], head: str, approved: dict[str, str] | None
) -> list[Commit]:
    """`main`'s first-parent commits from `head` back to the newest decided run of each kind, oldest first.

    The walk stops once it has the newest passed push run (the anchor) and a decided macOS lane, or at WINDOW
    commits. Receipts are read only for the commits after the anchor.

    Raises:
        ToolError: A commit cannot be read.
    """
    found: list[Commit] = []
    sha, anchored, lane = head, False, False
    while sha and len(found) < WINDOW and not (anchored and lane):
        data = read(f"commits/{sha}")
        if not (isinstance(data, dict) and data.get("sha") == sha):
            msg = f"cannot read commit {sha}"
            raise ToolError(msg)
        commit = Commit(sha, data["commit"]["tree"]["sha"])
        commit.push, commit.macos = main_runs(read, sha)
        found.append(commit)
        anchored = anchored or anchor(commit)
        lane = lane or verdict(commit.macos) in {"pass", "fail"}
        parents = data.get("parents") or []
        sha = parents[0]["sha"] if parents else ""
    commits = list(reversed(found))
    last = max((index for index, commit in enumerate(commits) if anchor(commit)), default=len(commits))
    for index in range(last + 1, len(commits) if approved is not None else last + 1):
        before = frozenset(earlier.sha for earlier in commits[:index])
        commits[index].receipt = has_receipt(read, download, commits[index], approved or {}, before)
    return commits


def decide(read: Callable[[str], Any], download: Callable[[int], bytes], head: str, contains: str | None) -> Commit:
    """The base, read from GitHub for `main`'s head `head`.

    Raises:
        Wait: `main` moved (try again with the new head), or `choose` waits.
        BaseError: `choose` refuses.
    """
    if main_head(read) != head:
        msg = f"main is no longer at {head[:9]}; read its head again"
        raise Wait(msg)
    try:
        approved: dict[str, str] | None = blob_digests(read, head)
    except (ToolError, subprocess.SubprocessError):  # no recorder on main yet, or unreadable: no receipt counts
        print(f"note: no recorder readable at {head[:9]}; only own push runs prove a base", file=sys.stderr)
        approved = None
    base = choose(collect(read, download, head, approved), contains)
    if main_head(read) != head:  # a covering run of a newer commit could be missed
        msg = f"main moved past {head[:9]} while the base was read; try again"
        raise Wait(msg)
    return base


def main() -> int:
    """Record one pull request run's tested tree, or print the base a candidate may be cut from."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    recording = commands.add_parser("record")
    recording.add_argument("--output", type=Path, required=True)
    choosing = commands.add_parser("base")
    choosing.add_argument("--head", required=True, help="main's head commit to read back from")
    choosing.add_argument("--contains", help="a commit the base must contain (a request may name one)")
    args = parser.parse_args()
    if args.command == "record":
        receipt = record(Path.cwd(), dict(os.environ))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x") as output:
            output.write(json.dumps(receipt, indent=2) + "\n")
        return 0
    if not (SHA.fullmatch(args.head) and (args.contains is None or SHA.fullmatch(args.contains))):
        parser.error("--head and --contains take full 40-character SHAs")  # a usage error (2), never a red main
    candidate = candidate_module()
    command = candidate.command

    def read(path: str) -> Any:  # noqa: ANN401 - GitHub JSON, validated by each reader
        return json.loads(command(["gh", "api", f"repos/{REPOSITORY}/{path}"]))

    def download(artifact: int) -> bytes:
        return bytes(command(["gh", "api", f"repos/{REPOSITORY}/actions/artifacts/{artifact}/zip"]))

    try:
        base = decide(read, download, args.head, args.contains)
    except Wait as exc:
        print(f"wait: {exc}", file=sys.stderr)
        return WAIT
    except BaseError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    except (ToolError, candidate.CandidateError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        print(f"tool error: {exc}", file=sys.stderr)
        return TOOL_ERROR
    print(json.dumps({"base": base.sha, "tree": base.tree, "own_push_run": anchor(base)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
