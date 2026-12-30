# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""The Core release chain in GitHub Actions (workflow "Release"), one step per command.

Every step reads GitHub state first, so a new run of the workflow continues where the last one stopped, and the
release completes with no machine of ours awake.

Order and rules (they are the rules the local driver kept):
- plan: the version, and what is done already. A cut needs first-attempt Linux push and macOS dispatch workload
  on the exact main tip, the previous release terminal (its `acceptance.json` exists), and releasable commits
  since the last tag. The intro, unless given, is drafted from the
  same commits the notes list.
- scope: the release commit is one commit on that tip and changes only the release files.
- notes: the new CHANGELOG.md section names every commit since the last tag (a combine by all its members).
- freeze: while a release PR is open, the check "Release freeze" fails on every other open PR.
- candidate: the release PR's one CI run at its latest of at most 3 attempts, full job inventory, every rerun job
  red before and green on the same run, head and tree (scripts/release_candidate.py).
- merge: only when main has not moved since the candidate base and every check main's rules require has passed on
  the head (the merge state is never read); squash, pinned to the verified head.
- compose: dispatched once PyPI and the tag agree on the published Core wheel; for an rc beside its upload to PyPI,
  once the tag's wheel is verified on GitHub. The plugins publish an rc's app only after PyPI serves that wheel.
- snapshot: after the GitHub release, PyPI and the composed app exist: the wheel and profile digests, with the
  GitHub and PyPI wheel equal.
- tail-retry: whether a failed tail starts again by itself: not after a rejection, and not when it failed at the same
  step for the same reason as the tail before it. A failure whose reason nothing names, or that only the network or the
  machine explains, is tried again, 3 runs in all.
- wait-older: wait for older release tails before entering the shared writer queue. An older release whose tail
  failed out (3 failed first-attempt runs, or the last two for the same reason; none running) is absorbed: it keeps no
  marker and is never accepted.
- verdict: recheck older tails, the published bytes and this run's first-attempt acceptance receipts under one writer;
  then the marker, then Latest.
  Each receipt is the reduction of the sharded acceptance (acceptance.yml, every shard of its OS, same attempt).
- dry run: plan (optionally pinned to a given cut SHA on main) and the candidate verdict of that version's release
  PR, read-only: nothing is pushed, merged or published (`plan --dry-run`, `candidate --dry-run`).
- supersede: a rejected marker is replaced only by a fresh first-attempt accepted verdict of a newer tail run on
  the same published wheel and profile, dispatched by a person from a main that moved since the rejecting run (a
  harness bug fixed since); the automatic dispatch-again never supersedes. The rejected bytes are first kept as
  `acceptance-run-RUN.json`, and the new marker lists every kept verdict under `supersedes`: history is appended,
  never rewritten. Other bytes, the same main, a bot's dispatch, a not-accepted verdict, or a newer final Latest keep
  the rejection.
- newest-accepted: the newest release whose authenticated marker accepts it, skipping absorbed or pending ones; the
  dry run's tail checks run against it (`newest-accepted`, then `verdict --dry-run`).
- probe (dry run with probe, from main only): the owner's token on a throwaway branch and draft PR, removed again.

Usage: uv run --no-project --frozen --no-build --python 3.15 python scripts/release_chain.py COMMAND ...
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

REPOSITORY = "helmut-hoffer-von-ankershoffen/heinzel"
PLUGINS = "helmut-hoffer-von-ankershoffen/heinzel-plugins"
CI = "ci.yml"
MARKER = "acceptance.json"
HISTORY = re.compile(r"acceptance-run-([1-9][0-9]*)\.json")
"""A superseded rejected marker, kept byte for byte beside the current one (`acceptance-run-RUN.json`)."""
MAX_SUPERSEDED = 10
"""At most this many kept rejections one marker lists (the updater reads at most 4096 bytes of it)."""
FREEZE_CHECK = "Release freeze"
ACCEPTED = ("ACCEPTED", "ACCEPTED_EXCEPT_UNPROVABLE")
RC_ACCEPTED = ("CANDIDATE_ACCEPTED", "CANDIDATE_ACCEPTED_EXCEPT_UNPROVABLE")
"""A release candidate's verdicts: its bytes proved as an explicit candidate (the public path selects only finals)."""
RECEIPT_SCHEMA = 2  # the sharded acceptance reduction (scripts/acceptance/reduce.py --release)
RECEIPTS = {"Linux": "acceptance-result-Linux", "macOS": "acceptance-result-macOS"}
VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:rc([1-9][0-9]*))?")
"""An exact version: the final X.Y.Z or its release candidate X.Y.ZrcN (N from 1, no leading zero)."""
VERDICT_JOB = "Verdict, marker, Latest"
ACCEPT_BUILD, ACCEPT_BUILD_JOB = "accept-build.yml", "Write its acceptance.json"
"""The jobs that write an accepted marker: of the tail, and of a build's small acceptance."""
BUILD = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.dev[1-9][0-9]*")
"""A build for the channel Dev: never a release, never Latest, never in the chain."""
FINAL = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
"""A final version: the only kind that is ever Latest, stable or the base the next release counts from."""
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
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
NOT_RELEASABLE = re.compile(r"^(chore\(release\)|docs|test|ci|style)(\([^)]*\))?!?:")
USER_FACING = re.compile(r"^(feat|fix|perf|revert)(\([^)]*\))?!?:\s*")
COMBINES = re.compile(r"^Combines #(?P<number>\d+) (?P<subject>\S.*)$")
INTEGRATES = re.compile(r"^(?:[-*] )?Integrates (?P<subject>[a-z]+(?:\([^)]+\))?!?: \S.*?)(?: \[bead [^\]]+\])*$")
# A combine's own subject; the notes list its members instead (scripts/changelog_combines.py).
COMBINE_LINE = re.compile(r"\bcombine of\b", re.IGNORECASE)
MEMBERS = re.compile(r"^(?:Combines #(\d+)\b.*|Merged via this PR:\s*(.*))$", re.MULTILINE)
TAIL = "release-tail.yml"
DEFER_LATEST_TRAILER = "Heinzel-Release-Tail"
DEFER_LATEST_STATUS = "heinzel/release-tail-required"
DEFER_LATEST_CANDIDATE = "Heinzel-Release-Candidate: hosted-chain"
ABSORB_AFTER = 3  # failed first-attempt tail runs of a version (the dispatch-again cap): its tail failed out
AGAIN_JOB = "Dispatch the tail again after a failure"  # release-tail.yml, dispatch-again: never a tail's own failure
NO_CAUSE = "no cause named"  # a failed job whose annotations say only that a command exited
EXIT_NOTE = re.compile(r"Process completed with exit code \d+\.?")
TRANSIENT = re.compile(
    r"HTTP (?:Error )?(?:429|5\d\d)\b|Too Many Requests|Server Error|Bad Gateway|Service Unavailable|"
    r"Gateway Time-?out|rate limit|(?:read|connection|operation|request|job|action \S+|has) timed out|"
    r"timed out after \d+ (?:s|min)\b|i/o timeout|connection (?:reset|refused|closed|aborted)|could not resolve|"
    r"TLS handshake|lost communication|shutdown signal|maximum execution time|operation was canceled",
    re.IGNORECASE,
)
"""The network, or the machine: such a failure says nothing about the release, however often it comes.

A bare number or a test that waited in vain is none of it: "500 ms", "2 of 503 tests", "timed out waiting for".
"""
RUN_NUMBER = re.compile(r"\d{6,}")  # run and job ids, which differ between two runs that failed for the same reason
CAUSE_LIMIT = 600
MAX_IN_FLIGHT = 2  # releases at once: one in its tail, one at its front (cut, candidate, merge, tag)
PASSING = ("success", "neutral", "skipped")
PROBE_BRANCH = "release-probe/"
INTRO_ITEMS = 4
INTRO_LIMIT = 600
PAGE = 100
POLL = 20
COMPOSE_GRACE = 300  # seconds a successful compose run gets for its app release to become readable
COMMAND_TIMEOUT = 300  # seconds for one gh, git or curl call
RELEASE_ROWS = 300  # public releases to look at; a token with write rights gets every draft before the first of them
RELEASE_PAGES = 50
READ_RETRY_PAUSES = (5, 20, 60)  # seconds between tries of a GitHub read answered with a server error
SERVER_ERROR = re.compile(
    r"HTTP 50[0234]\b|Server Error|stream error|connection reset|unexpected EOF|TLS handshake timeout|i/o timeout",
    re.IGNORECASE,
)
READS = (["gh", "release", "view"], ["gh", "release", "download"])
"""What `run` may ask again: these only read. A download names `--clobber`, for part of it may lie there already."""
RUN_OUTPUT = "GITHUB_OUTPUT"
NO_RELEASE_IDENTITY = (
    "the repository secret RELEASE_TOKEN is missing: the release PR is opened and merged as the owner identity. Create "
    "a fine-grained token of the owner for helmut-hoffer-von-ankershoffen/heinzel with Contents, Pull requests and "
    "Actions read and write (and Actions read and write on heinzel-plugins, to dispatch compose), then "
    "`gh secret set RELEASE_TOKEN -R helmut-hoffer-von-ankershoffen/heinzel`"
)


class ChainError(RuntimeError):
    """A step refused: the text says why and what to do; nothing after it ran."""


class Wait(ChainError):  # noqa: N818 - a state, not a failure: the step is not done yet
    """The step is not done yet; poll again."""


def say(text: str) -> None:
    """One line of the run log."""
    print(text, flush=True)


def run(argv: list[str], *, env: dict[str, str] | None = None) -> str:
    """Run a command and return its stdout; one of `READS` is asked again after a server error.

    Raises:
        ChainError: The command failed; its stderr tail is in the message.
    """
    try:
        for pause in (*READ_RETRY_PAUSES, None) if argv[:3] in READS else (None,):
            done = subprocess.run(argv, capture_output=True, text=True, check=False, env=env, timeout=COMMAND_TIMEOUT)  # noqa: S603
            if not done.returncode or pause is None or not SERVER_ERROR.search(done.stderr):
                break
            time.sleep(pause)
    except subprocess.TimeoutExpired as exc:
        msg = f"{argv[0]} {argv[1] if len(argv) > 1 else ''} timed out after {COMMAND_TIMEOUT} s"
        raise ChainError(msg) from exc
    if done.returncode:
        tail = (done.stderr or done.stdout).strip()[-600:]
        msg = f"{argv[0]} {argv[1] if len(argv) > 1 else ''} failed ({done.returncode}): {tail}"
        raise ChainError(msg)
    return done.stdout


def gh_env(token: str | None = None) -> dict[str, str]:
    """The environment for a gh call, with an explicit token when the step acts as the release identity."""
    env = dict(os.environ)
    if token:
        env["GH_TOKEN"] = token
    return env


def get(path: str, *, repo: str = REPOSITORY) -> Any:  # noqa: ANN401 - GitHub JSON, validated by each caller
    """GET one REST path of `repo`; a 404 is None.

    Raises:
        ChainError: Any other failure.
    """
    for pause in (*READ_RETRY_PAUSES, None):
        try:
            done = subprocess.run(  # noqa: S603
                ["gh", "api", f"repos/{repo}/{path}"],  # noqa: S607
                capture_output=True,
                text=True,
                check=False,
                timeout=COMMAND_TIMEOUT,
            )
        except subprocess.TimeoutExpired as exc:
            msg = f"GitHub read {path} timed out after {COMMAND_TIMEOUT} s"
            raise ChainError(msg) from exc
        if not done.returncode or pause is None or not SERVER_ERROR.search(done.stderr):
            break
        time.sleep(pause)
    if done.returncode:
        if "HTTP 404" in done.stderr or "Not Found" in done.stderr:
            return None
        msg = f"GitHub read {path} failed: {done.stderr.strip()[-300:]}"
        raise ChainError(msg)
    return json.loads(done.stdout)


def tail_required(read: Callable[[str], Any], head: str) -> bool:
    """Read every current status context on the exact head; any state of the reserved context requires the tail.

    Raises:
        ChainError: The status inventory is incomplete, ambiguous or for another commit.
    """
    if not SHA.fullmatch(head):
        msg = "the defer-Latest status requires an exact candidate SHA"
        raise ChainError(msg)
    contexts: set[str] = set()
    count = None
    for page in range(1, 11):
        status = read(f"commits/{head}/status?per_page={PAGE}&page={page}")
        if not isinstance(status, dict) or status.get("sha") != head:
            break
        total, rows = status.get("total_count"), status.get("statuses")
        if type(total) is not int or total < 0 or not isinstance(rows, list):
            break
        count = total if count is None else count
        if total != count or len(rows) != min(PAGE, total - len(contexts)):
            break
        if not all(isinstance(row, dict) and isinstance(row.get("context"), str) and row["context"] for row in rows):
            break
        names = {row["context"].casefold() for row in rows}
        if len(names) != len(rows) or contexts & names:
            break
        contexts.update(names)
        if len(contexts) == count:
            return DEFER_LATEST_STATUS in contexts
    msg = f"incomplete or ambiguous defer-Latest status inventory for {head[:9]}"
    raise ChainError(msg)


def mark_tail(read: Callable[[str], Any], head: str) -> None:
    """Write and read back a restrictive marker through the chain's workflow token.

    Raises:
        ChainError: GitHub did not record or return the marker on this head.
    """
    if tail_required(read, head):
        return
    run(
        [
            "gh",
            "api",
            "--method",
            "POST",
            f"repos/{REPOSITORY}/statuses/{head}",
            "-f",
            f"context={DEFER_LATEST_STATUS}",
            "-f",
            "state=success",
            "-f",
            "description=Latest requires the release chain acceptance",
        ]
    )
    if not tail_required(read, head):
        msg = f"the defer-Latest status for {head[:9]} is not visible"
        raise ChainError(msg)


def is_rc(version: str) -> bool:
    """Whether `version` is a release candidate X.Y.ZrcN: a GitHub pre-release that is never Latest.

    Raises:
        ChainError: `version` is neither X.Y.Z nor X.Y.ZrcN (fail closed on any other suffix).
    """
    vkey(version)
    return not FINAL.fullmatch(version)


def is_candidate(read: Callable[[str], Any], version: str) -> bool:
    """Whether the published `version` is a candidate: every rc, and a plain number built on its release branch.

    `scripts/release_stage.py` decides. It is asked only for a public pre-release, which no final is, so a final and a
    release that is not public yet need no further reads.

    Raises:
        ChainError: `version` is malformed, or it is flagged as a pre-release and is no candidate.
    """
    if is_rc(version):
        return True
    release = release_of(read, version)
    if not release or release.get("prerelease") is not True:
        return False
    stages = load_script("release_stage")
    try:
        return bool(stages.from_github(read, f"v{version}") == stages.CANDIDATE)
    except stages.StageError as exc:
        raise ChainError(str(exc)) from exc


def vkey(version: str) -> tuple[int, int, int, int, int]:
    """Sort key of an exact version, in the order of PEP 440 (`packaging.version.Version`): X.Y.ZrcN < X.Y.Z.

    Raises:
        ChainError: `version` is not X.Y.Z or X.Y.ZrcN.
    """
    match = VERSION.fullmatch(version)
    if not match:
        msg = f"{version!r} is no exact version X.Y.Z or X.Y.ZrcN"
        raise ChainError(msg)
    final = match[4] is None
    return int(match[1]), int(match[2]), int(match[3]), int(final), 0 if final else int(match[4])


def bump_kind(current: str, wanted: str) -> str:
    """The release.sh argument that takes the final `current` to `wanted`: `wanted` itself, the exact version.

    `wanted` is the next patch, minor or major, or a release candidate of one. release.sh takes the exact version also
    while main reads a release candidate, where a relative bump would skip its final.

    Raises:
        ChainError: `current` is not final, or `wanted` is not (a release candidate of) the next patch, minor or major.
    """
    if not FINAL.fullmatch(current):
        msg = f"{current!r} is no final version X.Y.Z to count the next release from"
        raise ChainError(msg)
    major, minor, patch, _, _ = vkey(current)
    vkey(wanted)
    if wanted.partition("rc")[0] not in {f"{major}.{minor}.{patch + 1}", f"{major}.{minor + 1}.0", f"{major + 1}.0.0"}:
        msg = f"{wanted} is not the next patch, minor or major after {current}"
        raise ChainError(msg)
    return wanted


# ------------------------------------------------------------------------------------------------ reading GitHub


def is_build(release: dict[str, Any]) -> bool:
    """Whether it is a build X.Y.Z.devN of Dev."""
    return BUILD.fullmatch(str(release.get("tag_name")).removeprefix("v")) is not None


