# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Automatic failed-jobs reruns of CI runs: infrastructure, slow machines, a candidate's KNOWN flakes (ADR 0172).

  release_rerun.py decide --run ID [--apply]   read one CI run and say whether to rerun; --apply reruns
  release_rerun.py check                       validate .github/known-flakes.toml (exit 1 on any invalid entry)

An infrastructure failure is rerun on any branch, on attempts 1 and 2: GitHub never gave the job a runner, or only a
step that fetches or stores something from GitHub (set up, checkout, artifact upload or download) failed, so no code of
the run was judged. A rerun counts (owner decision 2026-12-02).

A run on main in which at most MAIN_JOBS jobs failed for any other reason is rerun once, on attempt 1: a red main
stops every merge, and a test that fails twice is a real failure (owner decision 2026-12-03). Wider failures stay red.

A run on any branch but a release one whose other failed jobs only ran out of their session time is rerun once, on
attempt 1: every failed step ended with "session-timeout: N sec exceeded" and the job's log names no failing test. The
machine was too slow, and the tests that did run passed. Every test must still pass within the same limit on the
second attempt, so a change that makes the tests too slow stays red.

A candidate with any other failure is rerun only when all of these hold: the run is CI (`.github/workflows/ci.yml`) on
a `release/v*` branch, it completed with `failure` on attempt 1, and every failed job of attempt 1 other than the `CI
OK` aggregate matches an in-date registry entry by job name and by the entry's signature in that job's log, and every
failing test node id the log's pytest summary names is listed in the entry's `tests`. A failed job that may never be
rerun automatically (the candidate source, the quarantine registry) or an UNKNOWN failure keeps the red run for a
person. That rerun makes attempt 2; scripts/release_candidate.py accepts up to MAX_ATTEMPTS.

