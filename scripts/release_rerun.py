# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""One automatic failed-jobs rerun of a release candidate whose every failure is a KNOWN flake (ADR 0172).

  release_rerun.py decide --run ID [--apply]   read the release PR's CI run and say whether to rerun; --apply reruns
  release_rerun.py check                       validate .github/known-flakes.toml (exit 1 on any invalid entry)

The candidate is rerun only when all of these hold: the run is CI (`.github/workflows/ci.yml`) on a `release/v*`
branch, it completed with `failure` on attempt 1, and every failed job of attempt 1 other than the `CI OK` aggregate
matches an in-date registry entry by job name and by the entry's signature in that job's log, and every failing test
node id the log's pytest summary names is listed in the entry's `tests`. A failed job that may
never be rerun automatically (the candidate source, the quarantine registry) or an UNKNOWN failure keeps the red run
for a person. The rerun makes attempt 2; scripts/release_candidate.py accepts up to MAX_ATTEMPTS, so attempt 3 stays a
person's decision.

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
BRANCH = re.compile(r"release/v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
BEAD = re.compile(r"(?:heinzel-management-)?[a-z0-9]{2,6}")  # as sm's KNOWN registry (known_failures.BEAD_ID)
KNOWN_DAYS = 7
MAX_ENTRIES = 16
MAX_SIGNATURE = 200
LOG_BYTES = 4 << 20  # the tail of a job log a signature is searched in
FIELDS = frozenset({"match", "signature", "bead", "added", "until", "note", "tests"})
# pytest's short summary names each failing test; a job whose log names any must have every one listed.
FAILED_NODE = re.compile(r"^(?:\S+\s+)?(?:FAILED|ERROR) (tests/[^\s:]+\.py::\S+)", re.MULTILINE)
NODE = re.compile(r"tests/[A-Za-z0-9_/]+\.py::\S+")
FAILED = frozenset({"failure", "timed_out", "cancelled", "startup_failure"})
AGGREGATES = frozenset({"CI OK"})
NEVER = frozenset({"Release candidate source", "Quarantine registry"})
AUTO_ATTEMPTS = 1  # automatic reruns per candidate run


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


def _not_candidate(run: dict[str, Any], jobs: list[dict[str, Any]]) -> str | None:
    """Why this run is no failed attempt 1 of a release candidate, or None."""
    if run.get("path") != WORKFLOW or not BRANCH.fullmatch(str(run.get("head_branch", ""))):
        return "not a release candidate CI run"
    if run.get("run_attempt") != 1:
        return f"attempt {run.get('run_attempt')}: only attempt 1 is rerun automatically"
    if run.get("status") != "completed" or run.get("conclusion") != "failure":
        return f"run is {run.get('status')}/{run.get('conclusion')}, not a failure"
    if any(job.get("run_attempt") != 1 or job.get("run_id") != run.get("id") for job in jobs):
        return "the job inventory is not attempt 1 of this run"
    return None


def decide(
    run: dict[str, Any], jobs: list[dict[str, Any]], entries: list[Entry], log_of: Callable[[int], str]
) -> Decision:
    """The rerun decision for one completed CI run and its attempt-1 jobs."""
    if (why := _not_candidate(run, jobs)) is not None:
        return refuse(why)
    failed = [job for job in jobs if job.get("conclusion") in FAILED and job.get("name") not in AGGREGATES]
    if not failed:
        return refuse("no failed job besides the aggregate: a person looks")
    if never := sorted(str(job.get("name")) for job in failed if job.get("name") in NEVER):
        return refuse(f"never rerun automatically: {', '.join(never)}")
    known: dict[str, str] = {}
    unknown: list[str] = []
    for job in failed:
        name = str(job.get("name"))
        candidates = [entry for entry in entries if fnmatch.fnmatchcase(name, entry.match)]
        log = log_of(int(job["id"])) if candidates else ""
        covering = [entry for entry in candidates if entry.covers(name, log)]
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
    done = subprocess.run(argv, capture_output=True, text=True, check=False, timeout=120)  # noqa: S603 - fixed tool
    if done.returncode:
        msg = f"gh api {path} exited {done.returncode}: {done.stderr.strip()[-300:]}"
        raise RuntimeError(msg)
    if raw:
        return done.stdout
    return json.loads(done.stdout) if done.stdout.strip() else {}


def attempt_jobs(get: Callable[[str], Any], run_id: int) -> list[dict[str, Any]]:
    """Every job of attempt 1 (bounded pages).

    Raises:
        RuntimeError: The inventory is incomplete.
    """
    jobs: list[dict[str, Any]] = []
    for page in range(1, 11):
        data = get(f"actions/runs/{run_id}/attempts/1/jobs?per_page=100&page={page}")
        rows = data.get("jobs", []) if isinstance(data, dict) else []
        jobs += rows
        if len(jobs) >= int(data.get("total_count", 0)) or not rows:
            break
    if not jobs or len(jobs) != int(data.get("total_count", -1)):
        msg = "incomplete attempt-1 job inventory"
        raise RuntimeError(msg)
    return jobs


def run_decision(run_id: int, *, apply: bool, today: dt.date, get: Callable[..., Any] = gh_api) -> Decision:
    """Read the run, decide and, with apply, rerun its failed jobs once.

    Raises:
        RuntimeError: An automatic rerun would leave no attempt for a person.
    """
    if _candidate_attempts() <= AUTO_ATTEMPTS + 1:
        msg = "an automatic rerun would use the publisher's last attempt"
        raise RuntimeError(msg)
    entries = load_registry(REGISTRY.read_text(encoding="utf-8"), today) if REGISTRY.exists() else []
    run = get(f"actions/runs/{run_id}")
    jobs = attempt_jobs(get, run_id)
    decision = decide(run, jobs, entries, lambda job: str(get(f"actions/jobs/{job}/logs", raw=True))[-LOG_BYTES:])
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