def release_rows(read: Callable[[str], Any], counts: Callable[[dict[str, Any]], bool]) -> list[dict[str, Any]]:
    """The releases as GitHub lists them, until RELEASE_ROWS public ones that count were seen, or all of them.

    To a token with write rights GitHub lists all drafts first, and superseded candidates are drafts
    (`release_page.py`): a fixed number of pages would one day hold nothing else.

    Raises:
        ChainError: The listing is unreadable, or longer than RELEASE_PAGES.
    """
    found: list[dict[str, Any]] = []
    for page in range(1, RELEASE_PAGES + 1):
        rows = read(f"releases?per_page={PAGE}" + (f"&page={page}" if page > 1 else ""))
        if not isinstance(rows, list):
            msg = "cannot read the Core releases"
            raise ChainError(msg)
        found += rows
        if len(rows) < PAGE or sum(row.get("draft") is False and counts(row) for row in found) >= RELEASE_ROWS:
            return found
    msg = f"the Core releases are not read to their end in {RELEASE_PAGES} pages"
    raise ChainError(msg)


def releases(read: Callable[[str], Any]) -> list[dict[str, Any]]:
    """The newest Core releases, without the builds X.Y.Z.devN: dozens of them may lie above the last release."""
    return [row for row in release_rows(read, lambda row: not is_build(row)) if not is_build(row)]


def final_releases(read: Callable[[str], Any]) -> list[dict[str, Any]]:
    """The published final vX.Y.Z releases, newest first."""
    finals = [
        r
        for r in releases(read)
        if r.get("draft") is False
        and r.get("prerelease") is False
        and isinstance(r.get("tag_name"), str)
        and r["tag_name"].startswith("v")
        and FINAL.fullmatch(r["tag_name"][1:])
    ]
    return sorted(finals, key=lambda r: vkey(r["tag_name"][1:]), reverse=True)


def newest_final(read: Callable[[str], Any]) -> str:
    """The newest published final vX.Y.Z, without its v.

    Raises:
        ChainError: There is none.
    """
    finals = final_releases(read)
    if not finals:
        msg = "no published final Core release"
        raise ChainError(msg)
    return str(finals[0]["tag_name"])[1:]


def release_of(read: Callable[[str], Any], version: str) -> dict[str, Any] | None:
    """The published (non-draft) GitHub release vX.Y.Z, else None."""
    release = read(f"releases/tags/v{version}")
    if not isinstance(release, dict) or release.get("tag_name") != f"v{version}" or release.get("draft") is not False:
        return None
    return release


def asset_digest(release: dict[str, Any], name: str) -> str | None:
    """The provider sha256 of the one asset `name`, else None."""
    assets = [a for a in release.get("assets", []) if a.get("name") == name]
    if len(assets) != 1:
        return None
    digest = assets[0].get("digest", "")
    return (
        digest[7:]
        if isinstance(digest, str) and digest.startswith("sha256:") and DIGEST.fullmatch(digest[7:])
        else None
    )


def has_marker(release: dict[str, Any] | None) -> bool:
    """Whether the release carries its acceptance marker (the release is terminal)."""
    return bool(release) and any(a.get("name") == MARKER for a in release.get("assets", []))  # type: ignore[union-attr]


def _is_release_pr(pr: dict[str, Any]) -> bool:
    head = pr.get("head", {})
    ref = head.get("ref", "")
    version = ref.removeprefix("release/v")
    return (
        ref.startswith("release/v")
        and VERSION.fullmatch(version) is not None
        and (head.get("repo") or {}).get("full_name") == REPOSITORY
        and pr.get("title") == f"chore(release): v{version}"
    )


def open_release_prs(read: Callable[[str], Any]) -> list[dict[str, Any]]:
    """Open, same-repository release PRs (head release/vX.Y.Z, title chore(release): vX.Y.Z)."""
    return [pr for pr in open_prs(read) if _is_release_pr(pr)]


def open_prs(read: Callable[[str], Any]) -> list[dict[str, Any]]:
    """Every open PR against main.

    Raises:
        ChainError: The listing is unreadable or too long to read whole.
    """
    found: list[dict[str, Any]] = []
    for page in range(1, 11):
        rows = read(f"pulls?state=open&base=main&per_page={PAGE}&page={page}")
        if not isinstance(rows, list):
            msg = "cannot read the open pull requests"
            raise ChainError(msg)
        found += rows
        if len(rows) < PAGE:
            return found
    msg = "more than 1000 open pull requests; the freeze cannot cover them"
    raise ChainError(msg)


def ci_runs(read: Callable[[str], Any], sha: str) -> list[dict[str, Any]]:
    """Every CI run of commit `sha`.

    Raises:
        ChainError: The listing is unreadable.
    """
    data = read(f"actions/workflows/{CI}/runs?head_sha={sha}&per_page={PAGE}")
    if not isinstance(data, dict) or not isinstance(data.get("workflow_runs"), list):
        msg = f"cannot read the CI runs of {sha[:9]}"
        raise ChainError(msg)
    return data["workflow_runs"]


@dataclass(frozen=True, slots=True)
class MainCIProof:
    """Exact source and both successful original main runs."""

    head: str
    linux_run: int
    macos_run: int

    def __str__(self) -> str:
        """Name both runs and their shared source in the release plan."""
        return f"Linux push {self.linux_run} and macOS dispatch {self.macos_run} on {self.head}, first attempts"


def main_run(rows: list[dict[str, Any]], tip: str, event: str) -> int:
    """Select one original lane run from the canonical workflow listing.

    Raises:
        Wait: The lane is missing or running.
        ChainError: The lane is ambiguous, invalid or failed.
    """
    lane = "Linux push" if event == "push" else "macOS dispatch"
    matches = [row for row in rows if row.get("event") == event]
    if event == "workflow_dispatch":
        matches = [row for row in matches if row.get("display_title") == f"CI macOS main {tip}"]
    if not matches:
        msg = f"main tip {tip[:9]} has no {lane} yet"
        raise Wait(msg)
    if len(matches) != 1:
        msg = f"main tip {tip[:9]} has ambiguous {lane} runs"
        raise ChainError(msg)
    row = matches[0]
    run_id = row.get("id")
    if (
        type(run_id) is not int
        or run_id <= 0
        or row.get("head_sha") != tip
        or row.get("head_branch") != "main"
        or row.get("path") != ".github/workflows/ci.yml"
        or any(
            not isinstance(row.get(key), dict) or row[key].get("full_name") != REPOSITORY
            for key in ("repository", "head_repository")
        )
        or type(row.get("run_attempt")) is not int
        or row["run_attempt"] != 1
    ):
        msg = f"main tip {tip[:9]}: invalid original {lane} identity"
        raise ChainError(msg)
    if row.get("status") in {"queued", "requested", "waiting", "pending", "in_progress"}:
        msg = f"main tip {tip[:9]}: {lane} {run_id} is {row['status']}"
        raise Wait(msg)
    if row.get("status") != "completed" or row.get("conclusion") != "success":
        msg = f"main tip {tip[:9]}: {lane} {run_id} ended {row.get('conclusion')}; fix main first"
        raise ChainError(msg)
    return run_id


def main_workload(candidate: Any, runner: str) -> dict[str, tuple[str, ...]]:  # noqa: ANN401 - reviewed dynamic module
    """Require the main workload, including executed test steps from the reviewed CI layout."""
    # Admission, path selection and the two plugin plans produce inputs for other jobs.
    # They must execute their selectors, but only the test/build jobs witness substantive workload.
    required = {
        "Main batch admission": ("Resolve the aggregate base and any explicit batch delegation",),
        "Changed paths": (
            "Select the lane, Linux for a push to main and macOS for its coalesced dispatch",
            "Recognize the canonical open release candidate",
            "Run the complete CI workload without an external admission plan",
            "Heinzel Notifier is built always, except on a pull request that leaves its sources alone",
        ),
        "Secret scan": ("Scan the history for credentials (gitleaks pinned in scripts/tools.toml, checksum verified)",),
        "Quarantine registry": ("Run make quarantine-check",),
        "Build": (
            "Run make build",
            "Check the wheel ships the changelog",
            "Check the wheel ships the attributions",
            "Check the wheel ships the web app",
        ),
        "CI OK": (
            "Fail if any required job failed, naming each with its verdict",
            "Require the complete direct CI workload",
        ),
    }
    if runner == "macos-latest":
        required["Build"] += ("Unpack Heinzel Notifier into the package", "Check the wheel ships Heinzel Notifier")
        required[candidate.MAC_UNITS] = (
            "Unit tests, first quarter (4 workers, stop at the first failure)",
            "Integration tests, sessions 2, 4 and 6 (4 workers, stop at the first failure)",
        )
        required[candidate.MAC_UNITS_SECOND] = tuple(
            f"Unit tests, {part} quarter (4 workers, stop at the first failure)"
            for part in ("second", "third", "fourth")
        )
        required["macOS tests"] = (
            "Integration tests, sessions 1, 3, 5 and 7 (4 workers, stop at the first failure)",
            "Build Heinzel Notifier for the real-launch tests",
            "Tests that only exercise macOS behaviour (marker macos_specific)",
        )
        required["macOS web end-to-end"] = tuple(f"Run make test-e2e SUITE=web-{n}" for n in (1, 3, 5, 6, 8))
        required[candidate.MAC_SUPERVISED] = (
            "Run make test-e2e SUITE=supervised",
            "Run make test-e2e SUITE=web-2",
            "Run make test-e2e SUITE=web-4",
            "Run make test-e2e SUITE=web-7",
            "Run make test-e2e SUITE=web-9",
        )
        required[candidate.MAC_APPS] = (
            "Run make test-e2e SUITE=cli",
            "Build Heinzel Notifier",
            "Real launches leave no process behind (ADR 0043)",
            "Pack the app, keeping its executable bit and signature",
            "Run Apple fixtures without skips",
            "Compile the unsigned Swift Mac Release target",
            "Compile the unsigned Swift iOS Release target",
        )
    else:
        required[f"make setup ({runner})"] = ("Run make setup", "Run make doctor")
        required.update(
            (name, ("Unit and integration tests (unit first, 4 workers, stop at the first failure)",))
            for name in candidate.expected_jobs("workflow_dispatch")
            if name.startswith(f"Test ({runner},")
        )
        required.update(
            (name, (f"Run make test-e2e SUITE={name.split()[1]}",))
            for name in candidate.expected_jobs("workflow_dispatch")
            if name.startswith("End-to-end ") and name.endswith(f"({runner})")
        )
        required[f"Electron ({runner})"] = (
            "Build and verify unsigned native package",
            "Linux Electron native window smoke test",
        )
        required[f"make setup ({runner})"] += (
            "Every pinned tool, for every platform, still downloads and matches its checksum",
        )
        required["make setup (ubuntu-24.04-arm)"] = ("Run make setup", "Run make doctor")
        required["Dependency audit"] = ("Run make audit",)
        required["Lint, contracts and types"] = (
            "Require the confidential terms",
            "Run make lint",
            "Run make managed-backend-setup",
            "Run make managed-backend-check",
            "Run make typecheck",
        )
        required.update(
            (name, (f"Run make test-web WEB_PART={name.split('(')[1][:-1]}",)) for name in candidate.WEB_TESTS
        )
        required["Plugin SDK candidate"] = ("Build core artifacts for isolated consumer checks",)
        required["Upgrade in place (published to candidate, Linux)"] = (
            "The published release updates in place to this wheel",
        )
        required["Optional source plugins"] = (
            'Run make --no-print-directory -C .plugin-tooling plan BASE="$BASE" CONTRACT="$CONTRACT" > plan.json',
        )
        required["Performance tests"] = ("Run make test-perf",)
        required["Plugin template"] = ("Run make template-test AUDIT=1",)
        required["Public contract consumers"] = (
            'Run make plan CONTRACT=core:plugin-api@1 CORE="$(realpath candidate/*.whl)" > plan.json',
        )
        required["Plugins in the browser"] = ("Test the standard app's plugins in the browser against this core",)
        required.update(
            dict.fromkeys(
                (f"Consumer (heinzel-{name})" for name in candidate.CONSUMERS),
                ("Test one consumer against the built public contract",),
            )
        )
        required.update(
            (f"Coverage tests ({part})", ("Run make test-cover", "Upload this part's coverage data"))
            for part in candidate.COVERAGE_PARTS
        )
        required["Coverage"] = (
            "Run make coverage-combine",
            "Require every measured part to have passed",
            "Enforce coverage and record the measured total",
        )
        required["Dispatch the coalesced macOS main run"] = (
            "Queue lane macos on main in group ci-main-macos (it replaces an older pending run)",
        )
    return required


def verify_main_jobs(read: Callable[[str], Any], tip: str, run_id: int, runner: str) -> None:
    """Check first-attempt completeness, exact binding and successful required workload.

    Raises:
        ChainError: The job inventory is incomplete, unbound or did not execute successfully.
    """
    candidate = load_candidate_module()
    try:
        jobs = candidate.job_inventory(read, run_id)
        required = main_workload(candidate, runner)
        for job in jobs:
            candidate.require(
                type(job.get("run_id")) is int
                and job["run_id"] == run_id
                and type(job.get("run_attempt")) is int
                and job["run_attempt"] == 1
                and job.get("head_sha") == tip
                and job.get("status") == "completed"
                and isinstance(job.get("name"), str),
                "unbound or incomplete main job",
            )
        candidate.require(
            any(job["name"] == candidate.QUARANTINE_REGISTRY for job in jobs), "missing quarantine registry"
        )
        regular_jobs = candidate.quarantine_lane(jobs, run_id, tip)
        candidate.require(
            all(job.get("conclusion") in ("success", "skipped") for job in regular_jobs),
            "main job ended without success or an expected skip",
        )
        if runner == "ubuntu-24.04":
            # The plan may yield no source plugins. The aggregate enforces the selected matrix's result.
            source_jobs = [job for job in jobs if job["name"].startswith("Source plugin (")]
            idle = "Source plugin (${{ matrix.name }})"
            if len(source_jobs) == 1 and source_jobs[0]["name"] == idle:
                candidate.require(
                    source_jobs[0].get("conclusion") == "skipped", "unexpected source plugin placeholder result"
                )
            else:
                candidate.require(
                    source_jobs
                    and all(
                        job["name"] != idle and re.fullmatch(r"Source plugin \([^)]+\)", job["name"])
                        for job in source_jobs
                    ),
                    "missing or ambiguous source plugin selection",
                )
                required.update(
                    dict.fromkeys(
                        (job["name"] for job in source_jobs),
                        ("Check, audit, build and accept only this plugin",),
                    )
                )
        for name, steps in required.items():
            matches = [job for job in jobs if job["name"] == name]
            candidate.require(len(matches) == 1, f"missing or ambiguous main job: {name}")
            job = matches[0]
            candidate.require(
                job.get("conclusion") == "success"
                and type(job.get("runner_id")) is int
                and job["runner_id"] > 0
                and isinstance(job.get("steps"), list)
                and job["steps"]
                and all(isinstance(step, dict) for step in job["steps"]),
                f"main job did not execute successfully: {name}",
            )
            for step_name in steps:
                found = [step for step in job["steps"] if step.get("name") == step_name]
                candidate.require(
                    len(found) == 1
                    and found[0].get("status") == "completed"
                    and found[0].get("conclusion") == "success",
                    f"main workload step did not pass: {name} / {step_name}",
                )
    except candidate.CandidateError as exc:
        msg = f"main run {run_id} ({runner}): {exc}"
        raise ChainError(msg) from exc


def main_gate(read: Callable[[str], Any], tip: str) -> MainCIProof:
    """Require both original full main lanes on the exact cut SHA.

    A release merge's macOS lane skips its suites when the release candidate tested the same tree; that proof is then
    read again here (release_candidate.tested_merge), never taken from the lane's green result.

    Raises:
        ChainError: The run listing or its evidence is invalid.
    """
    data = read(f"actions/workflows/{CI}/runs?head_sha={tip}&per_page={PAGE}")
    if (
        not SHA.fullmatch(tip)
        or not isinstance(data, dict)
        or type(data.get("total_count")) is not int
        or not isinstance(data.get("workflow_runs"), list)
        or len(data["workflow_runs"]) != data["total_count"]
        or not all(isinstance(row, dict) and row.get("head_sha") == tip for row in data["workflow_runs"])
    ):
        msg = f"main tip {tip[:9]}: incomplete or inconsistent CI run listing"
        raise ChainError(msg)
    rows = data["workflow_runs"]
    linux = main_run(rows, tip, "push")
    macos = main_run(rows, tip, "workflow_dispatch")
    if linux == macos:
        msg = "main lanes share a run ID"
        raise ChainError(msg)
    verify_main_jobs(read, tip, linux, "ubuntu-24.04")
    try:
        verify_main_jobs(read, tip, macos, "macos-latest")
    except ChainError as refused:
        try:
            load_candidate_module().tested_merge(read, download_artifact, tip)
        except Exception as exc:
            msg = f"{refused}; no candidate stands in for the macOS lane: {exc}"
            raise ChainError(msg) from exc
    return MainCIProof(tip, linux, macos)