Registry entries (`[[known]]`): `match` (exact job name or an fnmatch pattern), `signature` (a regular expression found
in the failed job's log), `tests` (the pytest node ids that may fail; required when the job runs pytest), `bead`
(the flaky bead), `added` and `until` (at most KNOWN_DAYS later), `note`. An entry
past `until` matches nothing; a malformed registry refuses every rerun.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / ".github" / "known-flakes.toml"
REPOSITORY = "helmut-hoffer-von-ankershoffen/heinzel"
WORKFLOW = ".github/workflows/ci.yml"
BRANCH = re.compile(r"release/v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:rc[1-9][0-9]*)?")
"""A release PR's branch: release/vX.Y.Z or release/vX.Y.ZrcN (N from 1)."""
BEAD = re.compile(r"(?:heinzel-management-)?[a-z0-9]{2,6}")  # as sm's KNOWN registry (known_failures.BEAD_ID)
KNOWN_DAYS = 7
MAX_ENTRIES = 16
MAX_SIGNATURE = 200
LOG_BYTES = 4 << 20  # the tail of a job log a signature is searched in
LOG_COLOR = re.compile(r"\x1b\[[0-9;:]*m")  # SGR styling, e.g. pytest's red FAILED markers
LOG_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")  # everything but tabs and newlines
FIELDS = frozenset({"match", "signature", "bead", "added", "until", "note", "tests"})
# pytest's short summary names each failing test; a job whose log names any must have every one listed.
FAILED_NODE = re.compile(r"^(?:\S+\s+)?(?:FAILED|ERROR) (tests/[^\s:]+\.py::\S+)", re.MULTILINE)
NODE = re.compile(r"tests/[A-Za-z0-9_/]+\.py::\S+")
FAILED = frozenset({"failure", "timed_out", "cancelled", "startup_failure"})
AGGREGATES = frozenset({"CI OK"})
NEVER = frozenset({"Release candidate source", "Quarantine registry"})
MAIN_JOBS = 2
"""More failed jobs than this on main are a broken commit, not a stray failure."""
MAX_JOBS = 1000
JOBS_PAGE = 30  # as in scripts/release_candidate.py, where the reason is
AUTO_ATTEMPTS = 1  # automatic reruns of a known flake per candidate run
INFRA_ATTEMPTS = 2  # automatic reruns of an infrastructure failure per run: the publisher's limit leaves exactly these
NO_RUNNER = "was not acquired by Runner"  # GitHub's annotation on a job no hosted runner ever took
# The session cap of tests/conftest.py, as pytest prints it with workers and without.
OUT_OF_TIME = re.compile(r"!{3,} (?:xdist\.dsession\.Interrupted: )?session-timeout: [\d.]+ sec exceeded !{3,}")
STEP_FAILED = "##[error]Process completed with exit code"
COMMAND_FAILED = re.compile(r"^(?:\S+ )?✗ ", re.MULTILINE)  # scripts/steps.py marks each failed command of a step
TEST_FAILED = re.compile(
    r"\b(?:TEST|E2E) failure |^(?:\S+\s+)?(?:FAILED|ERROR) |\b[1-9]\d* (?:failed|errors?)\b", re.MULTILINE
)
FETCH_STEPS = (
    "Set up job",
    "Run actions/checkout@",
    "Run actions/download-artifact@",
    "Run actions/upload-artifact@",
    "Upload Heinzel Notifier",  # the Mac job's named artifact uploads
    "Upload the release candidate's Mac app",
)


def _candidate_attempts() -> int:
    """The publisher's limit, read from the checked-out scripts/release_candidate.py.

    Raises:
        ImportError: The sibling script cannot be loaded.
    """
    spec = importlib.util.spec_from_file_location("_rerun_candidate", Path(__file__).with_name("release_candidate.py"))
    if spec is None or spec.loader is None:
        msg = "cannot load scripts/release_candidate.py"
        raise ImportError(msg)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    # A publisher that predates reruns (no MAX_ATTEMPTS) accepts attempt 1 only: then no automatic rerun.
    return int(getattr(module, "MAX_ATTEMPTS", 1))


class RegistryError(ValueError):
    """The registry breaks a rule; no rerun happens."""

    def __init__(self, problems: Sequence[str]) -> None:
        """Every broken rule, one per line."""
        super().__init__("\n".join(problems))


@dataclass(frozen=True)
class Entry:
    """One known flake."""

    match: str
    signature: re.Pattern[str]
    bead: str
    until: dt.date
    tests: frozenset[str] = frozenset()

    def covers(self, job: str, log: str) -> bool:
        """The job's name and its log both match."""
        return fnmatch.fnmatchcase(job, self.match) and self.signature.search(log) is not None


@dataclass(frozen=True)
class Decision:
    """Whether to rerun, why, and which bead covers each failed job."""

    rerun: bool
    reason: str
    known: dict[str, str]

    def json(self) -> str:
        """One line for the log and the step output."""
        return json.dumps({"rerun": self.rerun, "reason": self.reason, "known": self.known}, sort_keys=True)


def _date(value: object, field: str, problems: list[str]) -> dt.date | None:
    if isinstance(value, dt.date) and not isinstance(value, dt.datetime):
        return value
    problems.append(f"{field} must be a TOML date")
    return None


def _signature(value: object, where: str, problems: list[str]) -> re.Pattern[str] | None:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_SIGNATURE:
        problems.append(f"{where}: signature must be a regular expression of at most {MAX_SIGNATURE} characters")
        return None
    try:
        return re.compile(value)
    except re.error:
        problems.append(f"{where}: signature is no regular expression")
        return None


def _entry(row: object, where: str, today: dt.date, problems: list[str]) -> Entry | None:
    """One valid in-date entry, None when it is out of date or broken (then `problems` says why)."""
    required = {"match", "signature", "bead", "added", "until"}
    if not isinstance(row, dict) or set(row) - FIELDS or not required <= set(row):
        problems.append(f"{where}: needs match, signature, bead, added and until, and nothing but note besides")
        return None
    before = len(problems)
    added = _date(row["added"], f"{where} added", problems)
    until = _date(row["until"], f"{where} until", problems)
    if not isinstance(row["bead"], str) or not BEAD.fullmatch(row["bead"]):
        problems.append(f"{where}: bead is no bead id")
    if not isinstance(row["match"], str) or not row["match"].strip():
        problems.append(f"{where}: match names no job")
    pattern = _signature(row["signature"], where, problems)
    if added and until and not added <= until <= added + dt.timedelta(days=KNOWN_DAYS):
        problems.append(f"{where}: until must be within {KNOWN_DAYS} days after added")
    if added and added > today:
        problems.append(f"{where}: added in the future")
    tests = row.get("tests", [])
    if not isinstance(tests, list) or not all(isinstance(test, str) and NODE.fullmatch(test) for test in tests):
        problems.append(f"{where}: tests must be a list of pytest node ids")
    if len(problems) > before or pattern is None or until is None or today > until:
        return None
    return Entry(row["match"], pattern, row["bead"], until, frozenset(tests))


def load_registry(text: str, today: dt.date) -> list[Entry]:
    """The in-date entries of the registry.

    Raises:
        RegistryError: Any entry is malformed, too long-lived or added in the future.
    """
    try:
        rows = tomllib.loads(text).get("known", [])
    except tomllib.TOMLDecodeError as exc:
        raise RegistryError([f"unreadable registry: {exc}"]) from exc
    if not isinstance(rows, list) or len(rows) > MAX_ENTRIES:
        raise RegistryError([f"known must be a list of at most {MAX_ENTRIES} entries"])
    problems: list[str] = []
    entries = [_entry(row, f"entry {number}", today, problems) for number, row in enumerate(rows, 1)]
    if problems:
        raise RegistryError(problems)
    return [entry for entry in entries if entry is not None]


def refuse(reason: str, known: dict[str, str] | None = None) -> Decision:
    """No automatic rerun."""
    return Decision(rerun=False, reason=reason, known=known or {})


def _not_rerunnable(run: dict[str, Any], jobs: list[dict[str, Any]]) -> str | None:
    """Why this run is no failed CI run with an automatic attempt left, or None."""
    attempt = run.get("run_attempt")
    if run.get("path") != WORKFLOW:
        return "not a CI run"
    if type(attempt) is not int or not 1 <= attempt <= INFRA_ATTEMPTS:
        return f"attempt {attempt}: only attempts 1 to {INFRA_ATTEMPTS} are rerun automatically"
    if run.get("status") != "completed" or run.get("conclusion") not in {"failure", "cancelled"}:
        return f"run is {run.get('status')}/{run.get('conclusion')}, not a failure"
    if any(job.get("run_attempt") != attempt or job.get("run_id") != run.get("id") for job in jobs):
        return f"the job inventory is not attempt {attempt} of this run"
    return None


def infrastructure(job: dict[str, Any], notes_of: Callable[[int], Sequence[str]]) -> str | None:
    """Why this failed job judged nothing of the run's code, or None."""
    steps = job.get("steps") or []
    broken = [str(step.get("name")) for step in steps if step.get("conclusion") in FAILED]
    if broken:
        return "a fetch step failed" if all(name.startswith(FETCH_STEPS) for name in broken) else None
    if not steps and any(NO_RUNNER in note for note in notes_of(int(job["id"]))):
        return "no runner"
    return None


def out_of_time(job: dict[str, Any], log: str) -> bool:
    """Whether every failed step of this job is a test session that ran out of its time and named no failing test."""
    broken = [step for step in job.get("steps") or [] if step.get("conclusion") in FAILED]
    ended = len(OUT_OF_TIME.findall(log))
    return (
        job.get("conclusion") == "failure"
        and 0 < ended == len(broken) == log.count(STEP_FAILED)
        and len(COMMAND_FAILED.findall(log)) <= ended
        and not TEST_FAILED.search(log)
    )


def _slow_machine(run: dict[str, Any], failed: list[dict[str, Any]], log_of: Callable[[int], str]) -> bool:
    """Whether a first attempt, not a release's, failed only because its machine was too slow."""
    return (
        run.get("run_attempt") == 1
        and run.get("conclusion") == "failure"
        and not str(run.get("head_branch", "")).startswith("release/")
        and all(out_of_time(job, log_of(int(job["id"]))) for job in failed)
    )


def _not_a_known_candidate(run: dict[str, Any], failed: list[dict[str, Any]]) -> str | None:
    """Why these failures, which are not infrastructure, may not be matched against the known flakes, or None."""
    if not BRANCH.fullmatch(str(run.get("head_branch", ""))):
        return "not a release candidate, and not every failure is infrastructure"
    if run.get("run_attempt") != 1:
        return f"attempt {run.get('run_attempt')}: a known flake is rerun on attempt 1 only"
    if never := sorted(str(job.get("name")) for job in failed if job.get("name") in NEVER):
        return f"never rerun automatically: {', '.join(never)}"
    return None


def _stray_main_failure(run: dict[str, Any], failed: list[dict[str, Any]]) -> bool:
    """Whether main's first attempt failed in so few jobs that one rerun is due."""
    return (
        run.get("head_branch") == "main"
        and run.get("run_attempt") == 1
        and run.get("conclusion") == "failure"
        and len(failed) <= MAIN_JOBS
        and not any(job.get("name") in NEVER for job in failed)
    )


def _rerun_without_an_entry(
    run: dict[str, Any], infra: dict[str, str], failed: list[dict[str, Any]], log_of: Callable[[int], str]
) -> str:
    """Why this run is rerun whatever the registry says: INFRA explains some failed jobs, FAILED are the others."""
    names = ", ".join(sorted(str(job.get("name")) for job in failed))
    if not failed:
        return f"every failure is infrastructure: {', '.join(f'{name}: {why}' for name, why in sorted(infra.items()))}"
    if _stray_main_failure(run, failed):
        return f"main's first attempt, rerun once: {names}"
    if _slow_machine(run, failed, log_of):
        return f"out of time without a failing test, rerun once: {names}"
    return ""


def decide(
    run: dict[str, Any],
    jobs: list[dict[str, Any]],
    entries: list[Entry],
    log_of: Callable[[int], str],
    notes_of: Callable[[int], Sequence[str]] = lambda _job: (),
) -> Decision:
    """The rerun decision for the latest attempt, with complete job logs from log_of."""
    if (why := _not_rerunnable(run, jobs)) is not None:
        return refuse(why)
    failed = [job for job in jobs if job.get("conclusion") in FAILED and job.get("name") not in AGGREGATES]
    if not failed:
        return refuse("no failed job besides the aggregate: a person looks")
    infra = {str(job.get("name")): why for job in failed if (why := infrastructure(job, notes_of)) is not None}
    failed = [job for job in failed if str(job.get("name")) not in infra]
    if reason := _rerun_without_an_entry(run, infra, failed, log_of):
        return Decision(rerun=True, reason=reason, known={})
    if why := _not_a_known_candidate(run, failed):
        return refuse(why)
    known: dict[str, str] = {}
    unknown: list[str] = []
    for job in failed:
        name = str(job.get("name"))
        candidates = [entry for entry in entries if fnmatch.fnmatchcase(name, entry.match)]
        log = log_of(int(job["id"])) if candidates else ""
        tail = log[-LOG_BYTES:]
        covering = [entry for entry in candidates if entry.covers(name, tail)]
        nodes = set(FAILED_NODE.findall(log))
        listed = set().union(*(entry.tests for entry in covering)) if covering else set()
        if not covering or not nodes <= listed:
            unknown.append(name)
        else:
            known[name] = covering[0].bead
    if unknown:
        return refuse(f"UNKNOWN failure: {', '.join(sorted(unknown))}", known)
    beads = ", ".join(f"{name}=KNOWN({bead})" for name, bead in sorted(known.items()))
    return Decision(rerun=True, reason=f"every failure is a known flake: {beads}", known=known)


def gh_api(path: str, *, method: str = "GET", raw: bool = False) -> object:
    """One GitHub API call with the job's token.

    Raises:
        RuntimeError: gh failed.
    """
    argv = ["gh", "api", "--method", method, f"repos/{REPOSITORY}/{path}"]
    raw_job_log = raw and method == "GET" and re.fullmatch(r"actions/jobs/[0-9]+/logs", path) is not None
    if raw_job_log:
        # gh guards terminal output, but the job log stays in the captured pipe for classification.
        argv.append("--allow-escape-sequences")
    done = subprocess.run(argv, capture_output=True, text=True, check=False, timeout=120)  # noqa: S603 - fixed tool
    if raw_job_log and done.returncode and done.stderr.partition("\n")[0] == "unknown flag: --allow-escape-sequences":
        # An older gh rejects the flag before making the request.
        done = subprocess.run(argv[:-1], capture_output=True, text=True, check=False, timeout=120)  # noqa: S603
    if done.returncode:
        detail = done.stderr.strip()[-300:]
        if raw_job_log:
            detail = ascii(detail)[1:-1]
        msg = f"gh api {path} exited {done.returncode}: {detail}"
        raise RuntimeError(msg)
    if raw:
        return done.stdout
    return json.loads(done.stdout) if done.stdout.strip() else {}


def attempt_jobs(get: Callable[[str], Any], run_id: int, attempt: int = 1) -> list[dict[str, Any]]:
    """Every job of one attempt (bounded pages).

    Raises:
        RuntimeError: The inventory is incomplete.
    """
    jobs: list[dict[str, Any]] = []
    for page in range(1, math.ceil(MAX_JOBS / JOBS_PAGE) + 1):
        data = get(f"actions/runs/{run_id}/attempts/{attempt}/jobs?per_page={JOBS_PAGE}&page={page}")
        rows = data.get("jobs", []) if isinstance(data, dict) else []
        jobs += rows
        if len(jobs) >= int(data.get("total_count", 0)) or not rows:
            break
    if not 0 < len(jobs) <= MAX_JOBS or len(jobs) != int(data.get("total_count", -1)):
        msg = f"incomplete attempt-{attempt} job inventory"
        raise RuntimeError(msg)
    return jobs


def run_decision(run_id: int, *, apply: bool, today: dt.date, get: Callable[..., Any] = gh_api) -> Decision:
    """Read the run, decide and, with apply, rerun its failed jobs.

    Raises:
        RuntimeError: An automatic rerun would leave no attempt for a person, or the job log cannot be read safely.
    """
    if _candidate_attempts() <= INFRA_ATTEMPTS:
        msg = "an automatic rerun would use the publisher's last attempt"
        raise RuntimeError(msg)
    entries = load_registry(REGISTRY.read_text(encoding="utf-8"), today) if REGISTRY.exists() else []
    run = get(f"actions/runs/{run_id}")
    attempt = run.get("run_attempt")
    jobs = attempt_jobs(get, run_id, attempt if type(attempt) is int else 1)

    def notes_of(job: int) -> list[str]:
        rows = get(f"check-runs/{job}/annotations?per_page=50")
        return [str(row.get("message", "")) for row in rows] if isinstance(rows, list) else []

    def log_of(job: int) -> str:
        log = LOG_COLOR.sub("", str(get(f"actions/jobs/{job}/logs", raw=True)))
        if LOG_CONTROL.search(log):
            msg = f"job {job} log contains unsupported control characters"
            raise RuntimeError(msg)
        return log

    decision = decide(run, jobs, entries, log_of, notes_of)
    if decision.rerun and apply:
        get(f"actions/runs/{run_id}/rerun-failed-jobs", method="POST")
    return decision


def main(argv: Sequence[str] | None = None) -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("decide")
    one.add_argument("--run", type=int, required=True)
    one.add_argument("--apply", action="store_true")
    sub.add_parser("check")
    args = parser.parse_args(argv)
    today = dt.datetime.now(dt.UTC).date()
    try:
        if args.command == "check":
            entries = load_registry(REGISTRY.read_text(encoding="utf-8"), today) if REGISTRY.exists() else []
            print(f"ok   {len(entries)} in-date known flake(s)")
            return 0
        decision = run_decision(args.run, apply=args.apply, today=today)
    except RegistryError as exc:
        print(f"error: known-flake registry:\n{exc}", file=sys.stderr)
        return 1
    except (RuntimeError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(decision.json())
    verb = "rerun its failed jobs" if decision.rerun and args.apply else "no automatic rerun"
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf-8") as stream:
            stream.write(f"Release candidate run {args.run}: {verb}. {decision.reason}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
