# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""The base of an on-demand release candidate: the newest merged `main` commit whose tree is tested (ADR 0114).

A commit's tree is tested when a `main` push run passed `CI OK` on it, or when it was admitted by a pull request run
that passed `CI OK` on its first attempt on a tree with that commit's own git tree hash, and its parent's tree is
tested the same way. One commit without either breaks the chain: the base is then the newest commit at or after the
break that has its own passed push run, and until that run exists there is no base after the break.

`record` runs inside every pull request CI run and writes the tested-tree receipt: `HEAD^{tree}` of the run's own
checkout (the merge commit it tested, never the API's `head_sha`). `base` reads the receipts and `main`'s runs and
prints the base, or waits (exit 75), or refuses (exit 1) while `main` is known red at the base: the newest completed
push run or macOS main lane that covers the base (on it, or on the first descendant that kind ran on), or one on an
ancestor after the last commit that kind passed on, failed its one retry. A failed first attempt waits for its retry.

Nothing here signs, tags or publishes; the candidate workflow (ADR 0114 build step 14) calls `base`.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import zipfile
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
GATE_JOB = "CI OK"
MACOS_TITLE = "CI macOS main "
SHA = re.compile(r"[0-9a-f]{40}")
MAX_RECEIPT = 16 * 1024
WINDOW = 100
"""First-parent commits read back from `main`'s head; a passed push run is always far closer (about 10 merges a day)."""
MAIN_RETRIES = 2
"""A failed `main` run is retried once, failed jobs only: its second attempt is the last that counts."""
WAIT = 75
"""Exit status: try again later (EX_TEMPFAIL, as `sm`)."""
PASSED = frozenset({"success", "skipped", "neutral"})


class BaseError(ValueError):
    """The cut must not take a base: `main` is known red, or the evidence is malformed."""


class Wait(Exception):  # noqa: N818 - a state, as in scripts/release_chain.py
    """No base yet: a run or its one retry is still going, or no tested base contains the requested commit."""


def require(condition: object, message: str) -> None:
    """Refuse instead of inferring a passed run.

    Raises:
        BaseError: The condition does not hold.
    """
    if not condition:
        raise BaseError(message)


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
    commit = git("rev-parse", "HEAD")
    require(commit == env.get("GITHUB_SHA"), "checkout differs from the run's commit")
    return {
        "schema": 1,
        "repository": REPOSITORY,
        "pr": pull["number"],
        "head": pull["head"]["sha"],
        "commit": commit,
        "tree": git("rev-parse", "HEAD^{tree}"),
        "run_id": int(env["GITHUB_RUN_ID"]),
        "run_attempt": int(env["GITHUB_RUN_ATTEMPT"]),
        "sources": sources(root),
    }


def check_receipt(receipt: object, run: dict[str, Any], tree: str, approved: dict[str, str]) -> None:
    """A receipt admits a merged commit only from a green first attempt of this run, on exactly its tree.

    Raises:
        BaseError: Any field differs.
    """
    require(isinstance(receipt, dict) and receipt.get("schema") == 1, "malformed tested-tree receipt")
    assert isinstance(receipt, dict)  # noqa: S101 - narrowed by the require above
    require(receipt.get("repository") == REPOSITORY, "receipt of another repository")
    require(receipt.get("run_id") == run.get("id") and receipt.get("run_attempt") == 1, "receipt of another attempt")
    require(receipt.get("head") == run.get("head_sha"), "receipt of another head")
    require(receipt.get("tree") == tree, "tested tree differs from the merged tree")
    require(receipt.get("sources") == approved, "the run's workflow or recorder differs from main's")


# ------------------------------------------------------------------------------------------------ the rule


@dataclass(frozen=True, slots=True)
class Run:
    """One CI run on a `main` commit: a push run or the macOS main lane."""

    id: int
    attempt: int
    status: str
    conclusion: str | None
    gate: bool | None = None
    """`CI OK` passed in the latest attempt; None until read (a delegated batch commit has it skipped: False)."""


@dataclass(slots=True)
class Commit:
    """One first-parent `main` commit and what is known about it."""

    sha: str
    tree: str
    push: list[Run] = field(default_factory=list)
    macos: list[Run] = field(default_factory=list)
    receipt: bool = False


def verdict(runs: Iterable[Run]) -> str | None:
    """One kind's verdict on one commit, from its newest run: pass, fail, retry, running or None (no verdict).

    A run whose latest attempt passed without `CI OK` (a delegated batch commit) and a cancelled run say nothing.
    """
    newest = max(runs, key=lambda run: run.id, default=None)
    if newest is None:
        return None
    if newest.status != "completed":
        return "retry" if newest.attempt > 1 else "running"
    if newest.conclusion in {"cancelled", "skipped", "stale"}:
        return None
    if newest.conclusion == "success":
        return "pass" if newest.gate else None
    return "fail" if newest.attempt >= MAIN_RETRIES else "retry"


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


def gate_passed(read: Callable[[str], Any], run: dict[str, Any], attempt: int) -> bool:
    """Every job of the attempt passed or was skipped, and `CI OK` passed."""
    jobs = candidate_module().job_inventory(read, run["id"], attempt)
    return all(job.get("conclusion") in PASSED for job in jobs) and any(
        job.get("name") == GATE_JOB and job.get("conclusion") == "success" for job in jobs
    )


def main_runs(read: Callable[[str], Any], sha: str) -> tuple[list[Run], list[Run]]:
    """The push runs and macOS main lanes of one `main` commit, with `CI OK` read for each passed one.

    Raises:
        BaseError: The listing or a run's identity is malformed.
    """
    data = read(f"actions/workflows/ci.yml/runs?head_sha={sha}&per_page=100")
    require(isinstance(data, dict) and isinstance(data.get("workflow_runs"), list), f"cannot read the runs of {sha}")
    push: list[Run] = []
    macos: list[Run] = []
    for row in data["workflow_runs"]:
        if not isinstance(row, dict) or row.get("head_sha") != sha or row.get("head_branch") != "main":
            continue
        if row.get("head_repository", {}).get("full_name") != REPOSITORY or row.get("path") != WORKFLOW:
            continue
        if row.get("event") == "push":
            into = push
        elif row.get("event") == "workflow_dispatch" and row.get("display_title") == f"{MACOS_TITLE}{sha}":
            into = macos
        else:
            continue
        attempt = row.get("run_attempt")
        if type(row.get("id")) is not int or type(attempt) is not int or attempt < 1:
            msg = f"malformed run on {sha}"
            raise BaseError(msg)
        done = row.get("status") == "completed" and row.get("conclusion") == "success"
        gate = gate_passed(read, row, attempt) if done else None
        into.append(Run(row["id"], attempt, str(row.get("status")), row.get("conclusion"), gate))
    return push, macos


def has_receipt(
    read: Callable[[str], Any], download: Callable[[int], bytes], commit: Commit, approved: dict[str, str]
) -> bool:
    """A merged pull request of this commit has a first-attempt green run whose receipt names exactly its tree."""
    pulls = read(f"commits/{commit.sha}/pulls")
    merged = [
        pull
        for pull in (pulls if isinstance(pulls, list) else [])
        if isinstance(pull, dict) and pull.get("merge_commit_sha") == commit.sha and pull.get("merged_at")
    ]
    for pull in merged:
        head = pull.get("head", {}).get("sha")
        data = read(f"actions/workflows/ci.yml/runs?event=pull_request&head_sha={head}&per_page=100")
        for run in data.get("workflow_runs", []) if isinstance(data, dict) else []:
            if not (
                isinstance(run, dict)
                and run.get("head_sha") == head
                and run.get("run_attempt") == 1
                and run.get("status") == "completed"
                and run.get("conclusion") == "success"
                and run.get("path") == WORKFLOW
                and run.get("head_repository", {}).get("full_name") == REPOSITORY
                and gate_passed(read, run, 1)
            ):
                continue
            artifacts = read(f"actions/runs/{run['id']}/artifacts?name={ARTIFACT}&per_page=100")
            rows = [row for row in artifacts.get("artifacts", []) if isinstance(row, dict)]
            if len(rows) != 1 or rows[0].get("expired") is not False or type(rows[0].get("id")) is not int:
                continue
            with zipfile.ZipFile(io.BytesIO(download(rows[0]["id"]))) as zipped:
                if zipped.namelist() != [RECEIPT_FILE] or zipped.getinfo(RECEIPT_FILE).file_size > MAX_RECEIPT:
                    continue
                receipt = json.loads(zipped.read(RECEIPT_FILE))
            try:
                check_receipt(receipt, run, commit.tree, approved)
            except BaseError:
                continue
            return True
    return False


def history(read: Callable[[str], Any], head: str) -> list[Commit]:
    """`main`'s first-parent commits back from `head`, oldest first, at most WINDOW of them."""
    found: list[Commit] = []
    sha = head
    while sha and len(found) < WINDOW:
        data = read(f"commits/{sha}")
        require(isinstance(data, dict) and data.get("sha") == sha, f"cannot read commit {sha}")
        found.append(Commit(sha, data["commit"]["tree"]["sha"]))
        parents = data.get("parents") or []
        sha = parents[0]["sha"] if parents else ""
    return list(reversed(found))


def collect(
    read: Callable[[str], Any], download: Callable[[int], bytes], head: str, approved: dict[str, str]
) -> list[Commit]:
    """`main`'s commits back to the newest passed push run, with their runs; receipts only after that run."""
    commits = history(read, head)
    for commit in commits:
        commit.push, commit.macos = main_runs(read, commit.sha)
    last = max((index for index, commit in enumerate(commits) if anchor(commit)), default=len(commits))
    for commit in commits[last + 1 :]:
        commit.receipt = has_receipt(read, download, commit, approved)
    return commits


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
    root = Path.cwd()
    if args.command == "record":
        receipt = record(root, dict(os.environ))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x") as output:
            output.write(json.dumps(receipt, indent=2) + "\n")
        return 0
    require(SHA.fullmatch(args.head) and (args.contains is None or SHA.fullmatch(args.contains)), "full SHAs only")
    command = candidate_module().command

    def read(path: str) -> Any:  # noqa: ANN401 - GitHub JSON, validated by each reader
        return json.loads(command(["gh", "api", f"repos/{REPOSITORY}/{path}"]))

    def download(artifact: int) -> bytes:
        return bytes(command(["gh", "api", f"repos/{REPOSITORY}/actions/artifacts/{artifact}/zip"]))

    try:
        base = choose(collect(read, download, args.head, sources(root)), args.contains)
    except Wait as exc:
        print(f"wait: {exc}", file=sys.stderr)
        return WAIT
    except BaseError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"base": base.sha, "tree": base.tree, "own_push_run": anchor(base)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