def compare_commits(read: Callable[[str], Any], base: str, head: str) -> list[dict[str, Any]]:
    """The commits from `base` (a tag) to `head`, oldest first.

    Raises:
        ChainError: The comparison is unreadable or longer than one page of 250.
    """
    data = read(f"compare/{base}...{head}?per_page=250")
    if not isinstance(data, dict) or not isinstance(data.get("commits"), list):
        msg = f"cannot compare {base} with {head[:9]}"
        raise ChainError(msg)
    if data.get("total_commits", 0) > len(data["commits"]):
        msg = f"more than {len(data['commits'])} commits since {base}; cut by hand"
        raise ChainError(msg)
    return data["commits"]


def commit_subjects(message: str) -> list[str]:
    """A commit's subject, or for a combine or integration squash commit its members' subjects (wrapped joined)."""
    members: list[str] = []
    current = None
    for raw in message.splitlines()[1:]:
        line = raw.strip()
        if match := COMBINES.match(line) or INTEGRATES.match(line):
            current = len(members)
            members.append(match["subject"])
        elif current is not None and line and not line.startswith(("Combines", "<!--", "- ", "* ")):
            members[current] += " " + line
        else:
            current = None
    return members or message.splitlines()[:1]


def intro_from(subjects: list[str]) -> str:
    """The first user-facing changes in the order given, plus how many more there are."""
    ranked = [s for s in subjects if USER_FACING.match(s)]
    items = [re.sub(r"\s*\(#\d+\)$", "", USER_FACING.sub("", s)) for s in ranked[:INTRO_ITEMS]]
    items = [i[:1].upper() + i[1:] for i in items]
    if not items:
        return "Reliability and maintenance fixes."
    more = len(ranked) - len(items)
    text = "; ".join(items) + (f"; and {more} more" if more else "")
    return (text[: INTRO_LIMIT - 3] + "...") if len(text) > INTRO_LIMIT else text + "."


# ------------------------------------------------------------------------------------------------ plan


def step_plan(version: str, phase: str, reason: str, **extra: str) -> dict[str, str]:
    """One plan result; the fields a phase does not use are empty."""
    empty = dict.fromkeys(("pr", "bump", "base", "intro", "previous"), "")
    return {"version": version, "phase": phase, "reason": reason} | empty | extra


def final_below(read: Callable[[str], Any], version: str) -> str:
    """The newest published final release older than `version`: the previous release of a pinned (re)plan.

    Raises:
        ChainError: There is none.
    """
    tags = [
        r["tag_name"][1:]
        for r in releases(read)
        if r.get("draft") is False
        and r.get("prerelease") is False
        and isinstance(r.get("tag_name"), str)
        and r["tag_name"].startswith("v")
        and FINAL.fullmatch(r["tag_name"][1:])
        and vkey(r["tag_name"][1:]) < vkey(version)
    ]
    if not tags:
        msg = f"no published final Core release before {version}"
        raise ChainError(msg)
    return max(tags, key=vkey)


def on_main(read: Callable[[str], Any], sha: str) -> None:
    """`sha` is a commit of main (main's tip or behind it).

    Raises:
        ChainError: It is not a full SHA, or main does not contain it.
    """
    if not SHA.fullmatch(sha):
        msg = f"{sha!r} is not a full commit SHA"
        raise ChainError(msg)
    data = read(f"compare/{sha}...main")
    if not isinstance(data, dict) or data.get("status") not in ("ahead", "identical"):
        msg = f"{sha[:9]} is not a commit of main"
        raise ChainError(msg)


def in_tail(read: Callable[[str], Any]) -> list[str]:
    """Published final releases without their acceptance marker, newer than the newest terminal one, oldest first.

    These are in their tail (PyPI, compose, acceptance, verdict, Latest), or their tail run stopped.
    """
    finals = [
        r
        for r in releases(read)
        if r.get("draft") is False
        and r.get("prerelease") is False
        and isinstance(r.get("tag_name"), str)
        and r["tag_name"].startswith("v")
        and FINAL.fullmatch(r["tag_name"][1:])
    ]
    terminal = [vkey(r["tag_name"][1:]) for r in finals if has_marker(r)]
    floor = max(terminal) if terminal else (-1, -1, -1, -1, -1)
    return sorted(
        (r["tag_name"][1:] for r in finals if not has_marker(r) and vkey(r["tag_name"][1:]) > floor), key=vkey
    )


def tail_running(read: Callable[[str], Any], version: str) -> bool:
    """Whether a run of the tail workflow for `version` is queued or running (its run-name names the version).

    Raises:
        ChainError: The listing is unreadable.
    """
    data = read(f"actions/workflows/{TAIL}/runs?per_page={PAGE}")
    if data is None:  # the workflow is not on the default branch yet: no run of it exists
        return False
    if not isinstance(data, dict) or not isinstance(data.get("workflow_runs"), list):
        msg = "cannot read the release tail runs"
        raise ChainError(msg)
    return any(
        r.get("status") != "completed" and str(r.get("display_title", "")).startswith(f"Release tail v{version}")
        for r in data["workflow_runs"]
    )


def tail_run_inventory(read: Callable[[str], Any]) -> list[dict[str, Any]]:
    """Every run of the tail workflow, all pages, with a consistent count and unique, well-formed rows.

    Raises:
        ChainError: The inventory is incomplete, unreadable or inconsistent.
    """
    seen: dict[int, dict[str, Any]] = {}
    count = None
    for page in range(1, 11):
        data = read(f"actions/workflows/{TAIL}/runs?per_page={PAGE}&page={page}")
        if not isinstance(data, dict):
            break
        total, rows = data.get("total_count"), data.get("workflow_runs")
        if type(total) is not int or total < 0 or not isinstance(rows, list):
            break
        count = total if count is None else count
        if total != count or len(rows) != min(PAGE, total - len(seen)):
            break
        if not all(
            isinstance(row, dict)
            and type(row.get("id")) is int
            and row["id"] > 0
            and isinstance(row.get("display_title"), str)
            and row["display_title"]
            and isinstance(row.get("status"), str)
            and row["status"]
            for row in rows
        ):
            break
        runs = {row["id"]: row for row in rows}
        if len(runs) != len(rows) or seen.keys() & runs.keys():
            break
        seen.update(runs)
        if len(seen) == count:
            return list(seen.values())
    msg = "incomplete or ambiguous release tail run inventory"
    raise ChainError(msg)


def recovery_tail_running(read: Callable[[str], Any], version: str, origin: int) -> bool:
    """Check the complete tail inventory before dispatching a recovery for an exact version.

    Raises:
        ChainError: The inventory is incomplete, unreadable or inconsistent.
    """
    title = f"Release tail v{version}"
    msg = f"incomplete or ambiguous release tail run inventory for v{version}"
    try:
        seen = {row["id"]: (row["display_title"], row["status"]) for row in tail_run_inventory(read)}
    except ChainError as exc:
        raise ChainError(msg) from exc
    if seen.get(origin) != (title, "completed"):
        raise ChainError(msg)
    return any(name == title and status != "completed" for name, status in seen.values())


def job_errors(read: Callable[[str], Any], job: dict[str, Any]) -> str:
    """What the error annotations of a failed job say, the one part of its log any token may read; "" when nothing."""
    try:
        notes = read(f"check-runs/{job.get('id')}/annotations?per_page={PAGE}")
    except ChainError:
        return ""
    told = [
        " ".join(str(note.get("message") or "").split())
        for note in (notes if isinstance(notes, list) else [])
        if isinstance(note, dict) and note.get("annotation_level") == "failure"
    ]
    return "; ".join(text for text in told if text and not EXIT_NOTE.fullmatch(text))[:CAUSE_LIMIT]


def tail_failure(read: Callable[[str], Any], run_id: int) -> str:
    """Where and why one tail run failed: each failed job, its failed steps and its reason.

    "" when a job names no reason, or one of the network or the machine: another tail may well pass then.
    """
    data = read(f"actions/runs/{run_id}/jobs?filter=latest&per_page={PAGE}")
    found = []
    for job in (data.get("jobs") if isinstance(data, dict) else None) or []:
        if job.get("conclusion") not in {"failure", "timed_out"} or job.get("name") == AGAIN_JOB:
            continue
        errors = job_errors(read, job)
        if not errors or NO_CAUSE in errors or TRANSIENT.search(errors):
            return ""
        steps = [str(s.get("name")) for s in job.get("steps") or [] if s.get("conclusion") == "failure"]
        found.append(f"{job.get('name')}: {', '.join(steps)}: {RUN_NUMBER.sub('N', errors)}")
    return "; ".join(sorted(found))


def same_failure(read: Callable[[str], Any], one: int, other: int) -> str:
    """The failure two tail runs share, step and reason; "" when they differ or a reason is not known."""
    failure = tail_failure(read, one)
    return failure if failure and failure == tail_failure(read, other) else ""


def repeated_failure(read: Callable[[str], Any], version: str, current: int) -> str:
    """The failure the tail run `current` shares with the run of `version` before it; "" also when it cannot be read."""
    try:
        data = read(f"actions/workflows/{TAIL}/runs?per_page={PAGE}")
        rows = data.get("workflow_runs") if isinstance(data, dict) else None
        before = [r for r in rows or [] if r.get("display_title") == f"Release tail v{version}" and r["id"] < current]
        last = max(before, key=lambda row: row["id"], default=None)
        if last is None or last.get("conclusion") != "failure":
            return ""
        return same_failure(read, current, last["id"])
    except ChainError as exc:
        say(f"note: cannot compare this failure with the tail before it: {exc}")
        return ""


def failed_out(read: Callable[[str], Any], rows: list[dict[str, Any]], version: str) -> bool:
    """Whether the tail of `version` ran out without a verdict, so it can never reach one.

    At least ABSORB_AFTER runs, or fewer when the last two failed for the same reason (`tail-retry` stops there); every
    one a completed, failed first attempt dispatched on main of this repository; none queued, running, cancelled, rerun
    or green.
    """
    title = f"Release tail v{version}"
    mine = sorted((row for row in rows if row.get("display_title") == title), key=lambda row: row["id"])
    if len(mine) < ABSORB_AFTER and not (len(mine) > 1 and same_failure(read, mine[-1]["id"], mine[-2]["id"])):
        return False
    return all(
        row.get("status") == "completed"
        and row.get("conclusion") == "failure"
        and row.get("run_attempt") == 1
        and row.get("event") == "workflow_dispatch"
        and row.get("head_branch") == "main"
        and row.get("path") == f".github/workflows/{TAIL}"
        and all((row.get(key) or {}).get("full_name") == REPOSITORY for key in ("repository", "head_repository"))
        for row in mine
    )


def absorbed(read: Callable[[str], Any], older: list[str], version: str) -> set[str]:
    """The older releases whose tail failed out, so the newer published final `version` goes ahead without them.

    An absorbed release keeps no marker: it is never accepted, never Latest, and the updater never offers it. Any
    read error, incomplete inventory or doubt absorbs nothing, so the newer tail keeps waiting.
    """
    try:
        asking = release_of(read, version)
        if not asking or asking.get("prerelease") is not False:
            return set()
        rows = tail_run_inventory(read)
        return {v for v in older if vkey(v) < vkey(version) and failed_out(read, rows, v)}
    except ChainError:
        return set()


def in_flight(read: Callable[[str], Any], requested: str, current: str) -> dict[str, str] | None:
    """The release whose front is under way (an open release PR), or one in its tail with no tail run, else None.

    A release whose tail is running is not in the way: the next release may be cut and run its candidate meanwhile
    (pipelining, at most two in flight); it waits only at its own verdict for the older one to be terminal.

    Raises:
        ChainError: More than one release PR is open, or `requested` is another version than the one in flight.
    """
    prs = open_release_prs(read)
    if len(prs) > 1:
        msg = "more than one open release PR: " + ", ".join(f"#{p['number']}" for p in prs) + "; close all but one"
        raise ChainError(msg)
    found = None
    if prs:
        number = str(prs[0]["number"])
        version = prs[0]["head"]["ref"].removeprefix("release/v")
        found = step_plan(version, "candidate", f"resume: release PR #{number} is open", pr=number)
    else:
        for version in in_tail(read):
            if vkey(version) <= vkey(current) and not tail_running(read, version):
                found = step_plan(version, "tail", f"resume: v{version} is published and no tail run of it is running")
                break
    if found and requested and requested != found["version"]:
        msg = f"v{found['version']} is in flight ({found['reason']}); finish it before {requested}"
        raise ChainError(msg)
    return found


def marked_tail_plan(read: Callable[[str], Any], version: str, current: str) -> dict[str, str]:
    """Plan a fresh tail only for an explicitly requested, accepted release ahead of Latest.

    Raises:
        ChainError: Latest or acceptance is unproved, or another release operation conflicts.
    """
    latest = latest_final_version(read)
    if vkey(latest) >= vkey(version):
        return step_plan(version, "done", f"v{latest} is already Latest; v{version} needs no promotion")
    if in_flight(read, version, current) or len(in_tail(read)) >= MAX_IN_FLIGHT:
        msg = f"another release operation is in flight; cannot resume promotion of v{version}"
        raise ChainError(msg)
    origin = resume_marker(read, version, snapshot(read, get_app, version, fetch))
    latest = latest_final_version(read)
    if vkey(latest) >= vkey(version):
        return step_plan(version, "done", f"v{latest} became Latest; v{version} needs no promotion")
    if recovery_tail_running(read, version, origin):
        msg = f"the release tail of v{version} is already queued or running"
        raise ChainError(msg)
    return step_plan(version, "tail", f"resume: v{version} is accepted; run fresh acceptance before marking it Latest")


def latest_final_version(read: Callable[[str], Any]) -> str:
    """Read the exact final tag currently designated Latest.

    Raises:
        ChainError: The designated tag is missing or not a final version.
    """
    latest = read("releases/latest")
    tag = latest.get("tag_name") if isinstance(latest, dict) else None
    if not isinstance(tag, str) or not tag.startswith("v") or not FINAL.fullmatch(tag[1:]):
        msg = "the current Latest release is unverified"
        raise ChainError(msg)
    return tag[1:]


def check_unpublished_merge(read: Callable[[str], Any], commits: list[dict[str, Any]], current: str) -> None:
    """Refuse a new cut while main contains an unresolved unpublished release merge.

    Raises:
        ChainError: The release is awaiting publication, or its source cannot be proved uniquely.
    """
    candidates = []
    for commit in commits:
        subject = str(commit.get("commit", {}).get("message", "")).partition("\n")[0]
        match = re.fullmatch(r"chore\(release\): v([0-9a-z.]+)(?: \(#([1-9][0-9]*)\))?", subject)
        if (
            match
            and VERSION.fullmatch(match[1])
            and vkey(match[1]) > vkey(current)
            # A published release candidate is done; the final after it is the next cut.
            and (FINAL.fullmatch(match[1]) or release_of(read, match[1]) is None)
        ):
            candidates.append((match[1], match[2], str(commit.get("sha", ""))))
    if not candidates:
        return
    if len(candidates) != 1 or not candidates[0][1]:
        msg = "ambiguous unpublished release history on main; reconcile it before cutting"
        raise ChainError(msg)

    version, number, sha = candidates[0]
    pr = pr_of(read, int(number), version)
    base = pr.get("base", {})
    if base.get("ref") != "main" or base.get("repo", {}).get("full_name") != REPOSITORY:
        msg = f"release PR #{number} does not target this repository's main"
        raise ChainError(msg)
    if not pr.get("merged") or pr.get("merge_commit_sha") != sha:
        msg = f"release PR #{number} does not match the unpublished merge on main"
        raise ChainError(msg)
    on_main(read, sha)
    verify_pr_content(read, pr, version)
    head = pr["head"]["sha"]
    tree = (read(f"commits/{head}") or {}).get("commit", {}).get("tree", {}).get("sha", "")
    if not SHA.fullmatch(str(tree)):
        msg = f"release PR #{number} has no verifiable source tree"
        raise ChainError(msg)
    verified_merge(read, int(number), pr, candidate_base(read, head), tree)
    msg = (
        f"v{version} already merged as {sha} (PR #{number}) and publication is pending; "
        "recover publication for that exact commit before cutting"
    )
    raise ChainError(msg)


