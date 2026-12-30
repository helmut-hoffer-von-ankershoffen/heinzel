# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Bind one full release-candidate CI run to its exact source tree and complete latest-attempt job inventory.

A final always runs the full inventory. A release candidate (rc) whose diff to its base is the release bump alone
(RELEASE_SCOPE) runs the focused inventory (focused_jobs), admitted only on a base that passed main's full push run and
its macOS lane itself (focused_base).

A run may have at most MAX_ATTEMPTS attempts: every job of its latest attempt is green, and a job that did not pass
on attempt 1 passed on a later attempt of the same run, head and tree. A competing run on the head is never chosen.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

REPOSITORY = "helmut-hoffer-von-ankershoffen/heinzel"
WORKFLOW = ".github/workflows/ci.yml"
RECORDER = "scripts/release_candidate.py"
ARTIFACT = "release-candidate-source"
PROOF_FILE = "release-candidate.json"
VERSION = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:rc[1-9][0-9]*)?")
"""A release PR's version: the final X.Y.Z or its release candidate X.Y.ZrcN (N from 1, no leading zero)."""
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
MAX_JOBS = 1000
# GitHub takes over 10 seconds for 100 jobs of a repeated attempt and then answers 502; 30 take 3 seconds (measured
# 30 December 2026). Every reader that pages through jobs asks for this many and keeps its bound on jobs.
JOBS_PAGE = 30
PR_PAGE_SIZE = 100
MAX_PROOF = 64 * 1024
READ_RETRY_PAUSES = (5, 20, 60)  # seconds between tries of a GitHub read or status post that got no usable answer
REPEAT_LIMIT = 240
"""Seconds that all tries without an answer and their pauses may take together, for all calls of one reader.

A GitHub that hangs costs 30 s a try. Three such reads in a row would outlast the 10 minutes of the job that pushes a
candidate, and the job would end without a word of why. One read alone (205 s) keeps its three repeats."""
ASK_TIMEOUT = 120  # seconds for one try of a workflow step's read, which may be a download
STATUS_POST = re.compile(r"repos/[\w.-]+/[\w.-]+/statuses/[0-9a-f]{40}")
CLEAR_NO = re.compile(
    r"(?:\bHTTP|returned error:) 4(?!08|29)\d\d\b|\brelease not found\b|\bno assets match\b", re.IGNORECASE
)
"""How `gh` and `git` report an answer that stays the same when asked again: every 4xx but a timeout and a rate limit.

GitHub sends some rate limits as 403; `RATE_LIMIT` tells those by their words. Everything else (a 5xx, a broken
connection, words nobody has seen yet) is asked again: on 23 December one such failure ended a release candidate."""
GH_READS = {("release", "view"), ("release", "download"), ("run", "list"), ("run", "view")}
"""The `gh` commands besides `gh api` that only read. A repeated download needs `--clobber`: a part may lie there."""
RATE_LIMIT = re.compile(r"rate limit|abuse detection", re.IGNORECASE)
GH_NOT_SIGNED_IN = 4  # gh's own exit code: it asked nobody
WORDS = 500  # characters of a failed command's own words in its error
QUERY = re.compile(r"\?[^\s\"]+")
"""The query of an address. GitHub redirects a download to its storage with a signature there, 600 characters long: a
key that must not be in a public log, in front of the words that say what broke."""
lost: list[float] = []  # seconds, of every try without an answer and every pause after one
# The original attempt plus at most two reruns of its failed jobs, all of the same run on the same head and tree.
MAX_ATTEMPTS = 3
SOURCE_JOB = "Release candidate source"
# The macOS apps Publish promotes, each bound to the job attempt that uploaded it (scripts/release_apps.py).
MAC_APPS = "macOS apps and CLI end-to-end"
APP_ARTIFACTS = {"notifier": MAC_APPS, "release-desktop-macos-arm64": MAC_APPS}
E2E_SUITES = ("supervised", "cli", "web-1", "web-2", "web-3", "web-4", "web-5", "web-6", "web-7", "web-8", "web-9")
MAC_SUPERVISED = "macOS supervised and web end-to-end"
MAC_UNITS = "macOS unit and integration tests"
MAC_UNITS_SECOND = "macOS unit tests"
MAC_JOBS = ("macOS tests", MAC_UNITS, MAC_UNITS_SECOND, "macOS web end-to-end", MAC_SUPERVISED, MAC_APPS)
"""The six self-hosted Mac jobs: integration sessions 1, 3, 5 and 7 and the macOS-only tests; a quarter of the unit
tests and integration sessions 2, 4 and 6; the other three quarters; web E2E 1, 3, 5, 6 and 8;
supervised and web E2E 2, 4, 7 and 9;
CLI E2E and the app builds. They run side by side, one VM each."""
CONSUMERS_PLUGINS_REF = "4c58433e03e226c9a40d40180ee86cc36a86694a"
"""The heinzel-plugins commit whose `make plan` gives the Consumer matrix below: ci.yml's consumer-check checkout ref.
Moving that pin can add or drop a plugin, so it moves here too, with CONSUMERS checked against that commit's plan. The
job that runs the plugins' browser tests checks out the same commit."""
CONSUMERS = (
    "atlassian",
    "clock",
    "example",
    "github",
    "google",
    "issues",
    "resource",
    "slack",
    "sm",
    "tailscale",
    "theme",
    "weather",
    "zoom",
)
RELEASE_SCOPE = frozenset(
    {
        "CHANGELOG.md",
        "agent-skills/.claude-plugin/plugin.json",
        "copier.yml",
        "pyproject.toml",
        "scripts/acceptance/run_acceptance.py",
        "uv.lock",
    }
)
"""The files a release PR may change, each modified in place: scripts/release_chain.py's RELEASE_SCOPE (a unit test
keeps them equal). A release candidate whose diff to its base stays inside them runs the focused inventory."""
FOCUSED_SCOPE = RELEASE_SCOPE - {"copier.yml"}
"""The release files a focused candidate's diff may touch: a final alone changes copier.yml, and the one job that
exercises it (Plugin template) is skipped in the focused inventory."""
ACCEPTANCE = "scripts/acceptance/run_acceptance.py"
BUMP_LINES = {
    "pyproject.toml": r'(?:version|current_version) = "{v}"',
    "uv.lock": r'version = "{v}"',
    "agent-skills/.claude-plugin/plugin.json": r'\s*"version": "{v}",?',
}
"""Per versioned release file, the only line form a bump may change: the old version, then the new one in its place."""
LOCK_PROJECT = 'name = "heinzel"'
"""The project's own entry in uv.lock: its version line follows this line; no other package's version may move."""
PROJECT_VERSION = re.compile(r'^version = "([^"\n]+)"$', re.MULTILINE)
ACCEPTANCE_ENTRY = re.compile(r'(\s*)"([^"]+)": (.+)')
RELEASE_BUMP = frozenset({"pyproject.toml", "uv.lock"})
"""The version and the lock: every release diff changes both."""
RC_VERSION = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)rc[1-9][0-9]*")
WEB_TESTS = tuple(f"Web component tests ({part})" for part in ("1/2", "2/2"))
"""The two halves of the web app's Vitest suite (ci.yml `web-tests`)."""
UNIT_LEVELS = tuple(f"unit-{lane}" for lane in range(1, 7))
TEST_LEVELS = (*UNIT_LEVELS, *(f"integration-{lane}" for lane in range(1, 7)))
"""The Linux test cells (ci.yml `test`): the unit level's six lanes and the integration level's six."""
UNIT_CELLS = frozenset(f"Test (ubuntu-24.04, Python 3.15, {level})" for level in UNIT_LEVELS)
FOCUSED_SUCCESS = frozenset(
    {
        "Main batch admission",
        "Changed paths",
        "Secret scan",
        "Dependency audit",
        "Lint, contracts and types",
        *WEB_TESTS,
        *UNIT_CELLS,
        MAC_APPS,
        "Build",
        "Plugin SDK candidate",
        "Upgrade in place (published to candidate, Linux)",
        SOURCE_JOB,
        "CI OK",
    }
)
"""What a focused release candidate runs (ci.yml `release_only`): the policy checks, the Linux unit cells, the Mac apps
build with the CLI end-to-end suite, the wheel, the in-place upgrade and the source record. A pull request event adds
its commit, dependency and Sonar checks, as the full inventory does."""
SKIPPED_MATRICES = {
    "make setup (": "make setup (${{ matrix.os }})",
    "Coverage tests (": "Coverage tests (${{ matrix.part }})",
    "End-to-end ": "End-to-end ${{ matrix.suite }} (${{ matrix.os }})",
    "Electron (": "Electron (${{ matrix.os }})",
    "Consumer (": "Consumer (${{ matrix.name }})",
}
"""A matrix job whose `if` is false shows once, under its unexpanded name (focused_gate.py SKIPPED_TEMPLATES)."""
FULL_MAIN_PUSH = frozenset(
    {
        "Lint, contracts and types",
        *WEB_TESTS,
        "Dependency audit",
        *(f"make setup ({runner})" for runner in ("ubuntu-24.04", "ubuntu-24.04-arm")),
        *(f"Test (ubuntu-24.04, Python 3.15, {level})" for level in TEST_LEVELS),
        "Coverage tests (unit-1)",
        "Coverage tests (unit-2)",
        "Coverage tests (integration-1)",
        "Coverage tests (integration-2)",
        "Coverage",
        "Performance tests",
        "Browser image",
        *(f"End-to-end {suite} (ubuntu-24.04)" for suite in E2E_SUITES),
        "Build",
    }
)
"""The jobs a push run to `main` runs on every Core change, each of which must have succeeded (not been skipped) on a
focused candidate's base: a prose-only push passes with all of them skipped. Path-selected jobs (Electron, consumers,
in-place upgrade) are not required. A unit test holds each name to ci.yml's unconditional Core gate."""
FULL_MAIN_MACOS = frozenset(MAC_JOBS)
"""The jobs the macOS main lane runs on every Core change, each of which must have succeeded on a focused base."""