def plan(  # noqa: PLR0913 - the plan's inputs, all keyword-only beyond the version
    read: Callable[[str], Any],
    requested: str,
    *,
    auto: bool,
    tip: str,
    pinned: bool = False,
    gate: bool = True,
) -> dict[str, str]:
    """What this run does: resume the release in flight, or cut `requested` (or the next patch) from `tip`.

    `pinned` (dry runs only) plans the cut of `requested` from the given main commit `tip` as the local driver did,
    whatever is in flight now: the previous release is the newest final one before `requested`. `gate=False` leaves
    main's CI gate to the caller (a dry run reports it instead of waiting for it).

    Returns:
        version, phase (cut, candidate, tail, done, idle), pr, bump, base, intro, previous and a reason line.

    Raises:
        ChainError: A cut is refused, or `requested` conflicts with the release in flight.
    """
    if requested:
        vkey(requested)
    if pinned:
        if not requested:
            msg = "a plan pinned to a cut SHA needs the version"
            raise ChainError(msg)
        on_main(read, tip)
        current = final_below(read, requested)
    else:
        current = newest_final(read)
        if requested and vkey(requested) <= vkey(current) and has_marker(release_of(read, requested)):
            return marked_tail_plan(read, requested, current)
        if found := in_flight(read, requested, current):
            return found
    if requested and vkey(requested) <= vkey(current):
        msg = f"{requested} is not newer than the latest release {current}"
        raise ChainError(msg)
    tails = [v for v in in_tail(read) if vkey(v) < vkey(requested or "999999.0.0")]
    if len(tails) >= MAX_IN_FLIGHT:
        msg = f"{len(tails)} releases are in their tail ({', '.join(tails)}); at most {MAX_IN_FLIGHT} in flight"
        raise ChainError(msg)
    major, minor, patch, _, _ = vkey(current)
    version = requested or f"{major}.{minor}.{patch + 1}"
    commits = compare_commits(read, f"v{current}", tip)
    if not pinned:
        check_unpublished_merge(read, commits, current)
    bump = bump_kind(current, version)
    subjects = [s for c in commits for s in commit_subjects(c.get("commit", {}).get("message", ""))]
    releasable = [s for s in subjects if not NOT_RELEASABLE.match(s)]
    if not commits or (auto and not releasable):
        return step_plan("", "idle", f"nothing releasable on main since v{current} ({len(commits)} commits)")
    proven = f"; proven by {main_gate(read, tip)}" if gate else ""
    behind = f"; pipelined behind v{tails[0]} in its tail" if tails else ""
    reason = f"cut v{version} from {tip[:9]}: {len(releasable)} releasable of {len(commits)} commits{proven}{behind}"
    return step_plan(version, "cut", reason, bump=bump, base=tip, intro=intro_from(releasable), previous=current)


def dry_plan(read: Callable[[str], Any], requested: str, *, tip: str, pinned: bool) -> tuple[dict[str, str], list[str]]:
    """The plan a real run would make, and main's CI gate as a report line: it neither waits nor fails on the gate.

    A refusal becomes the phase `refused`, so nothing after the plan runs. Returns the plan and the report lines.
    """
    try:
        result = plan(read, requested, auto=False, tip=tip, pinned=pinned, gate=False)
    except ChainError as exc:
        return step_plan(requested, "refused", f"a release would refuse: {exc}"), []
    lines = []
    if result["phase"] == "cut":
        try:
            lines.append(f"gate: main commit {tip[:9]} is proven by the {main_gate(read, tip)}")
        except Wait as exc:
            lines.append(f"gate: a release would wait: {exc}")
        except ChainError as exc:
            lines.append(f"gate: a release would refuse: {exc}")
    return result, lines


# ------------------------------------------------------------------------------------------------ the release commit


def git(*args: str, cwd: Path) -> str:
    """Read from the local checkout."""
    return run(["git", "-C", str(cwd), *args]).strip()


def verify_scope(cwd: Path, base: str, version: str) -> str:
    """The prepared HEAD is release/vX: one commit on `base` that only modifies the release files.

    Returns:
        The verified head SHA.

    Raises:
        ChainError: Anything else: another branch, base or parent, an added, deleted or re-moded file, a file outside
            the scope, or no version and lock change.
    """
    if git("rev-parse", "--abbrev-ref", "HEAD", cwd=cwd) != f"release/v{version}":
        msg = f"the checkout is not on release/v{version}"
        raise ChainError(msg)
    if git("status", "--porcelain", cwd=cwd):
        msg = "the prepared release checkout is dirty"
        raise ChainError(msg)
    head = git("rev-parse", "HEAD", cwd=cwd)
    if git("rev-list", "--parents", "-n", "1", head, cwd=cwd).split() != [head, base]:
        msg = f"the release commit is not one commit directly on {base[:9]}"
        raise ChainError(msg)
    records = run(["git", "-C", str(cwd), "diff", "--raw", "-z", "--no-abbrev", "--no-renames", base, head]).split("\0")
    if records[-1] or len(records) % 2 != 1:
        msg = "cannot parse the release diff"
        raise ChainError(msg)
    paths = set()
    for index in range(0, len(records) - 1, 2):
        if not re.fullmatch(r":(100644|100755) \1 [0-9a-f]{40} [0-9a-f]{40} M", records[index]):
            msg = f"the release diff adds, deletes or re-modes {records[index + 1]}"
            raise ChainError(msg)
        paths.add(records[index + 1])
    outside = sorted(paths - RELEASE_SCOPE)
    if outside or not {"pyproject.toml", "uv.lock"} <= paths:
        msg = f"the release diff is outside the release files ({', '.join(outside) or 'no version and lock change'})"
        raise ChainError(msg)
    if git("log", "-1", "--format=%s", head, cwd=cwd) != f"chore(release): v{version}":
        msg = f"the release commit is not titled chore(release): v{version}"
        raise ChainError(msg)
    return head


def section(changelog: str, version: str) -> str:
    """The `## [version]` section of CHANGELOG.md.

    Raises:
        ChainError: There is none.
    """
    match = re.search(rf"^## \[{re.escape(version)}\].*?$(.*?)(?=^## \[|\Z)", changelog, re.MULTILINE | re.DOTALL)
    if not match:
        msg = f"CHANGELOG.md has no section for {version}"
        raise ChainError(msg)
    return match.group(1)


def missing_from_notes(commits: list[tuple[str, str]], notes: str) -> list[str]:
    """Commits (sha, message) the notes do not name: a commit by its SHA, a combine by every member PR."""
    absent = []
    for sha, message in commits:
        if message.startswith("chore(release)"):
            continue
        members = set()
        for single, listed in MEMBERS.findall(message):
            members.update([single] if single else re.findall(r"#(\d+)", listed))
        if members:
            absent += [f"#{n} (in {sha[:9]})" for n in sorted(members, key=int) if not re.search(rf"#{n}\b", notes)]
        elif sha not in notes:
            absent.append(f"{sha[:9]} {message.splitlines()[0] if message else ''}".strip())
    return absent


def audit_notes(cwd: Path, previous: str, base: str, version: str) -> None:
    """Every commit from the previous tag to the cut base is in the new section, and no combine line is.

    Raises:
        ChainError: Some are not, or a line says "combine of".
    """
    log = git("log", "--format=%H%x1f%B%x1e", f"v{previous}..{base}", cwd=cwd)
    commits = [tuple(entry.strip().split("\x1f", 1)) for entry in log.split("\x1e") if entry.strip()]
    notes = section((cwd / "CHANGELOG.md").read_text(encoding="utf-8"), version)
    absent = missing_from_notes([(c[0], c[1] if len(c) > 1 else "") for c in commits], notes)
    if absent:
        msg = "the release notes do not name: " + "; ".join(absent)
        raise ChainError(msg)
    if combined := [line for line in notes.splitlines() if COMBINE_LINE.search(line)]:
        msg = f"the release notes show a combine instead of one entry per change: {combined[0]}"
        raise ChainError(msg)


# ------------------------------------------------------------------------------------------------ freeze


def freeze_targets(read: Callable[[str], Any]) -> tuple[dict[int, str], dict[str, bool], int | None]:
    """Read one inventory and return PR heads, verdicts per commit, and the lowest open candidate number.

    Raises:
        ChainError: The inventory does not identify each open PR and its full head SHA once.
    """
    prs = open_prs(read)
    heads: dict[int, str] = {}
    candidates: set[int] = set()
    for pr in prs:
        number = pr.get("number")
        sha = pr.get("head", {}).get("sha")
        if (
            type(number) is not int
            or number <= 0
            or number in heads
            or not isinstance(sha, str)
            or not SHA.fullmatch(sha)
        ):
            msg = "the open pull request inventory contains an invalid or duplicate identity"
            raise ChainError(msg)
        heads[number] = sha
        if _is_release_pr(pr):
            candidates.add(number)

    verdicts: dict[str, bool] = {}
    for number, sha in heads.items():
        # The check is shared by every open PR on the commit, so any failure blocks the head.
        verdicts[sha] = verdicts.get(sha, True) and candidates <= {number}
    return heads, verdicts, min(candidates) if candidates else None


def _freeze_text(candidate: int | None) -> str:
    if candidate is None:
        return "No release candidate is open."
    return f"Release candidate #{candidate} is open. Only an unshared, sole release candidate passes the freeze."


def freeze_sync(read: Callable[[str], Any], post: Callable[[str, bool, str], None]) -> None:
    """Post the "Release freeze" check on every open PR head: failing while another PR is the release candidate."""
    _, verdicts, candidate = freeze_targets(read)
    text = _freeze_text(candidate)
    for sha, passes in verdicts.items():
        post(sha, passes, text)
        say(f"{'pass' if passes else 'FAIL'} {FREEZE_CHECK} on {sha[:9]}")


def freeze_of_pr(read: Callable[[str], Any], number: int) -> tuple[bool, str]:
    """The freeze verdict of the commit shared by this open PR and any others at its head."""
    heads, verdicts, candidate = freeze_targets(read)
    sha = heads.get(number)
    if sha is None:
        return False, f"Pull request #{number} is absent from the open PR inventory."
    return verdicts[sha], _freeze_text(candidate)


def post_check(sha: str, passes: bool, text: str) -> None:
    """Create one completed "Release freeze" check run with the workflow token."""
    run(
        [
            "gh",
            "api",
            "--method",
            "POST",
            f"repos/{REPOSITORY}/check-runs",
            "-f",
            f"name={FREEZE_CHECK}",
            "-f",
            f"head_sha={sha}",
            "-f",
            "status=completed",
            "-f",
            f"conclusion={'success' if passes else 'failure'}",
            "-f",
            f"output[title]={'Not frozen' if passes else 'Frozen for a release'}",
            "-f",
            f"output[summary]={text}",
        ]
    )


# ------------------------------------------------------------------------------------------------ candidate and merge


def load_candidate_module() -> Any:  # noqa: ANN401 - the reviewed recorder module, loaded by path
    """scripts/release_candidate.py, the reviewed candidate reader."""
    spec = importlib.util.spec_from_file_location("release_candidate", Path(__file__).with_name("release_candidate.py"))
    assert spec  # noqa: S101 - the file is part of this checkout
    assert spec.loader  # noqa: S101
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def pr_of(read: Callable[[str], Any], number: int, version: str) -> dict[str, Any]:
    """The open canonical release PR `number` of `version`.

    Raises:
        ChainError: It is not that.
    """
    pr = read(f"pulls/{number}")
    if (
        not isinstance(pr, dict)
        or pr.get("head", {}).get("ref") != f"release/v{version}"
        or pr.get("title") != f"chore(release): v{version}"
        or pr.get("head", {}).get("repo", {}).get("full_name") != REPOSITORY
        or not SHA.fullmatch(str(pr.get("head", {}).get("sha", "")))
    ):
        msg = f"#{number} is not the release PR of {version}"
        raise ChainError(msg)
    return pr


def verify_pr_content(read: Callable[[str], Any], pr: dict[str, Any], version: str) -> None:
    """The release PR holds exactly the release commit, checked at every resume and right before the merge.

    One commit on its parent, titled chore(release): vX, that only modifies release files.

    Raises:
        ChainError: It holds anything else.
    """
    head = pr["head"]["sha"]
    base = candidate_base(read, head)
    data = read(f"compare/{base}...{head}")
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("commits"), list)
        or not isinstance(data.get("files"), list)
    ):
        msg = f"cannot compare the release PR #{pr.get('number')} with its base"
        raise ChainError(msg)
    commits = data["commits"]
    if data.get("total_commits") != 1 or len(commits) != 1 or commits[0].get("sha") != head:
        msg = f"release PR #{pr.get('number')} is not exactly one commit on {base[:9]}"
        raise ChainError(msg)
    subject = str(commits[0].get("commit", {}).get("message", "")).split("\n", 1)[0]
    if subject != f"chore(release): v{version}":
        msg = f"release PR #{pr.get('number')}: the commit is titled {subject!r}, not chore(release): v{version}"
        raise ChainError(msg)
    files = {str(f.get("filename")): f.get("status") for f in data["files"]}
    wrong = sorted(name for name, status in files.items() if name not in RELEASE_SCOPE or status != "modified")
    if wrong or not {"pyproject.toml", "uv.lock"} <= set(files):
        detail = ", ".join(f"{n} ({files[n]})" for n in wrong) or "no version and lock change"
        msg = f"release PR #{pr.get('number')} changes more than the release files: {detail}"
        raise ChainError(msg)


def candidate_base(read: Callable[[str], Any], head: str) -> str:
    """The one parent of the release commit: the main commit the candidate ran on.

    Raises:
        ChainError: It has not exactly one parent.
    """
    commit = read(f"commits/{head}")
    parents = [p.get("sha") for p in (commit or {}).get("parents", [])]
    if len(parents) != 1 or not SHA.fullmatch(str(parents[0])):
        msg = f"the release commit {head[:9]} has not exactly one parent"
        raise ChainError(msg)
    return str(parents[0])


def main_moved(read: Callable[[str], Any], head: str) -> str | None:
    """The refusal when main's tip is not the candidate base, else None."""
    base = candidate_base(read, head)
    tip = (read("commits/main") or {}).get("sha", "")
    if base == tip:
        return None
    return (
        f"main moved since the candidate base: the candidate ran on {base[:9]}, main is now {str(tip)[:9]}; its "
        "squash merge would carry unproven commits into the release. Nothing was merged"
    )


def verify_candidate(read: Callable[[str], Any], number: int, version: str) -> dict[str, Any]:
    """The release PR's CI: one run, at most 3 attempts, full inventory, the executed sources those of its head.

    Raises:
        Wait: CI has not finished.
        ChainError: The evidence refuses.
    """
    candidate = load_candidate_module()
    pr = pr_of(read, number, version)
    verify_pr_content(read, pr, version)
    head = pr["head"]["sha"]
    tree = read(f"commits/{head}")["commit"]["tree"]["sha"]

    def reader(path: str) -> Any:  # noqa: ANN401 - validated by the candidate module
        return read(path)

    rows = [r for r in ci_runs(read, head) if r.get("head_sha") == head]
    if not rows:
        msg = f"no CI run on the release head {head[:9]} yet"
        raise Wait(msg)
    if any(r.get("status") != "completed" for r in rows):
        msg = f"candidate CI on {head[:9]} is running"
        raise Wait(msg)
    try:
        run_id = candidate.discover(reader, head)
        pins = {
            path: hashlib.sha256(candidate.source_bytes(reader, path, head)).hexdigest()
            for path in (candidate.WORKFLOW, candidate.RECORDER)
        }
        evidence = candidate.verify(
            reader,
            download_artifact,
            candidate.ExpectedCandidate(run_id, number, head, tree),
            pins,
        )
    except candidate.CandidateError as exc:
        msg = f"the candidate is refused: {exc}"
        raise ChainError(msg) from exc
    return {"run_id": run_id, "head": head, "tree": tree} | (
        {"evidence": evidence} if isinstance(evidence, dict) else {}
    )


def release_pr_number(read: Callable[[str], Any], version: str) -> int | None:
    """The newest same-repository release PR of `version` in any state, else None."""
    rows = read(f"pulls?state=all&head={REPOSITORY.split('/', 1)[0]}:release/v{version}&per_page={PAGE}")
    numbers = [
        p["number"]
        for p in (rows if isinstance(rows, list) else [])
        if isinstance(p, dict)
        and p.get("head", {}).get("ref") == f"release/v{version}"
        and p.get("head", {}).get("repo", {}).get("full_name") == REPOSITORY
        and p.get("title") == f"chore(release): v{version}"
        and isinstance(p.get("number"), int)
    ]
    return max(numbers) if numbers else None


def dry_candidate(read: Callable[[str], Any], version: str, cut: str) -> tuple[bool, list[str]]:
    """The candidate verdict of `version`'s release PR, read once and never waited for; nothing is written.

    Returns False only when the candidate is refused (or its base is not the given cut SHA), with the report lines.
    """
    number = release_pr_number(read, version) if version else None
    if number is None:
        return True, [f"candidate: no release PR of v{version or '(none planned)'}; no candidate verdict"]
    state = (read(f"pulls/{number}") or {}).get("state")
    if state != "open":
        why = f"the release PR is {state}; the candidate is verified only while its PR is open"
        return True, [f"candidate #{number}: {why}: dispatch the dry run between the candidate CI and the merge"]
    try:
        evidence = verify_candidate(read, number, version)
    except Wait as exc:
        return True, [f"candidate #{number}: not finished: {exc}"]
    except ChainError as exc:
        return False, [f"candidate #{number}: REFUSED: {exc}"]
    attempt = (evidence.get("evidence") or {}).get("run_attempt", 1)
    lines = [f"candidate #{number}: OK, run {evidence['run_id']} on {evidence['head'][:9]}: full, attempt {attempt}"]
    base = candidate_base(read, evidence["head"])
    if cut and base != cut:
        lines.append(f"candidate #{number}: REFUSED: it ran on {base[:9]}, not on the cut SHA {cut[:9]}")
        return False, lines
    return True, lines