class CandidateError(ValueError):
    """Candidate evidence is incomplete, changed or outside the reviewed release contract."""


def require(condition: object, message: str) -> None:
    """Refuse unknown evidence instead of inferring a successful test execution.

    Raises:
        CandidateError: The supplied evidence does not satisfy the contract.
    """
    if not condition:
        raise CandidateError(message)


@dataclass(frozen=True)
class ExpectedCandidate:
    """The coordinator's exact run, open PR and reviewed source head to verify."""

    run_id: int
    pr_number: int
    head: str
    tree: str
    # Only protected post-merge consumers provide the squash and its verified single parent.
    merged: tuple[str, str] | None = None


class CommandFailedError(subprocess.CalledProcessError):
    """A failed `git` or `gh` whose text also says why, in its own words: the exit code alone explains nothing."""

    def __str__(self) -> str:
        """The command, its exit code and what it said."""
        return f"{super().__str__()} {said(self)}"


def one_line(text: str | bytes | None) -> str:
    """What a command wrote, on one line and without the query of any address (`QUERY`); before it is cut to length."""
    written = text.decode(errors="replace") if isinstance(text, bytes) else text or ""
    return QUERY.sub("?...", " ".join(written.split()))


def said(error: subprocess.CalledProcessError | subprocess.TimeoutExpired) -> str:
    """What a failed command wrote on standard error, on one line; or that it wrote nothing."""
    if isinstance(error, subprocess.TimeoutExpired):
        return f"No answer within {error.timeout:g} s."
    words = one_line(error.stderr)
    return f"It said: {words[:WORDS]}" if words else "It said nothing."


def asks_github(argv: list[str]) -> bool:
    """Whether the command only reads from GitHub: `gh api PATH`, `GH_READS`, `git fetch`. Twice changes nothing."""
    if argv[0] == "git":
        return (argv[3:4] if argv[1:2] == ["-C"] else argv[1:2]) == ["fetch"]
    if tuple(argv[1:3]) in GH_READS:
        return True
    writes = ("-X", "--method", "-f", "-F", "--field", "--raw-field", "--input")
    return argv[1:2] == ["api"] and not any(argument.startswith(writes) for argument in argv[2:])


def posts_status(argv: list[str]) -> bool:
    """Whether the command posts a commit status, the one write that is repeated.

    The same context and state on the same commit once more changes nothing, for the newest status of a context counts.
    Any other write could act twice: a dispatch, a rerun, a comment, a tag.
    """
    return argv[1:4] == ["api", "--method", "POST"] and any(map(STATUS_POST.fullmatch, argv[4:5]))


def worth_asking_again(error: subprocess.CalledProcessError) -> bool:
    """Whether the same question may get another answer: not after a clear no (`CLEAR_NO`) or without a sign-in."""
    words = said(error)
    refused = error.returncode == GH_NOT_SIGNED_IN or CLEAR_NO.search(words) is not None
    return not refused or RATE_LIMIT.search(words) is not None


def command(argv: list[str], timeout: float = 30) -> bytes:
    """Run fixed source/API commands, reads and the post of a commit status, through installed tools without a shell.

    A read from GitHub or a status post that got no usable answer is asked again after each of `READ_RETRY_PAUSES`,
    as long as pause and try still fit into `REPEAT_LIMIT`.

    Raises:
        CommandFailedError: The command failed: a clear no at once, everything else after the last repeat.
        TimeoutExpired: The last try did not answer in time.
    """
    require(argv[0] in {"git", "gh"}, "unsupported release evidence tool")
    executable = shutil.which(argv[0])
    require(executable, "release evidence tool is not installed")

    def run() -> bytes:
        started = time.monotonic()
        try:
            return subprocess.run(  # noqa: S603 - fixed installed git/gh, no shell; callers validate all source identities
                [str(executable), *argv[1:]],
                capture_output=True,
                check=True,
                timeout=timeout,
            ).stdout
        except subprocess.CalledProcessError as error:
            lost.append(time.monotonic() - started)
            raise CommandFailedError(error.returncode, error.cmd, error.output, error.stderr) from None
        except subprocess.TimeoutExpired:
            lost.append(time.monotonic() - started)
            raise

    for pause in READ_RETRY_PAUSES if asks_github(argv) or posts_status(argv) else ():
        try:
            return run()
        except (CommandFailedError, subprocess.TimeoutExpired) as error:
            if isinstance(error, CommandFailedError) and not worth_asking_again(error):
                raise
            if sum(lost) + pause + timeout > REPEAT_LIMIT:
                raise
            lost.append(pause)
            print(f"GitHub gave no usable answer, asked again in {pause} s. {said(error)}", file=sys.stderr, flush=True)
            time.sleep(pause)
    return run()


def ask(argv: list[str]) -> int:
    """Run one read of GitHub for a workflow step, with the repeats of `command`; its output is the step's.

    Raises:
        CandidateError: The command could write: no step repeats that.
    """
    require(argv and argv[0] in {"git", "gh"} and asks_github(argv), "only a read of GitHub is asked again")
    try:
        sys.stdout.buffer.write(command(argv, ASK_TIMEOUT))
    except (CommandFailedError, subprocess.TimeoutExpired) as error:
        print(f"::error::{' '.join(argv[:3])} failed. {said(error)}", file=sys.stderr)
        return 1
    return 0


def valid_sha(value: object) -> bool:
    """Recognize a complete immutable Git identity at an untyped API boundary."""
    return isinstance(value, str) and SHA.fullmatch(value) is not None


def release_version(event: str, repository: str, ref: str, payload: dict[str, Any]) -> str | None:
    """Select full CI only for canonical release branches in the owner repository; this grants no merge authority."""
    if repository != REPOSITORY:
        return None
    if event == "pull_request":
        pr = payload.get("pull_request", {})
        if (
            pr.get("head", {}).get("repo", {}).get("full_name") != REPOSITORY
            or pr.get("base", {}).get("repo", {}).get("full_name") != REPOSITORY
            or pr.get("base", {}).get("ref") != "main"
        ):
            return None
        ref = pr.get("head", {}).get("ref", "")
    elif event != "workflow_dispatch":
        return None
    version = ref.removeprefix("release/v") if ref.startswith("release/v") else ""
    if not VERSION.fullmatch(version):
        return None
    if event == "pull_request" and payload["pull_request"].get("title") != f"chore(release): v{version}":
        return None
    return version