def required_checks(read: Callable[[str], Any]) -> list[str]:
    """The status check names the rules of main require (read from GitHub, never a copy).

    Raises:
        ChainError: The rules are unreadable or require no check: a merge would be unguarded.
    """
    rules = read("rules/branches/main")
    if not isinstance(rules, list):
        msg = "cannot read the rules of main"
        raise ChainError(msg)
    names = sorted(
        {
            str(check.get("context"))
            for rule in rules
            if isinstance(rule, dict) and rule.get("type") == "required_status_checks"
            for check in rule.get("parameters", {}).get("required_status_checks", [])
            if isinstance(check, dict) and check.get("context")
        }
    )
    if not names:
        msg = "the rules of main require no status check; refusing an unguarded merge"
        raise ChainError(msg)
    return names


def newest_check_runs(read: Callable[[str], Any], head: str) -> dict[str, dict[str, Any]]:
    """The newest check run of each name on `head`.

    Raises:
        ChainError: The listing is unreadable.
    """
    runs: dict[str, dict[str, Any]] = {}
    for page in range(1, 11):
        data = read(f"commits/{head}/check-runs?per_page={PAGE}&page={page}")
        rows = data.get("check_runs") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            msg = f"cannot read the check runs of {head[:9]}"
            raise ChainError(msg)
        for row in rows:
            name = str(row.get("name"))
            if name not in runs or int(row.get("id", 0)) > int(runs[name].get("id", 0)):
                runs[name] = row
        if len(rows) < PAGE:
            break
    return runs


def check_state(run: dict[str, Any] | None, status: dict[str, Any] | None) -> str:
    """pass, wait or the failing conclusion of one required check, from its check run, else its commit status."""
    if run:
        if run.get("status") != "completed":
            return "wait"
        return "pass" if run.get("conclusion") in PASSING else str(run.get("conclusion"))
    if status:
        state = status.get("state")
        return {"success": "pass", "pending": "wait"}.get(str(state), str(state))
    return "wait"


def checks_pass(read: Callable[[str], Any], head: str, required: list[str]) -> None:
    """Every required check is reported on `head` and passed (success, neutral or skipped, as GitHub counts them).

    The newest check run of a name counts, else the commit status of that context; the merge state is never read.

    Raises:
        Wait: A required check is missing or still running.
        ChainError: A required check failed.
    """
    runs = newest_check_runs(read, head)
    status = read(f"commits/{head}/status")
    rows = status.get("statuses", []) if isinstance(status, dict) else []
    contexts = {str(s.get("context")): s for s in rows if isinstance(s, dict)}
    states = {name: check_state(runs.get(name), contexts.get(name)) for name in required}
    if failed := [f"{name} ({state})" for name, state in states.items() if state not in {"pass", "wait"}]:
        msg = f"required checks failed on {head[:9]}: {', '.join(failed)}; nothing was merged"
        raise ChainError(msg)
    if waiting := [name for name, state in states.items() if state == "wait"]:
        msg = f"required checks not passed yet on {head[:9]}: {', '.join(waiting)}"
        raise Wait(msg)


def merge(  # noqa: PLR0913 - includes the optional chain run bound to the candidate proof
    read: Callable[[str], Any],
    number: int,
    version: str,
    token: str,
    proof: tuple[str, str, str],
    *,
    chain_run: str = "",
) -> str:
    """Squash-merge the verified release PR as the release identity, pinned to its head, if main has not moved.

    Returns:
        The release commit on main.

    Raises:
        Wait: A required check of the rules of main has not passed on the head yet.
        ChainError: Main moved, a required check failed, a review thread is open, or the merge did not land as the
            expected commit.
    """
    head, tree, run_id = proof
    if not (SHA.fullmatch(head) and SHA.fullmatch(tree) and run_id.isdecimal() and int(run_id) > 0):
        msg = "missing or invalid verified candidate head, tree or run"
        raise ChainError(msg)
    pr = read(f"pulls/{number}")
    if (pr or {}).get("head", {}).get("sha") != head:
        msg = "release PR head differs from the verified candidate"
        raise ChainError(msg)
    if chain_run and not tail_required(read, head):
        msg = "the verified release head lacks its durable defer-Latest status"
        raise ChainError(msg)
    if (pr or {}).get("merged"):
        return verified_merge(read, number, pr, candidate_base(read, head), tree, require_tail=bool(chain_run))
    pr = pr_of(read, number, version)
    verify_pr_content(read, pr, version)
    if refusal := main_moved(read, head):
        raise ChainError(refusal)
    checks_pass(read, head, required_checks(read))
    fresh = verify_candidate(read, number, version)
    if (fresh["head"], fresh["tree"], str(fresh["run_id"])) != proof:
        msg = "candidate head, tree or run moved after verification"
        raise ChainError(msg)
    base = candidate_base(read, head)
    if refusal := main_moved(read, head):
        raise ChainError(refusal)
    run(
        [
            "gh",
            "pr",
            "merge",
            str(number),
            "-R",
            REPOSITORY,
            "--squash",
            "--match-head-commit",
            head,
            "--subject",
            f"chore(release): v{version} (#{number})",
            "--body",
            f"{DEFER_LATEST_TRAILER}: {chain_run}" if chain_run else "",
        ],
        env=gh_env(token),
    )
    return verified_merge(read, number, read(f"pulls/{number}"), base, tree, chain_run=chain_run)


def verified_merge(  # noqa: PLR0913 - the chain also verifies its immutable commit signal
    read: Callable[[str], Any],
    number: int,
    merged: dict[str, Any] | None,
    base: str,
    tree: str,
    *,
    chain_run: str = "",
    require_tail: bool = False,
) -> str:
    """A merge or retry may proceed only with the tested tree on its single validated parent.

    Raises:
        ChainError: The merge did not land as proven.
    """
    sha = str((merged or {}).get("merge_commit_sha", ""))
    if (merged or {}).get("merged") is not True or not SHA.fullmatch(sha) or candidate_base(read, sha) != base:
        msg = f"release PR #{number} did not merge as one commit on {base[:9]}"
        raise ChainError(msg)
    commit = (read(f"commits/{sha}") or {}).get("commit", {})
    if commit.get("tree", {}).get("sha") != tree:
        msg = f"release PR #{number} merged with a different tree than the verified candidate"
        raise ChainError(msg)
    if chain_run or require_tail:
        lines = str(commit.get("message", "")).rstrip().splitlines()
        target = chain_run or r"[1-9][0-9]*"
        if not lines or not re.fullmatch(rf"{DEFER_LATEST_TRAILER}: {target}", lines[-1]):
            msg = "the release merge does not carry the chain's defer-Latest trailer"
            raise ChainError(msg)
    return sha


# ------------------------------------------------------------------------------------------------ the token probe