INTEGRATION_PREFIX = "integrate/"


def integration_pull(event: str, repository: str, payload: dict[str, Any]) -> bool:
    """Recognize an integration PR (`integrate/*` into main, in the owner repository): it runs the full matrix.

    A green integration PR then predicts a green candidate (learning L10 of 0.9.59). This selects jobs only: it is no
    release candidate, records no candidate source and grants no merge authority.
    """
    if event != "pull_request" or repository != REPOSITORY:
        return False
    pr = payload.get("pull_request", {})
    ref = pr.get("head", {}).get("ref", "")
    return (
        pr.get("head", {}).get("repo", {}).get("full_name") == REPOSITORY
        and pr.get("base", {}).get("repo", {}).get("full_name") == REPOSITORY
        and pr.get("base", {}).get("ref") == "main"
        and isinstance(ref, str)
        and ref.startswith(INTEGRATION_PREFIX)
        and len(ref) > len(INTEGRATION_PREFIX)
    )


def dispatch_pull(
    head: str,
    ref: str,
    get: Callable[[str], Any],
) -> dict[str, Any]:
    """Find the unique open canonical release PR for an exact candidate dispatch."""
    require(valid_sha(head), "candidate dispatch requires the exact source head")
    pulls = get(f"commits/{head}/pulls?per_page={PR_PAGE_SIZE}")
    require(isinstance(pulls, list) and len(pulls) < PR_PAGE_SIZE, "candidate pull request lookup may be truncated")
    matches: list[dict[str, Any]] = [
        pr
        for pr in pulls
        if pr["state"] == "open"
        and pr["draft"] is False
        and pr["head"]["sha"] == head
        and pr["head"]["ref"] == ref
        and valid_sha(pr["base"]["sha"])
        and release_version("pull_request", REPOSITORY, "", {"pull_request": pr})
    ]
    require(len(matches) == 1, "dispatch has no unique canonical open release PR")
    return matches[0]


def select_release() -> bool:
    """Recognize a canonical non-draft candidate without executing any focused code.

    Raises:
        CandidateError: The candidate has neither an exact open release PR nor, under a plain number, its own tag.
    """
    event, repository, ref, payload = context()
    if not release_version(event, repository, ref, payload):
        return False
    if event == "pull_request":
        pr = payload["pull_request"]
        require(
            pr.get("state") == "open"
            and pr.get("draft") is False
            and valid_sha(pr["head"].get("sha"))
            and valid_sha(pr["base"].get("sha"))
            and pr["head"]["sha"] != pr["base"]["sha"],
            "candidate requires an exact open non-draft release PR",
        )
    else:

        def get(path: str) -> Any:  # noqa: ANN401 - the GitHub JSON response is validated at the source boundary
            return json.loads(command(["gh", "api", f"repos/{REPOSITORY}/{path}"]))

        try:
            dispatch_pull(os.environ["GITHUB_SHA"], ref, get)
        except CandidateError:
            if not plain_candidate(ref, os.environ["GITHUB_SHA"]):
                raise
    return True


def plain_candidate(ref: str, head: str) -> bool:
    """Whether a dispatch on `ref` tests a candidate cut under its plain number X.Y.Z: it has no release PR.

    The tag must name exactly `head`, and `scripts/release_stage.py` must call it a candidate. An rc is always no.

    Raises:
        CandidateError: The facts about the tag contradict each other.
    """
    tag = ref.removeprefix("release/")
    stages = sibling("release_stage")
    if not stages.PLAIN.fullmatch(tag):
        return False
    read = sibling("release_chain").get
    try:
        if stages.tag_commit(read, tag) != head:
            return False
        return bool(stages.from_github(read, tag) == stages.CANDIDATE)
    except stages.StageError as exc:
        raise CandidateError(str(exc)) from exc


def github_read(path: str) -> Any:  # noqa: ANN401 - the GitHub JSON response is validated by each reader
    """One read-only GitHub API call on the owner repository."""
    return json.loads(command(["gh", "api", f"repos/{REPOSITORY}/{path}"]))


def github_artifact(artifact_id: int) -> bytes:
    """One artifact archive of the owner repository."""
    return command(["gh", "api", f"repos/{REPOSITORY}/actions/artifacts/{artifact_id}/zip"])


def git_diff(base: str, head: str) -> str:
    """The raw tree diff of `head` against `base` in this checkout."""
    return command(["git", "diff", "--raw", "-z", "--no-abbrev", "--no-renames", base, head]).decode()


def git_show(path: str, ref: str) -> str:
    """One file at `ref` in this checkout."""
    require(path in RELEASE_SCOPE and valid_sha(ref), "invalid release file request")
    return command(["git", "show", f"{ref}:{path}"]).decode()


def focused_release(
    context_: tuple[str, str, str, dict[str, Any]],
    *,
    read: Callable[[str], Any] = github_read,
    download: Callable[[int], bytes] = github_artifact,
    diff: Callable[[str, str], str] = git_diff,
    show: Callable[[str, str], str] = git_show,
) -> bool:
    """Whether a selected candidate runs the focused inventory; any doubt keeps the full one.

    Focused: an rc whose diff to its base is the release bump alone, on a base that passed main's full push run and
    its macOS lane itself.
    """
    event, repository, ref, payload = context_
    version = release_version(event, repository, ref, payload)
    if not (version and RC_VERSION.fullmatch(version)):
        return False
    try:
        pr = payload["pull_request"] if event == "pull_request" else dispatch_pull(os.environ["GITHUB_SHA"], ref, read)
        base, head = pr["base"]["sha"], pr["head"]["sha"]
        require(valid_sha(base) and valid_sha(head), "invalid release identity")
        files = raw_diff_files(diff(base, head))
        require(release_bump_only(files, show, base, head), "the diff to its base is more than the release bump")
        focused_base(read, download, base)
    except (CandidateError, subprocess.SubprocessError, OSError, LookupError, TypeError, ValueError) as exc:
        print(f"full candidate inventory: {exc}", file=sys.stderr)
        return False
    print(f"focused candidate inventory: v{version} changes only the release files of the tested base {base[:9]}")
    return True


def context() -> tuple[str, str, str, dict[str, Any]]:
    """Read only the public Actions event identity, never a token or workflow grant."""
    return (
        os.environ.get("GITHUB_EVENT_NAME", ""),
        os.environ.get("GITHUB_REPOSITORY", ""),
        os.environ.get("GITHUB_REF_NAME", ""),
        json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text()),
    )