def probe(read: Callable[[str], Any], sh: Callable[..., str], repo: Path, token: str) -> tuple[bool, list[str]]:
    """Prove the owner's token on throwaway objects: push a branch, open a draft PR, freeze post and lift, rules.

    The branch `release-probe/<sha7>` holds one empty commit on main's tip; it is no release branch, so neither the
    freeze nor the release PR readers take it for a candidate. The PR and the branch are removed again, whatever
    happened. Nothing is merged, published or dispatched.

    Returns:
        Whether every probed step worked, and one line per step.
    """
    tip = str((read("commits/main") or {}).get("sha", ""))
    if not SHA.fullmatch(tip):
        return False, ["FAIL cannot read main's tip"]
    lines: list[str] = []
    branch = f"{PROBE_BRANCH}{tip[:7]}"
    made = {"token": token, "branch": branch, "remote": f"https://x-access-token:{token}@github.com/{REPOSITORY}.git"}
    remote = made["remote"]
    good = True
    try:
        login, uid = sh(["gh", "api", "user", "--jq", '"\\(.login) \\(.id)"'], env=gh_env(token)).split()
        lines.append(f"ok   the token acts as {login}")
        author = f"{uid}+{login}@users.noreply.github.com"
        env = gh_env(token) | {
            "GIT_AUTHOR_NAME": login,
            "GIT_AUTHOR_EMAIL": author,
            "GIT_COMMITTER_NAME": login,
            "GIT_COMMITTER_EMAIL": author,
        }
        subject = f"chore(probe): release token probe {tip[:7]}"
        sh(["git", "-C", str(repo), "checkout", "-q", "--detach", tip], env=env)
        sh(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", subject], env=env)
        head = sh(["git", "-C", str(repo), "rev-parse", "HEAD"], env=env).strip()
        sh(["git", "-C", str(repo), "push", "--quiet", remote, f"HEAD:refs/heads/{branch}"], env=env)
        made["pushed"] = "yes"
        lines.append(f"ok   pushed {branch} ({head[:9]})")
        body = "Opened and closed by the Release workflow's token probe (a dry run). Never merged."
        create = ["gh", "pr", "create", "-R", REPOSITORY, "--draft", "--base", "main", "--head", branch]
        url = sh([*create, "--title", subject, "--body", body], env=gh_env(token)).strip()
        number = int(url.rsplit("/", 1)[-1])
        made["pr"] = str(number)
        lines.append(f"ok   opened the draft PR #{number} as {login}")
        freeze_sync(read, post_check)
        if FREEZE_CHECK in newest_check_runs(read, head):
            lines.append(f"ok   {FREEZE_CHECK} posted on #{number}")
        else:
            good = False
            lines.append(f"FAIL {FREEZE_CHECK} did not reach #{number}")
        lines.append("ok   the merge waits for the required checks: " + ", ".join(required_checks(read)))
        lines.append("not probed: pypi.yml and compose.yml have no dry-run input; nothing was dispatched")
    except (ChainError, ValueError) as exc:
        good = False
        lines.append(f"FAIL {exc}")
    finally:
        good &= probe_cleanup(read, sh, made, lines)
    return good, lines


def probe_cleanup(read: Callable[[str], Any], sh: Callable[..., str], made: dict[str, str], lines: list[str]) -> bool:
    """Close the probe PR and remove its branch (`made`: what the probe created), then lift the freeze checks again.

    Returns:
        Whether that worked.
    """
    token, branch, remote = made["token"], made["branch"], made["remote"]
    number, pushed = made.get("pr", ""), bool(made.get("pushed"))
    try:
        if number:
            sh(["gh", "pr", "close", number, "-R", REPOSITORY, "--delete-branch"], env=gh_env(token))
        if pushed and read(f"git/ref/heads/{branch}") is not None:
            sh(["git", "push", "--quiet", remote, "--delete", branch], env=gh_env(token))
        if pushed and read(f"git/ref/heads/{branch}") is not None:
            lines.append(f"FAIL {branch} is still there")
            return False
        freeze_sync(read, post_check)
    except ChainError as exc:
        lines.append(f"FAIL cleanup: {exc}")
        return False
    if pushed:
        lines.append(f"ok   closed #{number or '-'} and removed {branch}; the freeze checks are lifted")
    return True


# ------------------------------------------------------------------------------------------------ the tail


def pypi_wheel_digest(version: str) -> str | None:
    """The sha256 PyPI serves for the Core wheel of `version`, else None."""
    url = f"https://pypi.org/pypi/heinzel/{version}/json"
    try:
        done = subprocess.run(  # noqa: S603
            ["curl", "-fsSL", "--max-time", "30", url],  # noqa: S607
            capture_output=True,
            text=True,
            check=False,
            timeout=COMMAND_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return None
    if done.returncode:
        return None
    metadata = json.loads(done.stdout)
    if metadata.get("info", {}).get("version") != version:
        return None
    name = f"heinzel-{version}-py3-none-any.whl"
    files = [f for f in metadata.get("urls", []) if f.get("filename") == name and f.get("yanked") is False]
    digest = files[0].get("digests", {}).get("sha256") if len(files) == 1 else None
    return digest if isinstance(digest, str) and DIGEST.fullmatch(digest) else None


def validate_profile(content: bytes, version: str, wheel: str, app: dict[str, Any]) -> str:
    """The profile digest, after binding every artifact to the app release and the Core wheel.

    Raises:
        ChainError: The profile selects anything else.
    """
    digest = asset_digest(app, "standard.json")
    if not digest or hashlib.sha256(content).hexdigest() != digest:
        msg = "standard.json differs from its provider digest"
        raise ChainError(msg)
    profile = json.loads(content)
    artifacts = profile.get("artifacts") if isinstance(profile, dict) else None
    if not isinstance(artifacts, list) or not artifacts or profile.get("core_version") != version:
        msg = "standard.json selects another Core version or no artifacts"
        raise ChainError(msg)
    base = f"https://github.com/{PLUGINS}/releases/download/app-v{version}/"
    names = set()
    for artifact in artifacts:
        name, filename = artifact.get("name"), artifact.get("filename")
        provider_digest = asset_digest(app, str(filename))
        if (
            not isinstance(name, str)
            or name in names
            or artifact.get("url") != f"{base}{filename}"
            or provider_digest is None
            or artifact.get("sha256") != provider_digest
        ):
            msg = f"standard.json artifact {name!r} is outside the app release"
            raise ChainError(msg)
        names.add(name)
        if name == "heinzel" and (artifact.get("version") != version or artifact.get("sha256") != wheel):
            msg = "standard.json selects another Core wheel"
            raise ChainError(msg)
    if "heinzel" not in names:
        msg = "standard.json has no Core wheel"
        raise ChainError(msg)
    return digest


def snapshot(
    read: Callable[[str], Any],
    read_app: Callable[[str], dict[str, Any] | None],
    version: str,
    fetch: Callable[[str], bytes],
) -> dict[str, str]:
    """The exact bytes acceptance must prove: the GitHub wheel (equal on PyPI) and the composed profile.

    Raises:
        Wait: The release, PyPI or the app is not there yet.
        ChainError: They disagree.
    """
    wheel = published_core_wheel(read, version)
    app = read_app(version)
    if is_candidate(read, version):  # the plugins' compose publishes its app as a pre-release, never Latest
        if app and app.get("draft") is False and app.get("prerelease") is not True:
            msg = f"app-v{version} is a release candidate published without the pre-release flag"
            raise ChainError(msg)
        if not app or app.get("draft") is not False:
            msg = f"app-v{version} is not composed as a pre-release yet"
            raise Wait(msg)
    elif not app or app.get("draft") is not False or app.get("prerelease") is not False:
        msg = f"app-v{version} is not composed and final yet"
        raise Wait(msg)
    profile = validate_profile(
        fetch(f"https://github.com/{PLUGINS}/releases/download/app-v{version}/standard.json"), version, wheel, app
    )
    try:
        commit = load_script("release_stage").tag_commit(read, f"v{version}")
    except ValueError as exc:
        raise ChainError(str(exc)) from exc
    return {"version": version, "commit": commit, "wheel_sha256": wheel, "profile_sha256": profile}


def published_core_wheel(read: Callable[[str], Any], version: str, *, github_only: bool = False) -> str:
    """Return the Core wheel digest shared by the GitHub release and PyPI.

    `github_only` leaves PyPI out: an rc's app is composed while its upload runs, and PyPI is verified after it.

    Raises:
        Wait: The release or wheel evidence is pending.
        ChainError: The version is invalid or the published digests differ.
    """
    if not VERSION.fullmatch(version):
        msg = "Core publication proof needs an exact X.Y.Z or X.Y.ZrcN version"
        raise ChainError(msg)
    release = release_of(read, version)
    candidate = is_candidate(read, version)
    if candidate:
        if release and release.get("draft") is False and release.get("prerelease") is not True:
            msg = f"v{version} is a release candidate published without the pre-release flag; it could become Latest"
            raise ChainError(msg)
        if not release or release.get("draft") is not False:
            msg = f"v{version} is not a published GitHub pre-release yet"
            raise Wait(msg)
    elif not release or release.get("prerelease") is not False:
        msg = f"v{version} is not a final GitHub release yet"
        raise Wait(msg)
    wheel = asset_digest(release, f"heinzel-{version}-py3-none-any.whl")
    if not wheel or not asset_digest(release, "artifact-manifest.json"):
        msg = f"v{version} has no wheel or producer manifest with a provider digest yet"
        raise Wait(msg)
    if github_only:
        if not is_rc(version):
            msg = f"only a release candidate X.Y.ZrcN is composed beside its PyPI upload, not {version}"
            raise ChainError(msg)
        return wheel
    check_pypi(version, wheel, absent=candidate and not is_rc(version))
    return wheel


def check_pypi(version: str, wheel: str, *, absent: bool) -> None:
    """PyPI serves exactly `wheel`; or nothing at all (`absent`), for a candidate under its plain number.

    Raises:
        Wait: The wheel is not there yet.
        ChainError: PyPI serves another wheel, or serves what must not be there before its promotion.
    """
    pypi = pypi_wheel_digest(version)
    if absent:
        if pypi is not None:
            msg = f"PyPI has heinzel {version}, which is still a candidate: a plain number goes there by its promotion"
            raise ChainError(msg)
        return
    if pypi is None:
        msg = f"PyPI has no heinzel {version} wheel yet"
        raise Wait(msg)
    if pypi != wheel:
        msg = f"the PyPI wheel {pypi[:12]} differs from the GitHub wheel {wheel[:12]}"
        raise ChainError(msg)


def get_app(version: str) -> dict[str, Any] | None:
    """The plugins repository's app-vX.Y.Z release, else None."""
    app = get(f"releases/tags/app-v{version}", repo=PLUGINS)
    return app if isinstance(app, dict) and app.get("tag_name") == f"app-v{version}" else None


def download_artifact(artifact: int) -> bytes:
    """The zip bytes of one Actions artifact of Core.

    Raises:
        ChainError: It cannot be downloaded.
    """
    try:
        for pause in (*READ_RETRY_PAUSES, None):
            done = subprocess.run(  # noqa: S603
                ["gh", "api", f"repos/{REPOSITORY}/actions/artifacts/{artifact}/zip"],  # noqa: S607
                capture_output=True,
                check=False,
                timeout=COMMAND_TIMEOUT,
            )
            if not done.returncode or pause is None or not SERVER_ERROR.search(done.stderr.decode(errors="replace")):
                break
            time.sleep(pause)
    except subprocess.TimeoutExpired as exc:
        msg = f"downloading the candidate source artifact {artifact} timed out"
        raise ChainError(msg) from exc
    if done.returncode:
        msg = f"cannot download the candidate source artifact {artifact}"
        raise ChainError(msg)
    return done.stdout


def fetch(url: str) -> bytes:
    """GET a public HTTPS asset (at most 1 MiB).

    Raises:
        ChainError: It is not one.
    """
    if not url.startswith("https://github.com/"):
        msg = f"refusing to fetch {url}"
        raise ChainError(msg)
    again = ("--retry", "3", "--retry-delay", "5")
    return run(["curl", "-fsSL", *again, "--max-time", "60", "--max-filesize", str(1024 * 1024), url]).encode()


def sharded(result: dict[str, Any]) -> bool:
    """The receipt is the schema-2 reduction of the sharded acceptance: every shard has its own proof root."""
    sharding = result.get("sharding")
    if result.get("schema") != RECEIPT_SCHEMA or not isinstance(sharding, dict):
        return False
    shards, roots = sharding.get("shards"), sharding.get("proof_roots")
    return isinstance(shards, dict) and len(shards) > 1 and isinstance(roots, dict) and set(roots) == set(shards)


def receipt_ok(  # noqa: PLR0913 - the receipt, what it must prove, and its run
    result: dict[str, Any],
    snap: dict[str, str],
    run_id: str,
    attempt: str,
    os_name: str,
    *,
    candidate: bool | None = None,
) -> str | None:
    """None when the receipt proves the snapshot on `os_name` in run `run_id`, attempt `attempt`; else why not.

    A final needs the public path's proof. A release candidate needs the candidate proof of exactly its own release
    assets, the vX.Y.ZrcN wheel and the app-vX.Y.ZrcN profile: the public path selects only finals. `candidate` says
    so for a plain number (`is_candidate`); without it the version's shape decides.
    """
    version = snap["version"]
    rc = is_rc(version) if candidate is None else candidate
    ci, published = result.get("ci", {}), result.get("candidate_release" if rc else "published", {})
    checks = {
        "verdict": result.get("verdict") in (RC_ACCEPTED if rc else ACCEPTED),
        "public path": result.get("public_path_proof") is (not rc),
        "pinned": result.get("expectation_supplied") is True,
        "sharded": sharded(result),
        "repository": ci.get("repository") == REPOSITORY,
        "run": ci.get("run_id") == run_id and ci.get("run_attempt") == attempt,
        "runner": ci.get("runner_os") == os_name,
        "version": published.get("expect_version") == snap["version"]
        and published.get("expect_app_version") == snap["version"],
        "wheel": published.get("core_wheel_sha256") == snap["wheel_sha256"],
        "profile": published.get("profile_sha256") == snap["profile_sha256"],
    }
    if rc:
        checks["candidate assets"] = published.get("wheel_url") == (
            f"https://github.com/{REPOSITORY}/releases/download/v{version}/heinzel-{version}-py3-none-any.whl"
        ) and published.get("profile_url") == (
            f"https://github.com/{PLUGINS}/releases/download/app-v{version}/standard.json"
        )
    failed = [name for name, ok in checks.items() if not ok]
    if not failed:
        return None
    why = f" {result['why']}" if result.get("why") else ""
    return f"{os_name}: {result.get('verdict')} ({', '.join(failed)}){why}"


def judge(
    folder: Path, snap: dict[str, str], run_id: str, attempt: str, *, candidate: bool | None = None
) -> tuple[bool, list[str]]:
    """Both receipts, one per OS, from this run's first attempt: accepted only if both prove the snapshot.

    Raises:
        ChainError: No verdict exists, so no marker may be written: a rerun attempt, or a receipt is missing (a job
            that never ran), or a platform could not be tested and the other one found no fault: that says nothing
            about the release. Dispatching the Release workflow again runs acceptance afresh.
    """
    if attempt != "1":
        msg = f"attempt {attempt}: a verdict counts only from a run's first attempt; dispatch Release again"
        raise ChainError(msg)
    lines = []
    good = True
    results = {}
    for os_name, artifact in RECEIPTS.items():
        try:
            results[os_name] = json.loads((folder / artifact / "result.json").read_text())
        except (OSError, ValueError) as exc:
            msg = f"{os_name}: no readable receipt; no verdict, no marker: dispatch Release again"
            raise ChainError(msg) from exc
    for os_name, result in results.items():
        why = receipt_ok(result, snap, run_id, attempt, os_name, candidate=candidate)
        good &= why is None
        lines.append(why or f"{os_name}: {result.get('verdict')}")
    untested = [os_name for os_name, result in results.items() if result.get("verdict") == "REFUSED"]
    if untested and all(
        receipt_ok(result, snap, run_id, attempt, os_name, candidate=candidate) is None
        for os_name, result in results.items()
        if os_name not in untested
    ):
        msg = f"{'; '.join(lines)}: not tested, so no verdict, no marker: dispatch Release again"
        raise ChainError(msg)
    return good, lines


def older_open(read: Callable[[str], Any], version: str) -> None:
    """Before a release's marker and Latest, every older release is terminal: marked, or failed out and absorbed.

    An older release without a marker is terminal only when its tail failed out (`failed_out`); this newer release
    then absorbs it.

    Raises:
        Wait: An older release is still in its tail.
    """
    if older := [v for v in in_tail(read) if vkey(v) < vkey(version)]:
        gone = absorbed(read, older, version)
        if pending := [v for v in older if v not in gone]:
            msg = f"the older v{', v'.join(pending)} is still in its tail; v{version} goes after it"
            raise Wait(msg)
        for v in older:
            say(f"ok   v{v}: its tail failed out and none is running; absorbed by v{version}, never accepted")


def marker_of(release: dict[str, Any]) -> dict[str, Any] | None:
    """The acceptance.json of a listed release, its bytes checked against the provider digest; None when it has none.

    Raises:
        ChainError: The marker has no unique digest, differs from it, or is unreadable.
    """
    if not has_marker(release):
        return None
    tag = release.get("tag_name")
    digest = asset_digest(release, MARKER)
    if not digest:
        msg = f"the acceptance marker on {tag} has no unique provider digest"
        raise ChainError(msg)
    data = fetch(f"https://github.com/{REPOSITORY}/releases/download/{tag}/{MARKER}")
    if hashlib.sha256(data).hexdigest() != digest:
        msg = f"the acceptance marker on {tag} differs from its provider digest"
        raise ChainError(msg)
    try:
        found = json.loads(data)
    except (ValueError, UnicodeDecodeError) as exc:
        msg = f"the acceptance marker on {tag} is unreadable"
        raise ChainError(msg) from exc
    if not isinstance(found, dict) or found.get("version") != str(tag)[1:] or found.get("project") != "heinzel":
        msg = f"the acceptance marker on {tag} names another release"
        raise ChainError(msg)
    wheel = asset_digest(release, f"heinzel-{str(tag)[1:]}-py3-none-any.whl")
    profile = found.get("profile_sha256")
    build = BUILD.fullmatch(str(tag)[1:]) is not None
    if build and profile is None:
        profile = "0" * 64  # a build has no app of its own: accept-build.yml proves its wheel alone
    if build != (found.get("scope") == "build"):
        profile = None  # a build's small acceptance says nothing about any other version, nor the other way round
    if (
        found.get("schema") != 1
        or type(found.get("accepted")) is not bool
        or not wheel
        or found.get("wheel_sha256") != wheel
        or not isinstance(profile, str)
        or not DIGEST.fullmatch(profile)
    ):
        msg = f"the acceptance marker on {tag} has another schema or is not bound to the release's wheel and a profile"
        raise ChainError(msg)
    return found


def trusted_tail_run(read: Callable[[str], Any], version: str, run_id: int) -> bool:
    """Whether `run_id` is the completed first attempt of the hosted tail of `version`, by code of main here.

    `ran_on_main` in scripts/release_stage.py is the rule: main's own commit, not older than what was released.
    """
    origin = read(f"actions/runs/{run_id}")
    if (
        not isinstance(origin, dict)
        or origin.get("id") != run_id
        or origin.get("status") != "completed"
        or origin.get("run_attempt") != 1
    ):
        return False
    return by_code_of_main(read, origin, TAIL, f"Release tail v{version}", version)


def by_code_of_main(read: Callable[[str], Any], run: dict[str, Any], workflow: str, title: str, version: str) -> bool:
    """`ran_on_main` for a run about the published `version`; anything unreadable is a no."""
    stages = load_script("release_stage")
    try:
        since = stages.base_on_main(read, stages.tag_commit(read, f"v{version}"))
        return bool(stages.ran_on_main(read, run, f".github/workflows/{workflow}", title, since))
    except stages.StageError:
        return False


def accepting_run(read: Callable[[str], Any], version: str, marker: dict[str, Any]) -> int:
    """The run that accepted `version`: its marker names one of main's own runs, whose accepting job succeeded.

    A build is accepted by accept-build.yml, everything else by its release tail. The marker lies on the release, so
    whoever may write releases can write one; the run behind it nobody can make up.

    Raises:
        ChainError: The marker does not accept, or names no such run.
    """
    run_id = marker.get("acceptance_run")
    if marker.get("accepted") is not True:
        msg = f"NOT ACCEPTED in run {run_id}"
        raise ChainError(msg)
    build = BUILD.fullmatch(version) is not None
    run = read(f"actions/runs/{run_id}") if type(run_id) is int else None
    if build:
        trusted = isinstance(run, dict) and by_code_of_main(
            read, run, ACCEPT_BUILD, f"Accept build v{version}", version
        )
    else:
        trusted = type(run_id) is int and trusted_tail_run(read, version, run_id)
    if not trusted:
        msg = f"the acceptance of v{version} names no trusted run of main"
        raise ChainError(msg)
    job = ACCEPT_BUILD_JOB if build else VERDICT_JOB
    if not load_script("release_stage").jobs_passed(read, run_id, (job,)):
        msg = f"the job {job!r} of run {run_id} did not accept v{version}"
        raise ChainError(msg)
    return int(run_id)  # type: ignore[arg-type]


def newest_accepted(read: Callable[[str], Any]) -> tuple[str, int, list[str]]:
    """The newest final release its marker accepts, its acceptance run, and why each newer one was skipped.

    Raises:
        ChainError: No listed release is accepted, or an accepted marker names no trusted first-attempt tail run.
    """
    lines: list[str] = []
    for release in final_releases(read):
        version = release["tag_name"][1:]
        found = marker_of(release)
        if found is None:
            lines.append(f"skip v{version}: no acceptance marker, its tail is pending")
            continue
        if found.get("accepted") is not True:
            lines.append(
                f"skip v{version}: NOT ACCEPTED (run {found.get('acceptance_run')}), absorbed by its successor"
            )
            continue
        run_id = found.get("acceptance_run")
        if type(run_id) is not int or run_id < 1:
            msg = f"the accepted marker on v{version} has no acceptance run"
            raise ChainError(msg)
        if not trusted_tail_run(read, version, run_id):
            msg = f"the accepted marker on v{version} has no trusted first-attempt tail run"
            raise ChainError(msg)
        return version, run_id, lines
    msg = "no listed Core release is accepted"
    raise ChainError(msg)


def unaccepted_above(read: Callable[[str], Any], version: str, latest: str) -> None:
    """Every final release above `version` up to Latest is not accepted: absorbed, or its tail is pending.

    Raises:
        ChainError: One of them is accepted, so `version` is not the newest accepted release, or the one listed page
            does not hold both ends of the range, so a release between them could be missing from it.
    """
    finals = final_releases(read)
    listed = {release["tag_name"][1:] for release in finals}
    for end in (latest, version):
        if end not in listed:
            msg = (
                f"v{end} is not among the newest {PAGE} listed releases: the dry Latest check cannot see every "
                f"release from v{version} up to Latest v{latest}"
            )
            raise ChainError(msg)
    for release in finals:
        newer = release["tag_name"][1:]
        if vkey(version) < vkey(newer) <= vkey(latest) and (marker_of(release) or {}).get("accepted") is True:
            msg = f"v{newer} is accepted and newer than v{version}"
            raise ChainError(msg)


def marker(version: str, run_id: str, good: bool, snap: dict[str, str]) -> dict[str, Any]:
    """The acceptance.json the updater reads."""
    return {
        "schema": 1,
        "project": "heinzel",
        "version": version,
        "accepted": good,
        "acceptance_run": int(run_id),
        "wheel_sha256": snap["wheel_sha256"],
        "profile_sha256": snap["profile_sha256"],
        "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def existing_marker(read: Callable[[str], Any], version: str) -> tuple[dict[str, Any], bytes, str]:
    """The release's current marker: its parsed data, exact bytes and provider digest.

    Raises:
        ChainError: It has no unique provider digest, differs from it, or is unreadable.
    """
    release = release_of(read, version)
    digest = asset_digest(release, MARKER) if release else None
    if not digest:
        msg = "the existing acceptance marker has no unique provider digest"
        raise ChainError(msg)
    data = fetch(f"https://github.com/{REPOSITORY}/releases/download/v{version}/{MARKER}")
    if hashlib.sha256(data).hexdigest() != digest:
        msg = "the existing acceptance marker differs from its provider digest"
        raise ChainError(msg)
    try:
        existing = json.loads(data)
    except (ValueError, UnicodeDecodeError) as exc:
        msg = "the existing acceptance marker is unreadable"
        raise ChainError(msg) from exc
    if not isinstance(existing, dict):
        msg = "the existing acceptance marker is unreadable"
        raise ChainError(msg)
    return existing, data, digest


def resume_marker(read: Callable[[str], Any], version: str, snap: dict[str, str]) -> int:
    """Authenticate an accepted marker and return its originating tail run.

    Raises:
        ChainError: The marker, its originating run, or its byte binding is not trustworthy.
    """
    existing, _, _ = existing_marker(read, version)
    if existing.get("accepted") is not True or any(
        existing.get(key) != value
        for key, value in {
            "schema": 1,
            "project": "heinzel",
            "version": version,
            "accepted": True,
            "wheel_sha256": snap["wheel_sha256"],
            "profile_sha256": snap["profile_sha256"],
        }.items()
    ):
        msg = "the existing acceptance marker is rejected or contradicts the snapshot"
        raise ChainError(msg)
    run_id = existing.get("acceptance_run")
    if type(run_id) is not int or run_id < 1:
        msg = "the existing acceptance marker has no originating run"
        raise ChainError(msg)
    if not trusted_tail_run(read, version, run_id):
        msg = "the existing acceptance marker has no trusted first-attempt tail run"
        raise ChainError(msg)
    return run_id


def history_of(release: dict[str, Any] | None, version: str) -> list[dict[str, Any]]:
    """The superseded verdicts kept on the release, oldest run first, each read and bound to its provider digest.

    Raises:
        ChainError: A kept verdict has no unique provider digest, differs from it, or is not a rejection of this
            version by the run its name gives; or more are kept than one marker may list.
    """
    found = []
    for name in {a.get("name") for a in (release or {}).get("assets", []) if isinstance(a.get("name"), str)}:
        if not (match := HISTORY.fullmatch(name)):
            continue
        digest = asset_digest(release or {}, name)
        if not digest:
            msg = f"the kept acceptance history {name} has no unique provider digest"
            raise ChainError(msg)
        raw = fetch(f"https://github.com/{REPOSITORY}/releases/download/v{version}/{name}")
        try:
            kept = json.loads(raw) if hashlib.sha256(raw).hexdigest() == digest else None
        except (ValueError, UnicodeDecodeError):
            kept = None
        if not isinstance(kept, dict) or any(
            kept.get(key) != value
            for key, value in {
                "schema": 1,
                "project": "heinzel",
                "version": version,
                "accepted": False,
                "acceptance_run": int(match[1]),
            }.items()
        ):
            msg = f"the kept acceptance history {name} is not a rejection of v{version} by run {match[1]}"
            raise ChainError(msg)
        found.append({"acceptance_run": int(match[1]), "asset": name, "sha256": digest})
    if len(found) > MAX_SUPERSEDED:
        msg = f"v{version} keeps {len(found)} superseded verdicts, over {MAX_SUPERSEDED}: a person decides"
        raise ChainError(msg)
    return sorted(found, key=lambda entry: entry["acceptance_run"])


def upload(version: str, name: str, raw: bytes, *, clobber: bool = False) -> None:
    """Upload one release asset under `name` (replacing only when `clobber`)."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / name
        path.write_bytes(raw)
        replace = ["--clobber"] if clobber else []
        run(["gh", "release", "upload", f"v{version}", str(path), "-R", REPOSITORY, *replace])


def publish_marker(read: Callable[[str], Any], version: str, data: dict[str, Any]) -> None:
    """Upload the marker once; a release that has one is terminal. Kept superseded verdicts are listed in it.

    Raises:
        ChainError: It has one already, or the upload is not visible.
    """
    release = release_of(read, version)
    if has_marker(release):
        msg = f"v{version} has an acceptance marker already; it is terminal"
        raise ChainError(msg)
    if history := history_of(release, version):
        data = {**data, "supersedes": history}
    upload(version, MARKER, (json.dumps(data) + "\n").encode())
    if not has_marker(release_of(read, version)):
        msg = f"the acceptance marker on v{version} is not visible"
        raise ChainError(msg)


def superseding_runs(read: Callable[[str], Any], version: str, old_run: int, new_run: int) -> None:
    """A rejection is replaced only by a person's dispatch after main moved since the rejecting run.

    The automatic dispatch-again of a failed tail runs on the same main as a bot: it never replaces a rejection, so
    a release is never accepted by asking again until one run passes ("best of 3"). A person's dispatch from a newer
    main (the acceptance harness or tail changed since) may.

    Raises:
        ChainError: The rejecting run is no trusted first-attempt tail run, this run is no person's first-attempt
            dispatch of the tail on main, or both ran on the same main commit.
    """
    if not trusted_tail_run(read, version, old_run):
        msg = f"the rejecting run {old_run} is no trusted first-attempt tail run of v{version}; it stays"
        raise ChainError(msg)
    old, new = read(f"actions/runs/{old_run}"), read(f"actions/runs/{new_run}")
    if not (
        isinstance(new, dict)
        and new.get("id") == new_run
        and new.get("path") == f".github/workflows/{TAIL}"
        and new.get("event") == "workflow_dispatch"
        and new.get("head_branch") == "main"
        and new.get("display_title") == f"Release tail v{version}"
        and new.get("run_attempt") == 1
        and all((new.get(key) or {}).get("full_name") == REPOSITORY for key in ("repository", "head_repository"))
    ):
        msg = f"run {new_run} is no first-attempt tail run of v{version} on main; the rejection stays"
        raise ChainError(msg)
    actor = new.get("triggering_actor")
    actor = actor if isinstance(actor, dict) else {}
    login = actor.get("login")
    if actor.get("type") != "User" or not isinstance(login, str) or not login or login.endswith("[bot]"):
        msg = (
            f"run {new_run} was dispatched by {login or 'no one'!s}, not by a person: an automatic dispatch "
            "never replaces a rejection; dispatch the tail by hand after the fix is on main"
        )
        raise ChainError(msg)
    before, after = old.get("head_sha"), new.get("head_sha")
    if not (isinstance(before, str) and SHA.fullmatch(before) and isinstance(after, str) and SHA.fullmatch(after)):
        msg = f"the tail runs {old_run} and {new_run} name no main commit; the rejection stays"
        raise ChainError(msg)
    if before == after:
        msg = (
            f"run {new_run} ran on the same main {after[:9]} as the rejecting run {old_run}: nothing changed since "
            "the rejection; it stays"
        )
        raise ChainError(msg)


def supersede_marker(read: Callable[[str], Any], version: str, data: dict[str, Any], snap: dict[str, str]) -> None:
    """Replace a rejected marker with a fresh accepted one on the same bytes, keeping the rejected one byte for byte.

    The caller has rechecked the published bytes against `snap` and judged this run's first-attempt receipts
    accepted. Only a person's dispatch from a main that moved since the rejection supersedes (`superseding_runs`).
    The old marker is kept as `acceptance-run-RUN.json` before the new one replaces it, so a stop between the two
    leaves the history and no marker, and the next dispatch writes the marker with that history.

    Raises:
        ChainError: The old marker is not a rejection of these exact bytes by an older run, nothing changed since,
            its kept copy differs, a newer final is Latest, or GitHub does not show the result.
    """
    run_id, raw, digest = supersedable_rejection(read, version, data, snap)
    superseding_runs(read, version, run_id, int(data["acceptance_run"]))
    keep_rejection(read, version, run_id, raw, digest)
    history = history_of(release_of(read, version), version)
    new = (json.dumps({**data, "supersedes": history}) + "\n").encode()
    upload(version, MARKER, new, clobber=True)
    if asset_digest(release_of(read, version) or {}, MARKER) != hashlib.sha256(new).hexdigest():
        msg = f"the superseding acceptance marker on v{version} is not visible"
        raise ChainError(msg)


def supersedable_rejection(
    read: Callable[[str], Any], version: str, data: dict[str, Any], snap: dict[str, str]
) -> tuple[int, bytes, str]:
    """The current marker's rejecting run, bytes and digest, when it rejected these exact bytes in an older run.

    Raises:
        ChainError: It is no rejection of this release's wheel and profile by an older run, or a newer final is
            Latest.
    """
    old, raw, digest = existing_marker(read, version)
    run_id = old.get("acceptance_run")
    if any(old.get(key) != value for key, value in {"schema": 1, "project": "heinzel", "version": version}.items()):
        msg = "the existing acceptance marker names another release or schema"
        raise ChainError(msg)
    if old.get("accepted") is not False:
        msg = "the existing acceptance marker is not a rejection"
        raise ChainError(msg)
    if old.get("wheel_sha256") != snap["wheel_sha256"] or old.get("profile_sha256") != snap["profile_sha256"]:
        msg = "the existing rejection judged another wheel or profile; it stays"
        raise ChainError(msg)
    if type(run_id) is not int or run_id < 1 or run_id >= int(data["acceptance_run"]):
        msg = f"the rejecting run {run_id} is not older than run {data['acceptance_run']}; it stays"
        raise ChainError(msg)
    if not is_candidate(read, version) and vkey(latest_final_version(read)) > vkey(version):
        msg = f"a newer final is Latest; the rejected v{version} stays rejected"
        raise ChainError(msg)
    return run_id, raw, digest


def keep_rejection(read: Callable[[str], Any], version: str, run_id: int, raw: bytes, digest: str) -> None:
    """Keep the rejected marker byte for byte as `acceptance-run-RUN.json` (once) and see it on the release.

    Raises:
        ChainError: A kept copy differs, too many are kept, or GitHub does not show it with the marker's digest.
    """
    name = f"acceptance-run-{run_id}.json"
    kept = {entry["asset"]: entry["sha256"] for entry in history_of(release_of(read, version), version)}
    if name in kept and kept[name] != digest:
        msg = f"the kept acceptance history {name} differs from the rejected marker"
        raise ChainError(msg)
    if name not in kept and len(kept) >= MAX_SUPERSEDED:
        msg = f"v{version} keeps {len(kept)} superseded verdicts, over {MAX_SUPERSEDED} with this one: a person decides"
        raise ChainError(msg)
    if name not in kept:
        upload(version, name, raw)
    history = history_of(release_of(read, version), version)
    if {entry["asset"]: entry["sha256"] for entry in history}.get(name) != digest:
        msg = f"the kept acceptance history {name} is not visible with the rejected marker's digest"
        raise ChainError(msg)


def promote(read: Callable[[str], Any], version: str, snap: dict[str, str], *, dry: bool = False) -> None:
    """Mark the accepted release Latest, never behind a newer one, only with the accepted wheel.

    Raises:
        ChainError: It is not final, has no marker, the wheel changed, a newer release is Latest, or GitHub did not
            take it.
    """
    if is_candidate(read, version):
        msg = f"v{version} is a release candidate; a release candidate is never Latest"
        raise ChainError(msg)
    release = release_of(read, version)
    if not release or release.get("prerelease") is not False:
        msg = f"v{version} is no published final release"
        raise ChainError(msg)
    if not has_marker(release):
        msg = f"v{version} has no acceptance marker; nothing goes Latest before it"
        raise ChainError(msg)
    if asset_digest(release, f"heinzel-{version}-py3-none-any.whl") != snap["wheel_sha256"]:
        msg = f"the v{version} wheel differs from the accepted one"
        raise ChainError(msg)
    latest = latest_final_version(read)
    if latest == version:
        say(f"ok   v{version} is Latest already")
        return
    if vkey(latest) > vkey(version):
        if dry:
            unaccepted_above(read, version, latest)
            say(f"ok   v{latest} is Latest and not accepted; it stays Latest until a successor is accepted")
            return
        msg = f"v{latest} is Latest and newer; v{version} stays as it is"
        raise ChainError(msg)
    if dry:
        say(f"dry  would mark v{version} Latest (now v{latest})")
        return
    run(["gh", "release", "edit", f"v{version}", "--latest", "-R", REPOSITORY])
    if latest_final_version(read) != version:
        msg = f"v{version} is still not Latest"
        raise ChainError(msg)
    say(f"ok   v{version} is Latest: the updater offers it now")


# ------------------------------------------------------------------------------------------------ CLI


def poll(label: str, step: Callable[[], Any], timeout: float) -> Any:  # noqa: ANN401 - the step's own result
    """Run `step` until it stops raising Wait, at most `timeout` seconds.

    Raises:
        ChainError: The deadline passed.
    """
    deadline = time.monotonic() + timeout
    last = ""
    while True:
        try:
            return step()
        except Wait as exc:
            if str(exc) != last:
                say(f"wait {label}: {exc}")
                last = str(exc)
            if time.monotonic() > deadline:
                msg = f"{label}: timed out after {timeout / 60:.0f} min ({exc})"
                raise ChainError(msg) from exc
            time.sleep(POLL)


def output(values: dict[str, str]) -> None:
    """Write step outputs (and echo them)."""
    target = os.environ.get(RUN_OUTPUT)
    for key, value in values.items():
        say(f"{key}={value}")
    if target:
        with Path(target).open("a", encoding="utf-8") as handle:
            for key, value in values.items():
                handle.write(f"{key}={value.replace(chr(10), ' ')}\n")


def parser() -> argparse.ArgumentParser:
    """The command line: one subcommand per chain step."""
    top = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = top.add_subparsers(dest="command", required=True)
    options: dict[str, tuple[tuple[str, dict[str, Any]], ...]] = {
        "plan": (
            ("--version", {"default": ""}),
            ("--auto", {"action": "store_true"}),
            ("--tip", {"required": True}),
            ("--wait", {"type": float, "default": 3600}),
            ("--pinned", {"action": "store_true"}),
            ("--dry-run", {"action": "store_true"}),
        ),
        "scope": (
            ("--repo", {"type": Path, "default": Path()}),
            ("--base", {"required": True}),
            ("--version", {"required": True}),
            ("--previous", {"required": True}),
        ),
        "freeze-sync": (),
        "need-token": (),
        "freeze-pr": (("--pr", {"type": int, "required": True}),),
        "mark-tail": (("--pr", {"type": int, "required": True}), ("--version", {"required": True})),
        "candidate": (
            ("--pr", {"type": int}),
            ("--version", {"required": True}),
            ("--wait", {"type": float, "default": 4 * 3600}),
            ("--dry-run", {"action": "store_true"}),
            ("--cut-sha", {"default": ""}),
        ),
        "merge": (
            ("--pr", {"type": int, "required": True}),
            ("--version", {"required": True}),
            ("--candidate-head", {"required": True}),
            ("--candidate-tree", {"required": True}),
            ("--candidate-run", {"required": True}),
            ("--wait", {"type": float, "default": 1800}),
        ),
        "probe": (("--repo", {"type": Path, "default": Path()}),),
        "core-published": (
            ("--version", {"required": True}),
            ("--wait", {"type": float, "default": 300}),
            ("--github-only", {"action": "store_true"}),
        ),
        # No default: how long a good run may take, only the workflow that waits for it knows.
        "run-succeeded": (("--run", {"required": True}), ("--wait", {"type": float, "required": True})),
        "snapshot": (
            ("--version", {"required": True}),
            ("--wait", {"type": float, "default": 3600}),
            ("--compose-run", {"default": ""}),
        ),
        "wait-older": (("--version", {"required": True}), ("--wait", {"type": float, "default": 13800})),
        "tail-retry": (("--version", {"required": True}),),
        "newest-accepted": (),
        "verdict": (
            ("--version", {"required": True}),
            ("--receipts", {"type": Path, "required": True}),
            ("--run-id", {"required": True}),
            ("--attempt", {"required": True}),
            ("--wheel-sha256", {"required": True}),
            ("--profile-sha256", {"required": True}),
            ("--dry-run", {"action": "store_true"}),
        ),
    }
    for name, flags in options.items():
        sub = commands.add_parser(name)
        for flag, kwargs in flags:
            sub.add_argument(flag, **kwargs)
    return top


CANDIDATE_CHANNEL = "rc"
"""The value of the repository variable RELEASE_CHANNELS that switches candidates to their own release branch."""


def candidates_cut_on_branches(channels: str) -> bool:
    """Whether RELEASE_CHANNELS names `rc` or `beta`: candidates are cut by candidate.yml, no longer by a release PR.

    scripts/release_cut.py `ready` requires the same value (the last owner switch, V1); retiring candidate release PRs
    belongs to the step of the tag rulesets (settings note, B3').
    """
    return not {CANDIDATE_CHANNEL, "beta"}.isdisjoint(re.split(r"[,\s]+", channels.strip()))


def load_script(name: str) -> Any:  # noqa: ANN401 - a reviewed sibling script, loaded by path
    """`scripts/NAME.py` of this checkout."""
    spec = importlib.util.spec_from_file_location(f"_release_chain_{name}", Path(__file__).with_name(f"{name}.py"))
    assert spec  # noqa: S101 - the file is part of this checkout
    assert spec.loader  # noqa: S101
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def rc_tag_rules_in_force(read: Callable[[str], Any]) -> bool:
    """Whether an active tag ruleset restricts creation of `refs/tags/v*rc*` (B3'), read as `ready` reads it.

    Any active tag ruleset with a `creation` rule on `v*rc*` or `v*` counts, whoever may bypass it: the job token of
    release-tag.yml cannot push the tag of an rc release PR once creation is restricted.

    Raises:
        Exception: The rulesets cannot be read (the caller fails closed).
    """
    cut = load_script("release_cut")  # its `ready` reads the same tag rulesets back
    for one in cut.active_rulesets(read).values():
        refs = one["conditions"]["ref_name"]
        if one.get("target") != "tag":
            continue
        if any(rule["type"] == "creation" for rule in one.get("rules") or []) and any(
            cut.covers(str(pattern), cut.RC_TAGS) for pattern in refs["include"]
        ):
            return True
    return False


def rc_release_pr_refusal(version: str, channels: str, read: Callable[[str], Any] | None = None) -> str:
    """Why a release PR of `version` must not go on ("" when it may): an rc once its path is retired.

    An rc release PR is refused when RELEASE_CHANNELS names `rc` or the rc tag creation rule (B3') is in force, since
    release-tag.yml could not push its tag; an unreadable ruleset refuses too (fail closed). Finals are never refused.
    """
    if not is_rc(version):
        return ""
    if candidates_cut_on_branches(channels):
        return (
            f"v{version} is a release candidate: candidates are cut on their own release branch "
            "(candidate.yml, `sm release rc`), never by a release PR, since RELEASE_CHANNELS names rc"
        )
    try:
        in_force = rc_tag_rules_in_force(read or get)
    except Exception as exc:  # noqa: BLE001 - any failure to read the settings refuses
        return (
            f"v{version} is a release candidate and the tag rulesets cannot be read ({type(exc).__name__}): "
            "refusing its release PR (fail closed); candidates are cut with candidate.yml, never by a release PR"
        )
    if in_force:
        return (
            f"v{version} is a release candidate: creation of v*rc* tags is restricted (B3'), so release-tag.yml "
            "could not push its tag; close the release PR, candidates are cut with candidate.yml, never by a release PR"
        )
    return ""


def retired_candidate_pr(
    result: dict[str, str], channels: str, read: Callable[[str], Any] | None = None
) -> dict[str, str]:
    """`result`, or a refusal when it would cut or merge an rc release PR after candidates moved to branches.

    Phases `cut` and `candidate` (a release PR already in flight) are refused; finals keep their path.
    """
    if result.get("phase") not in {"cut", "candidate"} or not is_rc(result.get("version") or "0.0.0"):
        return result
    reason = rc_release_pr_refusal(result["version"], channels, read)
    return step_plan(result["version"], "refused", reason) if reason else result


def cmd_plan(args: argparse.Namespace) -> int:
    """Decide what this run does; a dry run reports the gate instead of waiting for it."""
    channels = os.environ.get("RELEASE_CHANNELS", "")
    if args.dry_run:
        result, lines = dry_plan(get, args.version, tip=args.tip, pinned=args.pinned)
        result = retired_candidate_pr(result, channels)
    elif args.pinned:
        say("error: a plan pinned to a cut SHA is a dry run only")
        return 1
    else:
        result = retired_candidate_pr(
            poll("main tip CI", lambda: plan(get, args.version, auto=args.auto, tip=args.tip), args.wait), channels
        )
        lines = []
        if result["phase"] == "refused":
            say(f"error: {result['reason']}")
            return 1
    say(("dry run: " if args.dry_run else "") + result["reason"])
    for line in lines:
        say("  " + line)
    output({k: v for k, v in result.items() if k != "reason"} | {"previous": result["previous"] or newest_final(get)})
    return 0


def cmd_scope(args: argparse.Namespace) -> int:
    """Check the prepared release commit and its notes."""
    head = verify_scope(args.repo.resolve(), args.base, args.version)
    audit_notes(args.repo.resolve(), args.previous, args.base, args.version)
    say(f"ok   release commit {head[:9]}: only release files, notes name every commit since v{args.previous}")
    output({"head": head})
    return 0


def cmd_need_token(_: argparse.Namespace) -> int:
    """Refuse a real release early when the owner's token is not configured (HAS_RELEASE_TOKEN from the workflow)."""
    if os.environ.get("HAS_RELEASE_TOKEN") == "true":
        return 0
    say(f"error: {NO_RELEASE_IDENTITY}")
    return 1


def cmd_freeze_sync(_: argparse.Namespace) -> int:
    """Post the freeze check on every open PR."""
    freeze_sync(get, post_check)
    return 0


def cmd_freeze_pr(args: argparse.Namespace) -> int:
    """The freeze verdict of one PR, as the exit code."""
    passes, text = freeze_of_pr(get, args.pr)
    say(text)
    return 0 if passes else 1


def cmd_candidate(args: argparse.Namespace) -> int:
    """Wait for and verify the candidate CI; a dry run reads the version's release PR once and writes nothing."""
    if args.dry_run:
        good, lines = dry_candidate(get, args.version, args.cut_sha)
        for line in lines:
            say(line)
        return 0 if good else 1
    if args.pr is None:
        say("error: candidate needs --pr")
        return 1
    evidence = poll("candidate CI", lambda: verify_candidate(get, args.pr, args.version), args.wait)
    attempt = (evidence.get("evidence") or {}).get("run_attempt", 1)
    say(f"ok   candidate run {evidence['run_id']} on {evidence['head'][:9]}: full, attempt {attempt}")
    output({"run_id": str(evidence["run_id"]), "head": evidence["head"], "tree": evidence["tree"]})
    return 0


def cmd_merge(args: argparse.Namespace) -> int:
    """Merge the verified release PR as the release identity.

    Raises:
        ChainError: The merge would run outside the first attempt or could not be verified.
    """
    token = os.environ.get("RELEASE_TOKEN", "")
    if not token:
        say(f"error: {NO_RELEASE_IDENTITY}")
        return 1
    chain_run = os.environ.get("GITHUB_RUN_ID", "")
    if not re.fullmatch(r"[1-9][0-9]*", chain_run) or os.environ.get("GITHUB_RUN_ATTEMPT") != "1":
        msg = "the release merge and its defer-Latest receipt must be from the chain's first attempt"
        raise ChainError(msg)
    if refusal := rc_release_pr_refusal(args.version, os.environ.get("RELEASE_CHANNELS", "")):
        say(f"error: {refusal}")
        return 1
    proof = (args.candidate_head, args.candidate_tree, args.candidate_run)
    sha = poll(
        "required checks", lambda: merge(get, args.pr, args.version, token, proof, chain_run=chain_run), args.wait
    )
    say(f"ok   merged release commit {sha[:9]}")
    output({"sha": sha})
    return 0


def cmd_mark_tail(args: argparse.Namespace) -> int:
    """Mark the exact head of the release PR before the candidate workflow proceeds.

    Raises:
        ChainError: The PR cannot be verified or GitHub could not confirm the status.
    """
    head = pr_of(get, args.pr, args.version)["head"]["sha"]
    mark_tail(get, head)
    say(f"ok   release tail required before Latest for {head[:9]}")
    return 0


def cmd_probe(args: argparse.Namespace) -> int:
    """The token probe of a dry run (workflow job "Token probe")."""
    token = os.environ.get("RELEASE_TOKEN", "")
    if not token:
        say(f"error: {NO_RELEASE_IDENTITY}")
        return 1
    good, lines = probe(get, run, args.repo.resolve(), token)
    for line in lines:
        say(line)
    return 0 if good else 1


def cmd_core_published(args: argparse.Namespace) -> int:
    """Supply the exact tag wheel URL after PyPI publication (for `--github-only` the GitHub release) is verified."""
    version = args.version
    poll("Core publication", lambda: published_core_wheel(get, version, github_only=args.github_only), args.wait)
    output(
        {
            "wheel_url": f"https://github.com/{REPOSITORY}/releases/download/v{version}/heinzel-{version}-py3-none-any.whl"
        }
    )
    return 0


def run_succeeded(read: Callable[[str], Any], run_id: str) -> None:
    """Whether the workflow run a step dispatched has succeeded, by the run alone.

    Never by its list of jobs, as `gh run watch` asks: GitHub answers 404 for the jobs of a run it made seconds ago
    (v0.9.99rc73). An answer that says nothing about the run is no verdict on it either; the deadline ends that wait.

    Raises:
        Wait: The run goes on, or GitHub does not show it.
        ChainError: The run ended without success.
    """
    try:
        state = read(f"actions/runs/{run_id}") or {}
    except ChainError as exc:
        raise Wait(str(exc)) from exc
    url = f"https://github.com/{REPOSITORY}/actions/runs/{run_id}"
    if state.get("status") != "completed":
        msg = f"{url} is {state.get('status') or 'not readable'}"
        raise Wait(msg)
    if state.get("conclusion") != "success":
        msg = f"{url} ended {state.get('conclusion')}"
        raise ChainError(msg)


def cmd_run_succeeded(args: argparse.Namespace) -> int:
    """Wait for a workflow run of this repository; red when it did not succeed."""
    poll("run", lambda: run_succeeded(get, args.run), args.wait)
    say(f"ok   run {args.run} succeeded")
    return 0


def compose_failure(read_plugins: Callable[[str], Any], run_id: str) -> str:
    """The failed jobs, steps and reasons of one plugins compose run, as one line ("" when none is named)."""
    jobs = (read_plugins(f"actions/runs/{run_id}/jobs") or {}).get("jobs") or []
    failed = []
    for job in jobs:
        if job.get("conclusion") not in {"failure", "timed_out", "cancelled"}:
            continue
        steps = [s.get("name", "") for s in job.get("steps") or [] if s.get("conclusion") == "failure"]
        failed.append(
            (f"{job.get('name', '?')}: {', '.join(steps)}" if steps else str(job.get("name", "?")))
            + f" [{job_errors(read_plugins, job) or NO_CAUSE}]"
        )
    return "; ".join(failed)


def watched_snapshot(  # noqa: PLR0913 - the snapshot inputs, the compose run it watches and a clock
    read: Callable[[str], Any],
    read_app: Callable[[str], dict[str, Any] | None],
    read_plugins: Callable[[str], Any],
    version: str,
    *,
    fetch: Callable[[str], bytes],
    compose_run: str,
    clock: Callable[[], float] = time.monotonic,
) -> Callable[[], dict[str, str]]:
    """The snapshot step, failing fast with the named cause when the compose run this tail dispatched cannot deliver.

    A compose run that ended without success never publishes app-vX.Y.Z(rcN): waiting for it is a silent hour
    (v0.9.99rc1). A successful run gets COMPOSE_GRACE seconds for its release to become readable.
    """
    succeeded: list[float] = []

    def step() -> dict[str, str]:
        try:
            return snapshot(read, read_app, version, fetch)
        except Wait as exc:
            if not compose_run or "composed" not in str(exc):
                raise
            url = f"https://github.com/{PLUGINS}/actions/runs/{compose_run}"
            state = read_plugins(f"actions/runs/{compose_run}") or {}
            if state.get("status") != "completed":
                msg = f"{exc}; compose run {url} is {state.get('status') or 'not readable'}"
                raise Wait(msg) from exc
            if state.get("conclusion") != "success":
                cause = compose_failure(read_plugins, compose_run)
                msg = (
                    f"compose of v{version} ended {state.get('conclusion')} ({cause or NO_CAUSE}): "
                    f"app-v{version} will not be published by this tail. Read {url}, fix the composition, then "
                    "dispatch the tail again"
                )
                raise ChainError(msg) from exc
            succeeded.append(clock())
            if succeeded[-1] - succeeded[0] > COMPOSE_GRACE:
                msg = f"compose run {url} succeeded but {exc} after {COMPOSE_GRACE} s: the compose published no app"
                raise ChainError(msg) from exc
            raise

    return step


def cmd_snapshot(args: argparse.Namespace) -> int:
    """Wait for and bind the published bytes; the profile's URL is the one an rc's candidate acceptance binds."""
    step = watched_snapshot(
        get, get_app, lambda path: get(path, repo=PLUGINS), args.version, fetch=fetch, compose_run=args.compose_run
    )
    bound = poll("release bytes", step, args.wait)
    output(
        {**bound, "profile_url": f"https://github.com/{PLUGINS}/releases/download/app-v{args.version}/standard.json"}
    )
    return 0


def cmd_wait_older(args: argparse.Namespace) -> int:
    """Wait for older tails in the read-only job, outside the shared writer queue."""
    vkey(args.version)
    poll("older release", lambda: older_open(get, args.version), args.wait)
    return 0


def cmd_tail_retry(args: argparse.Namespace) -> int:
    """Permit a fresh tail after a transient failure, never to supersede a rejection (ADR 0172) or repeat a failure.

    Raises:
        ChainError: The version, published release, asset list or marker could not be verified.
    """
    version = args.version
    if not VERSION.fullmatch(version):
        msg = "invalid release version"
        raise ChainError(msg)
    release = release_of(get, version)
    assets = release and release.get("assets")
    if (
        not release
        or not isinstance(assets, list)
        or not assets
        or not all(isinstance(asset, dict) and isinstance(asset.get("name"), str) and asset["name"] for asset in assets)
    ):
        msg = f"cannot read the published assets of v{version}; refusing automatic retry"
        raise ChainError(msg)
    found = marker_of(release)
    if found is not None and not found["accepted"]:
        say(f"v{version} was rejected; only a person can supersede its rejection after main advances")
        output({"retry": "false"})
    elif failure := repeated_failure(get, version, int(os.environ.get("GITHUB_RUN_ID") or 0)):
        annotate(f"v{version}: two tails in a row failed for the same reason, so no third starts by itself: {failure}")
        output({"retry": "false", "stopped": f"stopped, the same failure twice: {failure}"})
    else:
        # No marker yet, or an accepted release whose remaining bookkeeping failed.
        output({"retry": "true"})
    return 0


def cmd_newest_accepted(_: argparse.Namespace) -> int:
    """Name the newest accepted release and its acceptance run, read-only."""
    version, run_id, lines = newest_accepted(get)
    for line in lines:
        say(line)
    output({"version": version, "acceptance_run": str(run_id)})
    return 0


def latest_stays_final(version: str, read: Callable[[str], Any], read_plugins: Callable[[str], Any]) -> None:
    """For a release candidate, before its marker: Core's Latest and the plugins app's Latest must both be finals.

    Acceptance proves an rc as a candidate, so the case that proves the public commands install a final is skipped;
    this is the check that the rc (or its app) did not become what stable users get.

    Raises:
        ChainError: Either Latest is not a final (fail closed, no marker).
    """
    if not is_candidate(read, version):
        return
    for name, prefix, answer in (
        ("Core", "v", read("releases/latest")),
        ("app", "app-v", read_plugins("releases/latest")),
    ):
        tag = answer.get("tag_name") if isinstance(answer, dict) else None
        found = tag.removeprefix(prefix) if isinstance(tag, str) and tag.startswith(prefix) else ""
        if not FINAL.fullmatch(found) or found == version:
            msg = (
                f"the {name} Latest release is {tag!r}, not a final {prefix}X.Y.Z: stable users would get a "
                f"pre-release; no marker for v{version} until Latest is a final again"
            )
            raise ChainError(msg)
    say(f"ok   Core and app Latest are finals; v{version} stays a pre-release")


def latest_unless_rc(version: str, snap: dict[str, str], *, dry: bool = False) -> None:
    """After an accepted marker: a final goes Latest; a release candidate never does (its channel may take it)."""
    if is_candidate(get, version):
        say(f"{'dry ' if dry else 'ok  '} v{version} is a release candidate: marker only, never Latest")
        return
    if dry:
        promote(get, version, snap, dry=True)
    else:
        promote(get, version, snap)


def cmd_verdict(args: argparse.Namespace) -> int:
    """Judge the receipts, then the marker, then Latest.

    Raises:
        ChainError: An older tail is pending, published bytes changed, or fresh acceptance rejects an existing marker.
    """
    snap = {"version": args.version, "wheel_sha256": args.wheel_sha256, "profile_sha256": args.profile_sha256}
    good, lines = judge(args.receipts, snap, args.run_id, args.attempt, candidate=is_candidate(get, args.version))
    for line in lines:
        say("  " + line)
    say(f"{'ACCEPTED' if good else 'NOT ACCEPTED'} {args.version} (run {args.run_id})")
    if args.dry_run:
        try:
            older_open(get, args.version)
        except Wait as exc:
            say(f"dry  would wait: {exc}")
        latest_unless_rc(args.version, snap, dry=True)
        return 0 if good else 1
    published = snapshot(get, get_app, args.version, fetch)
    if any(published.get(name) != expected for name, expected in snap.items()):
        msg = "the current published wheel or profile differs from the acceptance snapshot"
        raise ChainError(msg)
    older_open(get, args.version)
    latest_stays_final(args.version, get, lambda path: get(path, repo=PLUGINS))
    if has_marker(release_of(get, args.version)):
        if not good:
            msg = "fresh acceptance rejected; an existing marker cannot authorize Latest"
            raise ChainError(msg)
        if existing_marker(get, args.version)[0].get("accepted") is False:
            supersede_marker(get, args.version, marker(args.version, args.run_id, good, snap), snap)
            say(f"ok   acceptance marker on v{args.version}: accepted, superseding the kept rejection")
            latest_unless_rc(args.version, snap)
            return 0
        resume_marker(get, args.version, snap)
        say(f"ok   authenticated accepted marker on v{args.version}")
        latest_unless_rc(args.version, snap)
        return 0
    publish_marker(get, args.version, marker(args.version, args.run_id, good, snap))
    say(f"ok   acceptance marker on v{args.version}: {'accepted' if good else 'not accepted'}")
    if not good:
        return 1
    latest_unless_rc(args.version, snap)
    return 0


COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "plan": cmd_plan,
    "scope": cmd_scope,
    "freeze-sync": cmd_freeze_sync,
    "need-token": cmd_need_token,
    "freeze-pr": cmd_freeze_pr,
    "candidate": cmd_candidate,
    "merge": cmd_merge,
    "mark-tail": cmd_mark_tail,
    "core-published": cmd_core_published,
    "run-succeeded": cmd_run_succeeded,
    "snapshot": cmd_snapshot,
    "wait-older": cmd_wait_older,
    "probe": cmd_probe,
    "tail-retry": cmd_tail_retry,
    "newest-accepted": cmd_newest_accepted,
    "verdict": cmd_verdict,
}


def annotate(text: str) -> None:
    """Say an error; in Actions also as an annotation, from which the next tail and the plugins read the reason."""
    say(f"error: {text}")
    if os.environ.get("GITHUB_ACTIONS") == "true":
        say("::error::" + text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A"))


def main(argv: list[str] | None = None) -> int:
    """Run one chain step; a refusal prints its reason and exits 1."""
    args = parser().parse_args(argv)
    try:
        return COMMANDS[args.command](args)
    except ChainError as exc:
        annotate(str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