def git(*args: str) -> str:
    """Read source identity without changing the checkout or executing its product code."""
    return command(["git", *args]).decode().strip()


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Refuse a source artifact that hides repeated provenance fields behind duplicate JSON keys."""
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate candidate source JSON key")
        result[key] = value
    return result


def record(root: Path) -> dict[str, Any]:
    """Record the checked-out tree and independently queried PR head tree before the full candidate is consumed."""
    import tomllib  # noqa: PLC0415 - only here: the signing policy loads this module with a runner's older python3

    event, repository, ref, payload = context()
    version = release_version(event, repository, ref, payload)
    require(version, "not an owner-repository canonical release candidate")
    source = git("rev-parse", "HEAD")
    require(source == os.environ.get("GITHUB_SHA"), "checkout differs from the Actions event SHA")
    tree = git("rev-parse", "HEAD^{tree}")
    if event == "pull_request":
        head = payload["pull_request"]["head"]["sha"]
        base = payload["pull_request"]["base"]["sha"]
        number = payload["pull_request"]["number"]
    else:
        head, base, number = source, git("merge-base", "HEAD", "origin/main"), None
    require(SHA.fullmatch(head) and SHA.fullmatch(base), "invalid source commit identity")
    require(git("rev-parse", f"{head}^{{tree}}") == tree, "tested merge tree differs from the exact release head tree")
    require(
        tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"] == version,
        "project version differs from the release branch",
    )
    return {
        "schema": 1,
        "repository": repository,
        "event": event,
        "version": version,
        "pr": number,
        "head": head,
        "base": base,
        "source_commit": source,
        "tree": tree,
        "run_id": int(os.environ["GITHUB_RUN_ID"]),
        "run_attempt": int(os.environ["GITHUB_RUN_ATTEMPT"]),
        "sources": {path: hashlib.sha256((root / path).read_bytes()).hexdigest() for path in (WORKFLOW, RECORDER)},
    }


COVERAGE_PARTS = ("unit-1", "unit-2", "integration-1", "integration-2")


def expected_jobs(event: str) -> dict[str, str]:
    """Name the complete reviewed full-candidate workload: six test cells, eight E2E cells and six Mac jobs."""
    require(event in ("pull_request", "workflow_dispatch"), "unsupported candidate event")
    success = {
        "Main batch admission",
        "Changed paths",
        "Secret scan",
        "Dependency audit",
        "Coverage",
        *[f"Coverage tests ({part})" for part in COVERAGE_PARTS],
        "Coverage floor",
        "Optional source plugins",
        "Plugin SDK candidate",
        "Lint, contracts and types",
        *WEB_TESTS,
        "Performance tests",
        *MAC_JOBS,
        "Public contract consumers",
        "Plugins in the browser",
        "Build",
        "Upgrade in place (published to candidate, Linux)",
        "Plugin template",
        "Browser image",
        "Release candidate source",
        "CI OK",
        *[f"make setup ({runner})" for runner in ("ubuntu-24.04", "ubuntu-24.04-arm")],
        *[f"Test (ubuntu-24.04, Python 3.15, {level})" for level in TEST_LEVELS],
        *[f"End-to-end {suite} (ubuntu-24.04)" for suite in E2E_SUITES],
        "Electron (ubuntu-24.04)",
        *[f"Consumer (heinzel-{name})" for name in CONSUMERS],
    }
    skipped = {
        "Main batch focused scope (${{ needs.admission.outputs.base }})",
        "Main batch delegated to ${{ needs.admission.outputs.run }}",
        "Site tests",
        "Focused tests (${{ matrix.lane }})",
        "macOS smoke",
        "Dispatch the coalesced macOS main run",  # a push to main only
        "Source plugin (${{ matrix.name }})",
        *[
            f"Stop after {name} failure"
            for name in ("commits", "dependency-review", "secrets", "audit", "setup", "lint")
        ],
    }
    (success if event == "pull_request" else skipped).update(
        ("Conventional commits", "Dependency review", "Sonar ratings", "Sonar scan")
    )
    return dict.fromkeys(success, "success") | dict.fromkeys(skipped, "skipped")


def focused_jobs(event: str) -> dict[str, str]:
    """The focused inventory of a release candidate whose diff to its base is the release bump alone.

    Every job of the full inventory is named: FOCUSED_SUCCESS (and the event's own pull request checks) succeed, the
    integration cells are left out of the test matrix, and every other job is skipped, a matrix under its unexpanded
    name. Only `validate` admits it, for an rc version with a release-only diff on a fully tested base.
    """
    full = expected_jobs(event)
    success = FOCUSED_SUCCESS | {
        name
        for name in ("Conventional commits", "Dependency review", "Sonar ratings", "Sonar scan")
        if full[name] == "success"
    }
    require(success <= set(full), "a focused job is not in the full inventory")
    inventory = dict.fromkeys(success, "success")
    for name in full:
        if name in success or name.startswith("Test ("):  # the unit cells run, the integration cells are excluded
            continue
        template = next((value for prefix, value in SKIPPED_MATRICES.items() if name.startswith(prefix)), name)
        inventory[template] = "skipped"
    return inventory


def release_files_only(files: dict[str, str]) -> bool:
    """Whether a diff (path to status) is the release bump alone: release files modified in place, version and lock."""
    return (
        bool(files)
        and all(status == "modified" for status in files.values())
        and set(files) <= FOCUSED_SCOPE
        and set(files) >= RELEASE_BUMP
    )


def bump_only(path: str, before: str, after: str, old: str, new: str) -> bool:
    """Whether one release file changed by the version bump alone, from `old` to `new`.

    CHANGELOG.md may change freely; a versioned file only on its version lines (BUMP_LINES; in uv.lock only the
    project's own entry); run_acceptance.py by exactly one added mapping line for `new`, shaped like the line above it.
    """
    if path == "CHANGELOG.md":
        return True
    lines, changed = before.split("\n"), after.split("\n")
    if path == ACCEPTANCE:
        index = next((i for i, (a, b) in enumerate(zip(lines, changed, strict=False)) if a != b), len(lines))
        if len(changed) != len(lines) + 1 or index == 0 or changed[:index] + changed[index + 1 :] != lines:
            return False
        above, added = ACCEPTANCE_ENTRY.fullmatch(changed[index - 1]), ACCEPTANCE_ENTRY.fullmatch(changed[index])
        return bool(above and added and added[2] == new and (added[1], added[3]) == (above[1], above[3]))
    pattern = BUMP_LINES.get(path)
    if pattern is None or len(lines) != len(changed) or lines == changed:
        return False
    form = re.compile(pattern.replace("{v}", re.escape(old)))
    return all(
        form.fullmatch(line)
        and after_line == line.replace(f'"{old}"', f'"{new}"')
        and (path != "uv.lock" or (index > 0 and lines[index - 1] == LOCK_PROJECT))
        for index, (line, after_line) in enumerate(zip(lines, changed, strict=True))
        if line != after_line
    )


def release_bump_only(files: dict[str, str], blob: Callable[[str, str], str], base: str, head: str) -> bool:
    """Whether a diff is the release bump alone by name (release_files_only) and by content (bump_only).

    `blob(path, ref)` reads one file at `base` or `head`; the versions are the project versions of pyproject.toml.
    """
    if not release_files_only(files):
        return False
    versions = [PROJECT_VERSION.search(blob("pyproject.toml", ref)) for ref in (base, head)]
    if versions[0] is None or versions[1] is None or versions[0][1] == versions[1][1]:
        return False
    old, new = versions[0][1], versions[1][1]
    return all(
        path == "CHANGELOG.md" or bump_only(path, blob(path, base), blob(path, head), old, new) for path in files
    )


def raw_diff_files(raw: str) -> dict[str, str]:
    """Path to status from `git diff --raw -z --no-abbrev --no-renames`: `modified` for an in-place change, else other.

    Raises:
        CandidateError: The output cannot be parsed.
    """
    records = raw.split("\0")
    if records and records[-1] == "":
        records.pop()
    require(len(records) % 2 == 0, "cannot parse the release diff")
    return {
        records[index + 1]: (
            "modified" if re.fullmatch(r":(100644|100755) \1 [0-9a-f]{40} [0-9a-f]{40} M", records[index]) else "other"
        )
        for index in range(0, len(records), 2)
    }


def sibling(name: str) -> Any:  # noqa: ANN401 - a reviewed sibling script loaded by path
    """A sibling release script of this checkout, loaded by path (it runs under `python3 -I` too)."""
    spec = importlib.util.spec_from_file_location(f"_release_candidate_{name}", Path(__file__).with_name(f"{name}.py"))
    require(spec is not None and spec.loader is not None, f"scripts/{name}.py cannot be loaded")
    assert spec is not None  # noqa: S101 - narrowed by the require above
    assert spec.loader is not None  # noqa: S101
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def focused_base(get: Callable[[str], Any], download: Callable[[int], bytes], parent: str) -> None:
    """The base of a focused candidate passed `main`'s full push run and its macOS lane itself, and `main` is not red.

    `check_base` of scripts/release_signing_policy.py (tested tree, not known red), and on `parent` itself the newest
    decisive push run and macOS main lane both passed with `CI OK` and ran their full workload (FULL_MAIN_PUSH,
    FULL_MAIN_MACOS: each job succeeded, none skipped): the focused inventory leans on them. A base whose own runs
    skipped that workload (a prose-only push) is refused outright, never resolved to an ancestor: fail closed.

    Raises:
        CandidateError: Either run did not pass on the parent, the base rule refuses, or the evidence is unreadable.
    """
    require(valid_sha(parent), "invalid focused candidate base")
    try:
        rules = sibling("release_base")
        sibling("release_signing_policy").check_base(rules, get, download, parent)
        push, macos = rules.main_runs(get, parent)
    except CandidateError:
        raise
    except Exception as exc:
        msg = f"the base {parent[:9]} of a focused candidate is not admitted: {type(exc).__name__}: {exc}"
        raise CandidateError(msg) from exc
    require(
        rules.verdict(push) == "pass" and rules.verdict(macos) == "pass",
        f"the base {parent[:9]} of a focused candidate has no passed main push run and macOS lane of its own",
    )
    for kind, runs, required in (("push run", push, FULL_MAIN_PUSH), ("macOS lane", macos, FULL_MAIN_MACOS)):
        run = rules.deciding_pass(runs)
        require(run is not None, f"the base {parent[:9]} of a focused candidate has no deciding passed main {kind}")
        concluded = {job.get("name"): job.get("conclusion") for job in job_inventory(get, run.id, run.attempt)}
        missing = sorted(name for name in required if concluded.get(name) != "success")
        require(
            not missing,
            f"the base {parent[:9]} of a focused candidate has no full main {kind} of its own "
            f"(not passed: {', '.join(missing)}); cut the full candidate",
        )


QUARANTINE_REGISTRY = "Quarantine registry"
QUARANTINE_PLAN = "Quarantine plan"
QUARANTINE_RUNS = frozenset({"Quarantine (ubuntu-24.04)", "Quarantine (macos-latest)"})
QUARANTINE_IDLE = "Quarantine (${{ matrix.os }})"


BROWSER_JOURNEY = "Browser journey (Xvfb)"
"""The hosted Xvfb browser journey (9h8l): non-blocking for its first release, then a required candidate job."""


NONBLOCKING_JOBS = frozenset({BROWSER_JOURNEY, QUARANTINE_PLAN, QUARANTINE_IDLE, *QUARANTINE_RUNS})
"""Candidate jobs whose conclusion never refuses a candidate (scripts/release_policy.json `nonblocking_jobs`).

The quarantine registry is not among them: it must pass."""


def browser_journey_lane(
    jobs: list[dict[str, Any]], run_id: object, head: str, attempt: int = 1
) -> list[dict[str, Any]]:
    """Check the non-blocking browser journey job and return the others for the exact inventory.

    Absent from a workflow that predates it; otherwise one job in the inventory of `attempt` (as the quarantine lane:
    a rerun lists a job it did not repeat under its own attempt) on the exact head, whatever it concluded.

    Raises:
        CandidateError: The journey ran twice, was rerun or belongs to another run or head.
    """
    found = [job for job in jobs if job.get("name") == BROWSER_JOURNEY]
    require(len(found) <= 1, "duplicated browser journey job")
    for job in found:
        require(
            job.get("run_id") == run_id
            and job.get("run_attempt") == attempt
            and job.get("head_sha") == head
            and job.get("status") == "completed"
            and job.get("conclusion") in {"success", "failure", "skipped", "cancelled"},
            "browser journey job changed or reran",
        )
    return [job for job in jobs if job.get("name") != BROWSER_JOURNEY]


def quarantine_lane(jobs: list[dict[str, Any]], run_id: object, head: str, attempt: int = 1) -> list[dict[str, Any]]:
    """Check the quarantine lane's jobs and return the others for the exact inventory.

    The lane (tests/quarantine.toml, scripts/quarantine.py) is absent from a workflow that predates it. Otherwise the
    required registry check passed, and the non-blocking plan and lane jobs are in the inventory of `attempt`: both OS
    jobs, whatever their tests did, or the one skipped placeholder when nothing is quarantined. A lane failure never
    refuses a candidate; a missing, extra or foreign-attempt lane job does.

    Raises:
        CandidateError: The lane's jobs are incomplete, duplicated, rerun or the registry check did not pass.
    """
    jobs = browser_journey_lane(jobs, run_id, head, attempt)  # the other non-blocking lane, wherever this is checked
    names = {QUARANTINE_REGISTRY, QUARANTINE_PLAN, QUARANTINE_IDLE, *QUARANTINE_RUNS}
    lane = [job for job in jobs if job.get("name") in names]
    if not lane:
        return jobs
    found = sorted(str(job.get("name")) for job in lane)
    require(
        found
        in (
            sorted({QUARANTINE_REGISTRY, QUARANTINE_PLAN, *QUARANTINE_RUNS}),
            sorted({QUARANTINE_REGISTRY, QUARANTINE_PLAN, QUARANTINE_IDLE}),
        ),
        "missing, extra or duplicated quarantine lane jobs",
    )
    for job in lane:
        # A lane job that hit its time limit ends cancelled; it still never blocks the candidate.
        allowed = {"success"} if job["name"] == QUARANTINE_REGISTRY else {"success", "failure", "skipped", "cancelled"}
        if job["name"] == QUARANTINE_IDLE:
            allowed = {"skipped"}
        require(
            job.get("run_id") == run_id
            and job.get("run_attempt") == attempt
            and job.get("head_sha") == head
            and job.get("status") == "completed"
            and job.get("conclusion") in allowed,
            "quarantine lane job failed its registry check, changed or reran",
        )
    return [job for job in jobs if job.get("name") not in names]


def job_inventory(get: Callable[[str], Any], run_id: int, attempt: int = 1) -> list[dict[str, Any]]:
    """Exhaust the immutable job pages of one attempt and refuse inconsistent totals or duplicate IDs.

    Raises:
        CandidateError: The complete bounded inventory cannot be collected.
    """
    rows: list[Any] = []
    total = None
    for page in range(1, math.ceil(MAX_JOBS / JOBS_PAGE) + 1):
        data = get(f"actions/runs/{run_id}/attempts/{attempt}/jobs?per_page={JOBS_PAGE}&page={page}")
        require(
            isinstance(data, dict) and type(data.get("total_count")) is int and isinstance(data.get("jobs"), list),
            "malformed candidate job page",
        )
        if total is None:
            total = data["total_count"]
        require(data["total_count"] == total and 0 < total <= MAX_JOBS, "candidate job count changed or exceeds bound")
        rows.extend(data["jobs"])
        require(len(rows) <= total, "extra jobs beyond declared inventory")
        if len(rows) == total:
            require(all(isinstance(row, dict) and type(row.get("id")) is int for row in rows), "malformed job identity")
            require(len({row["id"] for row in rows}) == total, "duplicate candidate job IDs")
            return rows
        require(data["jobs"], "truncated candidate job inventory")
    message = "candidate job pagination exceeded bound"
    raise CandidateError(message)


def by_name(jobs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Index one attempt's jobs by their unique name.

    Raises:
        CandidateError: A job is unnamed or a name repeats.
    """
    names = [job.get("name") for job in jobs]
    require(all(isinstance(name, str) for name in names) and len(set(names)) == len(names), "ambiguous job names")
    return {job["name"]: job for job in jobs}


def attempt_inventory(earlier: dict[str, dict[str, Any]], names: set[str]) -> dict[str, dict[str, Any]]:
    """An earlier attempt's jobs under the latest inventory's names.

    A matrix whose needed job did not pass is never expanded: that attempt lists one skipped or cancelled job under the
    unexpanded name, and a rerun lists the expanded jobs (0.9.62 candidate, "Consumer (${{ matrix.name }})"). Those
    jobs count as not run in the earlier attempt. Any other difference refuses.

    Raises:
        CandidateError: The attempts list different jobs.
    """
    unexpanded = {
        name
        for name, row in earlier.items()
        if name not in names and "${{ matrix." in name and row.get("conclusion") in ("skipped", "cancelled")
    }
    prefixes = tuple(name.split("${{", 1)[0] for name in unexpanded)
    absent = names - set(earlier)
    require(
        set(earlier) - names == unexpanded and all(name.startswith(prefixes) for name in absent),
        "an earlier candidate attempt ran a different job inventory",
    )
    return {**{name: row for name, row in earlier.items() if name in names}, **{name: {} for name in absent}}


def moment(value: object) -> datetime:
    """Parse one GitHub timestamp, refusing a missing one."""
    require(isinstance(value, str), "candidate timestamp missing")
    text = str(value)  # Python before 3.11 reads no "Z": GitHub's UTC suffix as the offset it means
    return datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)


def same_execution(earlier: dict[str, Any], later: dict[str, Any]) -> bool:
    """A later attempt lists a passed job it did not rerun with the original execution's timestamps and runner."""
    keys = ("conclusion", "started_at", "completed_at", "runner_id", "runner_name")
    return earlier.get("conclusion") == "success" and all(earlier.get(key) == later.get(key) for key in keys)


def rerun_history(
    run: dict[str, Any], jobs: list[dict[str, Any]], attempts: dict[int, dict[str, Any]], head: str
) -> tuple[dict[str, int], list[dict[str, Any]]]:
    """Find the attempt each passed job of the latest inventory ran in, and which jobs a rerun replaced.

    GitHub lists every job in every attempt: a job a rerun did not repeat keeps its original timestamps and runner
    under the new attempt. Each earlier attempt must be a failed attempt of the same run, head, branch and workflow
    with the same job names. A rerun counts (owner 2026-12-02): a job GitHub ran again, green before or not, is judged
    by its latest run, which must lie inside its attempt.

    Returns:
        The executing attempt per passed job, and the rerun jobs with their attempt and attempt-1 conclusion.

    Raises:
        CandidateError: An earlier attempt is missing, foreign or contradicts the latest inventory.
    """
    final = run["run_attempt"]
    require(set(attempts) == set(range(1, final)), "candidate rerun lacks the evidence of an earlier attempt")
    latest = by_name(jobs)
    history = {final: latest}
    starts = {final: run.get("run_started_at")}
    for number in range(1, final):
        meta, rows = attempts[number].get("run") or {}, attempts[number].get("jobs") or []
        require(
            meta.get("id") == run["id"]
            and meta.get("run_attempt") == number
            and meta.get("head_sha") == head
            and meta.get("path") == WORKFLOW
            and meta.get("event") == run.get("event")
            and meta.get("head_branch") == run.get("head_branch")
            and meta.get("status") == "completed"
            and meta.get("conclusion") in ("failure", "cancelled"),
            "an earlier candidate attempt is not a failed attempt of the same run and head",
        )
        require(
            all(
                row.get("run_id") == run["id"]
                and row.get("run_attempt") == number
                and row.get("head_sha") == head
                and row.get("status") == "completed"
                for row in rows
            ),
            "an earlier candidate attempt has an unbound or incomplete job",
        )
        history[number] = attempt_inventory(by_name(rows), set(latest))
        starts[number] = meta.get("run_started_at")
    if final > 1:
        require(
            all(moment(starts[number]) < moment(starts[number + 1]) for number in range(1, final)),
            "candidate attempts are out of order",
        )
    executed: dict[str, int] = {}
    reruns: list[dict[str, Any]] = []
    for name, row in sorted(latest.items()):
        if row.get("conclusion") != "success":
            continue
        attempt = final
        while attempt > 1 and same_execution(history[attempt - 1][name], row):
            attempt -= 1
        executed[name] = attempt
        if attempt > 1:
            require(moment(row.get("started_at")) >= moment(starts[attempt]), "a rerun job ran outside its attempt")
            reruns.append({"job": name, "attempt": attempt, "first_conclusion": history[1][name].get("conclusion")})
    return executed, reruns


def validate(evidence: dict[str, Any], expected: ExpectedCandidate, approved_sources: dict[str, str]) -> dict[str, Any]:
    """Consume a real completed attempt's evidence only, without aliasing checks or replacing any main gate.

    `jobs` is the latest attempt's complete inventory; `attempts` holds every earlier attempt's run and inventory.
    """
    run, jobs, proof, pr, source, head = (evidence[key] for key in ("run", "jobs", "proof", "pr", "source", "head"))
    expected_head = expected.head
    expected_tree = expected.tree
    require(
        valid_sha(expected_head) and valid_sha(expected_tree),
        "invalid expected head or tree",
    )
    require(
        set(approved_sources) == {WORKFLOW, RECORDER}
        and all(DIGEST.fullmatch(value) for value in approved_sources.values()),
        "missing reviewed CI source pins",
    )
    require(
        type(run.get("id")) is int and run["id"] == expected.run_id and run["id"] > 0,
        "candidate is not the expected run; never substitute a competing run",
    )
    require(
        type(run.get("run_attempt")) is int and 1 <= run["run_attempt"] <= MAX_ATTEMPTS,
        f"candidate must be one of the run's first {MAX_ATTEMPTS} attempts",
    )
    require(
        run.get("repository", {}).get("full_name") == REPOSITORY
        and run.get("head_repository", {}).get("full_name") == REPOSITORY
        and run.get("path") == WORKFLOW,
        "wrong candidate repository or workflow",
    )
    require(
        run.get("status") == "completed" and run.get("conclusion") == "success",
        "candidate is not completed successfully",
    )
    event = run.get("event")
    require(event in ("pull_request", "workflow_dispatch"), "candidate event is not a PR or explicit dispatch")
    require(run.get("head_sha") == expected_head, "candidate run is not the exact expected head")
    require(
        pr.get("number") == expected.pr_number
        and (
            pr.get("state") == "open"
            if expected.merged is None
            else (
                pr.get("state") == "closed"
                and pr.get("merged") is True
                and pr.get("merge_commit_sha") == expected.merged[0]
            )
        )
        and pr.get("draft") is False
        and pr.get("head", {}).get("sha") == expected_head,
        "release PR is no longer the expected open head",
    )
    version = release_version("pull_request", REPOSITORY, "", {"pull_request": pr})
    require(version and run.get("head_branch") == f"release/v{version}", "candidate branch/title is not canonical")
    require(
        proof.get("schema") == 1
        and proof.get("repository") == REPOSITORY
        and proof.get("event") == event
        and proof.get("run_id") == run["id"]
        and type(proof.get("run_attempt")) is int
        and proof.get("head") == expected_head
        and proof.get("tree") == expected_tree
        and proof.get("version") == version
        and proof.get("sources") == approved_sources,
        "candidate source artifact differs from reviewed run or release identity",
    )
    base = expected.merged[1] if expected.merged is not None else pr.get("base", {}).get("sha")
    require(proof.get("base") == base, "release base changed after candidate execution")
    require(
        head.get("sha") == expected_head and head.get("commit", {}).get("tree", {}).get("sha") == expected_tree,
        "live release head tree differs",
    )
    require(
        source.get("sha") == proof.get("source_commit")
        and source.get("commit", {}).get("tree", {}).get("sha") == expected_tree,
        "tested checkout tree differs",
    )
    if event == "pull_request":
        require(
            proof.get("pr") == pr.get("number")
            and [p.get("sha") for p in source.get("parents", [])] == [proof["base"], expected_head],
            "PR merge source does not bind its exact base and head",
        )
    else:
        require(
            proof.get("pr") is None and proof.get("source_commit") == expected_head,
            "dispatch source differs from the exact release head",
        )
    complete = jobs
    jobs = quarantine_lane(jobs, run["id"], expected_head, run["run_attempt"])
    inventory = expected_jobs(event)
    # A release candidate (rc) whose diff to its base is the release bump alone may show the focused inventory; a
    # final, or any other diff, only the full one. verify() then holds its base to main's full push run and macOS lane.
    focused = (
        {job.get("name") for job in jobs} != set(inventory)
        and RC_VERSION.fullmatch(str(version)) is not None
        and release_files_only(evidence.get("scope") or {})
    )
    if focused:
        inventory = focused_jobs(event)
    require(
        len(jobs) == len(inventory) and {job.get("name") for job in jobs} == set(inventory),
        "missing, extra or short-matrix candidate jobs",
    )
    require(len({job.get("id") for job in jobs}) == len(jobs), "duplicate candidate job IDs")
    for job in jobs:
        require(
            job.get("run_id") == run["id"]
            and job.get("run_attempt") == run["run_attempt"]
            and job.get("head_sha") == expected_head
            and job.get("status") == "completed"
            and job.get("conclusion") == inventory[job["name"]],
            "candidate job failed, changed, reran or skipped workload",
        )
        if inventory[job["name"]] == "success":
            require(
                type(job.get("runner_id")) is int and job["runner_id"] > 0 and job.get("steps"),
                "candidate workload never acquired a runner",
            )
    executed, reruns = rerun_history(run, complete, evidence.get("attempts") or {}, expected_head)
    require(
        proof["run_attempt"] == executed.get(SOURCE_JOB),
        "candidate source artifact was not recorded by its job's executing attempt",
    )
    created, finished = run.get("created_at"), run.get("updated_at")
    require(isinstance(created, str) and isinstance(finished, str), "candidate timestamps missing")
    duration = (datetime.fromisoformat(finished) - datetime.fromisoformat(created)).total_seconds()
    require(duration >= 0, "candidate timestamps reversed")
    return {
        "schema": 1,
        "run_id": run["id"],
        "run_attempt": run["run_attempt"],
        "reruns": reruns,
        "event": event,
        "head": expected_head,
        "tree": expected_tree,
        "base": proof["base"],
        "source_commit": proof["source_commit"],
        "job_count": len(jobs),
        "created_at": created,
        "updated_at": finished,
        "workflow_wall_seconds": duration,
        "sources": approved_sources,
    } | ({"inventory": "focused"} if focused else {})


def discover(get: Callable[[str], Any], expected_head: str) -> int:
    """Require one CI run on this exact head; never select a later green from a competing run.

    The run may be at any of its first MAX_ATTEMPTS attempts; verify() checks what each rerun replaced.

    Raises:
        CandidateError: Run identity is ambiguous, incomplete or outside the bounded listing.
    """
    require(valid_sha(expected_head), "invalid release head for candidate discovery")
    rows = []
    total = None
    for page in range(1, 11):
        data = get(f"actions/workflows/ci.yml/runs?head_sha={expected_head}&per_page=100&page={page}")
        require(
            isinstance(data, dict)
            and type(data.get("total_count")) is int
            and isinstance(data.get("workflow_runs"), list),
            "malformed candidate run listing",
        )
        if total is None:
            total = data["total_count"]
        require(data["total_count"] == total and 0 < total <= MAX_JOBS, "candidate run listing changed or is empty")
        rows.extend(data["workflow_runs"])
        require(len(rows) <= total, "extra candidate runs beyond listing total")
        if len(rows) == total:
            require(
                len(rows) == 1
                and type(rows[0].get("id")) is int
                and rows[0]["id"] > 0
                and rows[0].get("head_sha") == expected_head
                and type(rows[0].get("run_attempt")) is int
                and 1 <= rows[0]["run_attempt"] <= MAX_ATTEMPTS,
                "ambiguous, changed or too often rerun candidate; retain all original runs",
            )
            return int(rows[0]["id"])
        require(data["workflow_runs"], "truncated candidate run listing")
    message = "candidate run listing exceeded bound"
    raise CandidateError(message)


def release_diff(get: Callable[[str], Any], base: str, head: str) -> dict[str, str]:
    """Path to status of the release head against its base, read from GitHub (the head must contain the base).

    Raises:
        CandidateError: The comparison is unreadable, truncated or the head does not descend from the base.
    """
    require(valid_sha(base) and valid_sha(head), "invalid release diff identity")
    data = get(f"compare/{base}...{head}")
    require(
        isinstance(data, dict)
        and data.get("status") == "ahead"
        and data.get("behind_by") == 0
        and isinstance(data.get("files"), list)
        and 0 < len(data["files"]) < 300  # noqa: PLR2004 - GitHub lists at most 300 files of a comparison
        and all(isinstance(row, dict) and isinstance(row.get("filename"), str) for row in data["files"]),
        "cannot read the release diff against its base",
    )
    return {row["filename"]: str(row.get("status")) for row in data["files"]}


def release_blob(get: Callable[[str], Any], path: str, ref: str) -> str:
    """One release file at commit `ref`, read from GitHub.

    Raises:
        CandidateError: The path is no release file, or the answer is no complete file.
    """
    require(path in RELEASE_SCOPE and valid_sha(ref), "invalid release file request")
    data = get(f"contents/{path}?ref={ref}")
    require(
        isinstance(data, dict) and data.get("encoding") == "base64" and data.get("type") == "file",
        f"cannot read {path} at {ref[:9]}",
    )
    return base64.b64decode("".join(data["content"].split()), validate=True).decode()


def source_bytes(get: Callable[[str], Any], path: str, ref: str) -> bytes:
    """Decode an exact official source blob, never a moving branch or an unchecked path."""
    require(path in (WORKFLOW, RECORDER) and SHA.fullmatch(ref), "invalid reviewed source request")
    data = get(f"contents/{path}?ref={ref}")
    require(
        isinstance(data, dict) and data.get("encoding") == "base64" and data.get("type") == "file",
        "source blob missing",
    )
    return base64.b64decode("".join(data["content"].split()), validate=True)


def produced_artifact(artifacts: list[Any], name: str, job: dict[str, Any] | None) -> dict[str, Any]:
    """The one unexpired same-name artifact uploaded while its producer job's latest execution ran.

    An artifact has no attempt of its own; a rerun job's upload falls inside the rerun's window, an earlier attempt's
    upload does not.

    Raises:
        CandidateError: The producer is missing, or not exactly one upload falls inside its window.
    """
    if job is None:
        message = f"no producer job for the {name} artifact"
        raise CandidateError(message)
    start, end = moment(job.get("started_at")), moment(job.get("completed_at"))
    matches = [
        row
        for row in artifacts
        if isinstance(row, dict)
        and row.get("name") == name
        and isinstance(row.get("created_at"), str)
        and start <= moment(row["created_at"]) <= end
    ]
    require(
        len(matches) == 1 and matches[0].get("expired") is False,
        f"{name} artifact absent, duplicated or not from its job's latest attempt",
    )
    return matches[0]


def verify(
    get: Callable[[str], Any],
    download: Callable[[int], bytes],
    expected: ExpectedCandidate,
    approved_sources: dict[str, str],
) -> dict[str, Any]:
    """Read every attempt's jobs and the same-run artifacts of each producer's latest attempt, then re-fetch the run."""
    run_id, pr_number, expected_head = expected.run_id, expected.pr_number, expected.head
    require(
        type(run_id) is int
        and run_id > 0
        and type(pr_number) is int
        and pr_number > 0
        and valid_sha(expected_head)
        and valid_sha(expected.tree),
        "invalid expected candidate identity",
    )
    run = get(f"actions/runs/{run_id}")
    require(isinstance(run, dict) and run.get("status") == "completed", "candidate run is not terminal")
    final = run.get("run_attempt")
    require(
        type(final) is int and 1 <= final <= MAX_ATTEMPTS, f"candidate must be one of the first {MAX_ATTEMPTS} attempts"
    )
    inventory = job_inventory(get, run_id, final)
    attempts = {
        number: {"run": get(f"actions/runs/{run_id}/attempts/{number}"), "jobs": job_inventory(get, run_id, number)}
        for number in range(1, final)
    }
    latest = {job.get("name"): job for job in inventory}
    data = get(f"actions/runs/{run_id}/artifacts?per_page=100")
    require(
        isinstance(data, dict) and data.get("total_count") == len(data.get("artifacts", [])),
        "truncated artifact inventory",
    )
    artifact = produced_artifact(data["artifacts"], ARTIFACT, latest.get(SOURCE_JOB))
    require(
        artifact.get("workflow_run", {}).get("id") == run_id
        and artifact.get("workflow_run", {}).get("head_sha") == expected_head,
        "artifact belongs to another run or head",
    )
    require(type(artifact.get("id")) is int and artifact["id"] > 0, "malformed source artifact ID")
    apps = {}
    for name, producer in APP_ARTIFACTS.items():
        if not any(row.get("name") == name for row in data["artifacts"] if isinstance(row, dict)):
            continue  # Publish then builds the apps itself
        app = produced_artifact(data["artifacts"], name, latest.get(producer))
        require(
            app.get("workflow_run", {}).get("id") == run_id
            and app.get("workflow_run", {}).get("head_sha") == expected_head
            and type(app.get("id")) is int
            and app["id"] > 0
            and re.fullmatch(r"sha256:[0-9a-f]{64}", str(app.get("digest", ""))),
            f"{name} artifact is not bound to the candidate run and head",
        )
        apps[name] = {"id": app["id"], "digest": app["digest"], "job": producer}
    archive = download(artifact["id"])
    require(len(archive) <= 1024 * 1024, "candidate source artifact exceeds bound")
    with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
        require(zipped.namelist() == [PROOF_FILE], "unexpected candidate source archive contents")
        require(zipped.getinfo(PROOF_FILE).file_size <= MAX_PROOF, "candidate source proof exceeds bound")
        proof = json.loads(zipped.read(PROOF_FILE), object_pairs_hook=unique_object)
    require(
        isinstance(proof, dict)
        and all(
            isinstance(proof.get(key), str) and SHA.fullmatch(proof[key])
            for key in ("source_commit", "head", "base", "tree")
        ),
        "malformed candidate source identities",
    )
    pr = get(f"pulls/{pr_number}")
    scope = None
    event = run.get("event")
    if event in ("pull_request", "workflow_dispatch"):
        try:
            names = {job.get("name") for job in quarantine_lane(inventory, run_id, expected_head, final)}
        except CandidateError:
            names = set()  # validate() refuses the lane with its own reason
        if names == set(focused_jobs(event)):
            base = expected.merged[1] if expected.merged is not None else (pr.get("base") or {}).get("sha")
            scope = release_diff(get, str(base), expected_head)
            require(
                release_bump_only(scope, lambda path, ref: release_blob(get, path, ref), str(base), expected_head),
                "the release diff changes more than the version bump: a focused inventory is refused, run the full one",
            )
    head = get(f"commits/{expected_head}")
    source = get(f"commits/{proof['source_commit']}")
    for path, digest in approved_sources.items():
        require(
            hashlib.sha256(source_bytes(get, path, proof["source_commit"])).hexdigest() == digest,
            "executed CI source differs from independent review",
        )
    require(get(f"actions/runs/{run_id}") == run, "candidate run changed during evidence collection")
    result = validate(
        {
            "run": run,
            "jobs": inventory,
            "attempts": attempts,
            "proof": proof,
            "pr": pr,
            "source": source,
            "head": head,
            "scope": scope,
        },
        expected,
        approved_sources,
    )
    if result.get("inventory") == "focused":
        focused_base(get, download, result["base"])
    reran = {row["job"]: row["attempt"] for row in result["reruns"]}
    result["artifacts"] = {
        name: binding | {"attempt": reran.get(binding["job"], 1)} for name, binding in apps.items()
    } | {ARTIFACT: {"id": artifact["id"], "job": SOURCE_JOB, "attempt": proof["run_attempt"]}}
    return result


def tested_merge(get: Callable[[str], Any], download: Callable[[int], bytes], commit: str) -> str:
    """Why `main`'s `commit` needs no macOS lane of its own: a release merge whose tree its candidate already tested.

    The commit is the merge of one release PR and changes only the version (release_bump_only); its tree and its one
    parent are the PR head's; that head's one CI run passes `verify`; and the parent passed main's full push run and
    macOS lane itself (focused_base), for a full candidate too. The lane's green result then hides no red run below it.

    Raises:
        CandidateError: Any of it does not hold.
    """
    require(valid_sha(commit), "invalid main commit")
    pulls = get(f"commits/{commit}/pulls?per_page={PR_PAGE_SIZE}")
    require(
        isinstance(pulls, list)
        and len(pulls) == 1
        and pulls[0].get("merge_commit_sha") == commit
        and release_version("pull_request", REPOSITORY, "", {"pull_request": pulls[0]}),
        "not the merge of one release pull request",
    )
    number, head = pulls[0]["number"], pulls[0]["head"]["sha"]
    require(valid_sha(head), "invalid release head")
    merged, source = (
        (row["sha"], row["commit"]["tree"]["sha"], [parent["sha"] for parent in row["parents"]])
        for row in (get(f"commits/{commit}"), get(f"commits/{head}"))
    )
    require(merged[0] == commit and source[0] == head, "the merge or the release head cannot be read")
    require(merged[1:] == source[1:], "the merge has another tree or parent than the release head")
    require(len(merged[2]) == 1 and valid_sha(merged[2][0]), "the release merge has not exactly one parent")
    tree, base = merged[1], merged[2][0]
    require(
        release_bump_only(
            release_diff(get, base, commit), lambda path, ref: release_blob(get, path, ref), base, commit
        ),
        "the merge changes more than the version",
    )
    pins = {path: hashlib.sha256(source_bytes(get, path, commit)).hexdigest() for path in (WORKFLOW, RECORDER)}
    expected = ExpectedCandidate(discover(get, head), number, head, tree, merged=(commit, base))
    result = verify(get, download, expected, pins)
    if result.get("inventory") != "focused":  # verify() held a focused candidate's base to it already
        focused_base(get, download, base)
    return f"release candidate run {result['run_id']} tested the tree of {commit[:9]}, only the version changed"


def merged_release(commit: str) -> bool:
    """Whether `tested_merge` holds for `commit`, read from GitHub; the reason is printed, any doubt is a no."""
    try:
        reason = tested_merge(github_read, github_artifact, commit)
    except Exception as exc:  # noqa: BLE001 - unreadable evidence of any shape runs the full lane
        print(f"macOS lane: runs in full ({type(exc).__name__}: {exc})")
        return False
    print(f"macOS lane: not run again, {reason}")
    return True


def main() -> int:
    """Select full release CI, record its real checkout, or verify one externally selected immutable run."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    select = commands.add_parser("select")
    select.add_argument("--output", type=Path, required=True)
    recording = commands.add_parser("record")
    recording.add_argument("--output", type=Path, required=True)
    merging = commands.add_parser("merged")
    merging.add_argument("--output", type=Path, required=True)
    asking = commands.add_parser("ask", help="run one read of GitHub, asked again when it got no usable answer")
    asking.add_argument("argv", nargs=argparse.REMAINDER)
    checking = commands.add_parser("verify")
    checking.add_argument("--run-id", type=int, required=True)
    checking.add_argument("--pr", type=int, required=True)
    checking.add_argument("--head", required=True)
    checking.add_argument("--tree", required=True)
    checking.add_argument("--workflow-sha256", required=True)
    checking.add_argument("--recorder-sha256", required=True)
    args = parser.parse_args()
    if args.command == "ask":
        return ask(args.argv)
    if args.command == "select":
        selected = select_release()
        event, repository, ref, payload = context()
        matrix = selected or integration_pull(event, repository, payload)
        focused = selected and focused_release((event, repository, ref, payload))
        with args.output.open("a") as output:
            output.write(f"full_release={str(selected).lower()}\n")
            # The full candidate matrix: a release candidate, or an integration PR that predicts one (L10).
            output.write(f"full_matrix={str(matrix).lower()}\n")
            # A release candidate of the release bump alone on a fully tested base: the focused inventory.
            output.write(f"focused_release={str(focused).lower()}\n")
    elif args.command == "merged":
        tested = merged_release(os.environ["GITHUB_SHA"])
        with args.output.open("a") as output:
            output.write(f"tested={str(tested).lower()}\n")
    elif args.command == "verify":

        def get(path: str) -> Any:  # noqa: ANN401 - the GitHub JSON response is validated at the evidence boundary
            return json.loads(command(["gh", "api", f"repos/{REPOSITORY}/{path}"]))

        def download(artifact_id: int) -> bytes:
            return command(["gh", "api", f"repos/{REPOSITORY}/actions/artifacts/{artifact_id}/zip"])

        result = verify(
            get,
            download,
            ExpectedCandidate(args.run_id, args.pr, args.head, args.tree),
            {WORKFLOW: args.workflow_sha256, RECORDER: args.recorder_sha256},
        )
        print(json.dumps(result, indent=2))
    else:
        proof = record(Path.cwd())
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x") as output:
            output.write(json.dumps(proof, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
