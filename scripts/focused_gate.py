# /// script
# requires-python = ">=3.15"
# dependencies = ["coverage==7.18.0"]
# ///
"""Judge exact focused CI evidence from the protected default-branch workflow."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import zipfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from scripts.ci_workload import CandidatePlan, WorkloadSource
from scripts.focused_coverage import (
    FLOOR,
    MAX_FILE,
    MEASUREMENT,
    REPORT,
    THRESHOLD,
    canonical,
    config_policy,
    evidence,
    parse,
)
from scripts.focused_plan import (
    ARTIFACT_PREFIX,
    LANES,
    MAX_PLAN,
    PLAN_VARIABLE,
    PROTECTED_FILES,
    Scope,
    changed_paths,
    decode_slot,
    git,
    git_blob,
    object_id,
    raw_diff,
    registry_slots,
    require_pr_base_ancestor,
    resolve,
    selected_registry,
    unique_object,
    web_production,
)
from scripts.merge_gate import ARTIFACT, GITHUB, Gate, fetch_evidence, red_below, whole_total
from scripts.release_candidate import (
    MAX_ATTEMPTS,
    REPOSITORY,
    WORKFLOW,
    CandidateError,
    by_name,
    expected_jobs,
    focused_base,
    job_inventory,
    moment,
    produced_artifact,
    quarantine_lane,
    release_version,
    require,
    rerun_history,
    valid_sha,
)

if TYPE_CHECKING:
    from collections.abc import Callable

ACTIONS_APP_ID = 15368
CI_WORKFLOW_ID = 394704163
MAX_ARTIFACTS = 100
MAX_ARCHIVE = 5 * 1024 * 1024
REMOTE_FIELDS = 2
MAX_UPLOAD_LOG = 64 * 1024
FULL_EXECUTION_INPUTS = (*PROTECTED_FILES, "Makefile", "pyproject.toml")
FULL_PR_KIND = "full-pr-reviewed"
PART = "Coverage tests ("
"""How the jobs that measure one part of the coverage are named; `Coverage` combines their data."""
UPLOAD_NAME = "Upload focused CI evidence"
CANDIDATE_UPLOAD_NAME = "Run actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"
# Verify the producer's presentation-only claim on the authenticated Git diff.
HOMEPAGE_PATH_LIMIT = 200
HOMEPAGE_PATH = re.compile(
    r"(?:docs/README[.]md|docs/assets/hero-(?:dark|light)[.]svg|"
    r"docs/assets/website/(?:[^/]+[.](?:css|js|svg|png|jpg|webp)|album/(?:[^/]+[.](?:svg|png|jpg|webp)|ARTWORK[.]txt))|"
    r"docs/overrides/(?:partials/)?[^/]+[.]html)"
)

STATIC_JOBS = {
    "Main batch admission",
    "Changed paths",
    "Lint, contracts and types",
    "Secret scan",
    "Dependency audit",
    "Quarantine registry",
    "CI OK",
}
PR_JOBS = {"Conventional commits", "Dependency review"}
API_CHECKS = {"merge-gate", "coverage-floor"}
CLAUDE_REVIEW = "Claude review"
UPLOAD = re.compile(
    r"(?:[0-9T:.Z-]+ )?Artifact (focused-pr-evidence-[a-z0-9-]+|coverage-total) has been successfully uploaded! "
    r"Final size is ([1-9][0-9]{0,9}) bytes\. Artifact ID is ([1-9][0-9]{0,19})"
)


@dataclass(frozen=True)
class GateSource:
    """A workflow run, the attempt of it that is judged, and the exact source it tested."""

    run: dict[str, Any]
    source: WorkloadSource
    commit: str
    attempt: int = 1


@dataclass(frozen=True)
class FullPrWorkload:
    """Validated job inventory and any proven presentation-only exception."""

    jobs: list[dict[str, Any]]
    homepage_only: bool
    repeated: tuple[str, ...] = ()
    """The jobs a rerun executed again; every other job is kept from the attempt it passed in."""

    def rerun_notes(self, attempt: int) -> list[str]:
        """What a reader must know about a verdict on a rerun."""
        shown = ", ".join(self.repeated)
        note = f"Attempt {attempt} decides. Ran again: {shown}; every other job is kept from its pass."
        return [note] if self.repeated else []


def _positive(value: object) -> bool:
    return type(value) is int and value > 0


def pull_identity(gate: Gate, head: str) -> tuple[dict[str, Any], str, str]:
    """Read the current PR, its actual merge ref and protected main independently."""
    number = int(gate.pr)
    pr = gate.github(f"pulls/{number}")
    base = gate.github("git/ref/heads/main")["object"]["sha"]
    require(
        pr["number"] == number
        and pr["state"] == "open"
        and pr["draft"] is False
        and pr["base"]["repo"]["full_name"] == REPOSITORY
        and pr["base"]["ref"] == "main"
        and valid_sha(pr["base"]["sha"])
        and pr["head"]["sha"] == head
        and valid_sha(base)
        and valid_sha(head),
        "PR or protected base changed",
    )
    merge_ref = f"refs/pull/{number}/merge"
    fields = git("ls-remote", "--exit-code", "origin", merge_ref).decode().split()
    require(
        len(fields) == REMOTE_FIELDS and valid_sha(fields[0]) and fields[1] == merge_ref,
        "missing current GitHub test merge",
    )
    require(pr.get("merge_commit_sha") in (None, fields[0]), "GitHub test merge changed")
    return pr, fields[0], base


def _authenticated_run(
    gate: Gate, run_id: int, *, candidate_composite: bool = False, rerun: bool = False
) -> dict[str, Any]:
    require(run_id > 0 and gate.repo == REPOSITORY and valid_sha(gate.head), "invalid workflow event identity")
    run = gate.github(f"actions/runs/{run_id}")
    original = gate.github(f"actions/runs/{run_id}/attempts/1")
    attempt = run["run_attempt"]
    require(
        _positive(attempt)
        and original["run_attempt"] == 1
        and all(
            item["id"] == run_id
            and item["head_sha"] == gate.head
            and item["workflow_id"] == CI_WORKFLOW_ID
            and item["path"] == WORKFLOW
            and item["repository"]["full_name"] == REPOSITORY
            and item["status"] == "completed"
            for item in (run, original)
        )
        and run["conclusion"] == "success"
        and original["event"] == run["event"]
        and _positive(run["check_suite_id"])
        and original["check_suite_id"] == run["check_suite_id"],
        "missing completed evidence from the canonical CI workflow",
    )
    # Capacity recovery is judged separately by the release verifier. Even in a
    # canonical composite, this judge reads Coverage from the original attempt.
    if attempt == 1:
        require(original["conclusion"] == "success", "original workflow attempt was unsuccessful")
    elif rerun:  # an ordinary full run: its latest attempt decides (owner 2026-12-02), judged by `_made_good`
        require(attempt <= MAX_ATTEMPTS, f"a full pull request run counts up to attempt {MAX_ATTEMPTS}")
    else:
        require(
            candidate_composite and original["conclusion"] in {"cancelled", "failure"},
            "ordinary focused CI requires a successful original attempt",
        )
    latest = gate.github(
        f"actions/workflows/{CI_WORKFLOW_ID}/runs?head_sha={gate.head}&event={run['event']}&per_page=1"
    )["workflow_runs"]
    require(len(latest) == 1 and latest[0]["id"] == run_id, "a newer workflow run superseded this evidence")
    return run


def _pr_source(
    gate: Gate, run: dict[str, Any], snapshot: tuple[dict[str, Any], str, str], *, candidate: bool
) -> GateSource:
    pr, merge, base = snapshot
    event = run["event"]
    head = gate.head
    require(
        event in ("pull_request", "workflow_dispatch")
        and run["head_repository"]["id"] == pr["head"]["repo"]["id"]
        and run["head_branch"] == pr["head"]["ref"],
        "run does not belong to this pull request",
    )
    require(not candidate or pr["base"]["sha"] == base, "release PR or protected base changed")
    if event == "pull_request":
        ref = f"refs/pull/{gate.pr}/merge"
        associated = run["pull_requests"]
        require(
            (not associated and pr["head"]["repo"]["fork"])
            or (
                len(associated) == 1
                and associated[0]["number"] == pr["number"]
                and associated[0]["head"]["sha"] == head
            ),
            "workflow run association does not bind the exact PR and head",
        )
        git("fetch", "--no-tags", "origin", ref)
        require(git("rev-parse", "FETCH_HEAD").decode().strip() == merge, "GitHub test merge moved during fetch")
        if associated:
            reported = associated[0]["base"]
            if candidate:
                require(reported["sha"] == base, "release workflow run association does not bind the exact PR base")
            else:
                require(
                    reported["ref"] == pr["base"]["ref"] and reported["repo"]["id"] == pr["base"]["repo"]["id"],
                    "workflow run association does not target protected main",
                )
                require_pr_base_ancestor(reported["sha"], base)
    else:
        require(candidate, "ordinary pull requests require their original PR CI run")
        ref, merge = f"refs/heads/{pr['head']['ref']}", head
        git("fetch", "--no-tags", "origin", head)
    payload = {"pull_request": pr}
    return GateSource(run, WorkloadSource(event, REPOSITORY, ref, payload, base, head, raw_diff(base, merge)), merge)


def _is_published_check(gate: Gate, source: GateSource, job: dict[str, Any]) -> bool:
    # GitHub can list API-created checks on the PR head alongside Actions jobs.
    # Match their exact runner-less shape, as the release evidence reader does.
    url = job.get("html_url")
    run_id = source.run["id"]
    if not (
        _positive(job.get("id"))
        and job.get("runner_id") is None
        and job.get("runner_name") is None
        and job.get("steps") == []
        and job.get("labels") == []
        and job.get("run_id") == run_id
        and url == f"https://github.com/{REPOSITORY}/runs/{job['id']}"
        and f"/actions/runs/{run_id}/job/" not in str(job.get("check_run_url", "")) + str(url)
    ):
        return False
    if job.get("name") in API_CHECKS:
        return True
    if not (
        source.run["event"] == "pull_request"
        and job.get("name") == CLAUDE_REVIEW
        and job.get("status") == "completed"
        and job.get("conclusion") == "neutral"
        and "runner_id" in job
        and "runner_name" in job
        and type(job.get("run_attempt")) is int
        and job["run_attempt"] == source.attempt
        and job.get("head_sha") == source.source.head
        and job.get("check_run_url") == f"{GITHUB}/repos/{REPOSITORY}/check-runs/{job['id']}"
    ):
        return False
    # The advisory workflow creates a neutral API check when no review ran.
    # Authenticate that check independently before excluding it from the CI jobs.
    check = gate.github(f"check-runs/{job['id']}")
    return (
        check.get("id") == job["id"]
        and check.get("name") == CLAUDE_REVIEW
        and check.get("head_sha") == source.source.head
        and check.get("status") == "completed"
        and check.get("conclusion") == "neutral"
        and check.get("html_url") == check.get("details_url") == url
        and check.get("app", {}).get("id") == ACTIONS_APP_ID
        and check.get("check_suite", {}).get("id") == source.run["check_suite_id"]
    )


def jobs_for(gate: Gate, source: GateSource) -> list[dict[str, Any]]:
    """Bind each job to the judged attempt, exact source and genuine Actions suite."""
    run = source.run
    suite = gate.github(f"check-suites/{run['check_suite_id']}")
    # A pending API check can change the suite's aggregate. The judged Actions
    # attempt and its individual workload checks supply execution conclusions.
    require(
        suite["id"] == run["check_suite_id"]
        and suite["app"]["id"] == ACTIONS_APP_ID
        and suite["head_sha"] == source.source.head,
        "unexpected GitHub Actions check suite",
    )
    raw_jobs = job_inventory(gate.github, run["id"], source.attempt)
    jobs = [job for job in raw_jobs if not _is_published_check(gate, source, job)]
    for job in jobs:
        require(
            _positive(job["id"])
            and job.get("run_id") == run["id"]
            and job.get("run_attempt") == source.attempt
            and job.get("head_sha") == source.source.head
            and job.get("status") == "completed",
            "job identity or attempt mismatch",
        )
    return jobs


def _check(gate: Gate, source: GateSource, job: dict[str, Any]) -> None:
    check = gate.github(f"check-runs/{job['id']}")
    require(
        check["id"] == job["id"]
        and check["name"] == job["name"]
        and check["head_sha"] == source.source.head
        and check["status"] == "completed"
        and check["conclusion"] == job["conclusion"] == "success"
        and check["app"]["id"] == ACTIONS_APP_ID
        and check["check_suite"]["id"] == source.run["check_suite_id"]
        and _positive(job["runner_id"])
        and job["steps"],
        f"required job has no authentic successful execution: {job['name']}",
    )


def _artifact_inventory(gate: Gate, run: int) -> dict[str, dict[str, Any]]:
    found = gate.github(f"actions/runs/{run}/artifacts?per_page={MAX_ARTIFACTS}")
    artifacts = found["artifacts"]
    require(
        len(artifacts) == found["total_count"] < MAX_ARTIFACTS
        and len({item["id"] for item in artifacts}) == len(artifacts),
        "incomplete or duplicated focused artifact inventory",
    )
    require(
        all(item["name"].startswith(f"{ARTIFACT_PREFIX}-") and item["workflow_run"]["id"] == run for item in artifacts),
        "unexpected artifact in focused CI",
    )
    names = {item["name"]: item for item in artifacts}
    require(len(names) == len(artifacts), "duplicate focused artifact name")
    return names


def _verified_archive(
    read: Callable[[str], bytes],
    job: dict[str, Any],
    artifact: dict[str, Any],
    name: str,
    upload_name: str,
) -> bytes:
    steps = job["steps"]
    uploads = [step for step in steps if step["name"] == upload_name]
    require(len(uploads) == 1, "missing unique focused upload step")
    step = uploads[0]
    require(
        _positive(step["number"])
        and step["status"] == "completed"
        and step["conclusion"] == "success"
        and sum(row["number"] == step["number"] for row in steps) == 1,
        "focused upload step did not succeed",
    )
    log = read(f"actions/jobs/{job['id']}/steps/{step['number']}/logs")
    require(len(log) <= MAX_UPLOAD_LOG, "focused upload step log is oversized")
    records = [match.groups() for line in log.decode().splitlines() if (match := UPLOAD.fullmatch(line))]
    artifact_id, size = artifact["id"], artifact["size_in_bytes"]
    require(
        _positive(artifact_id)
        and _positive(size)
        and size <= MAX_ARCHIVE
        and artifact["expired"] is False
        and records == [(name, str(size), str(artifact_id))],
        "focused upload does not bind the live immutable artifact",
    )
    content = read(f"actions/artifacts/{artifact_id}/zip")
    require(
        len(content) == size and artifact["digest"] == f"sha256:{hashlib.sha256(content).hexdigest()}",
        "focused artifact archive digest or size mismatch",
    )
    return content


def _artifact(
    read: Callable[[str], bytes],
    job: dict[str, Any],
    artifact: dict[str, Any],
    name: str,
) -> dict[str, bytes]:
    content = _verified_archive(read, job, artifact, name, UPLOAD_NAME)
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        files = archive.infolist()
        require(
            len(files) in (2, 3)
            and len({entry.filename for entry in files}) == len(files)
            and all(0 < entry.file_size <= MAX_FILE for entry in files),
            "focused artifact entries are incomplete, duplicated or oversized",
        )
        return {entry.filename: archive.read(entry) for entry in files}


TOP_FILES = 5
TOP_LINES = 12


def _ranges(lines: list[int]) -> str:
    """Compress sorted line numbers into `3-5, 9` form, at most TOP_LINES groups."""
    groups: list[list[int]] = []
    for line in sorted(set(lines)):
        if groups and line == groups[-1][1] + 1:
            groups[-1][1] = line
        else:
            groups.append([line, line])
    shown = [f"{a}" if a == b else f"{a}-{b}" for a, b in groups[:TOP_LINES]]
    return ", ".join(shown) + (", ..." if len(groups) > TOP_LINES else "")


def coverage_notes(lane: str, recorded: dict[str, Any], raw: bytes) -> list[str]:
    """Name measured vs required percent and the least covered files, with their missing lines."""
    coverage = recorded.get("coverage")
    if not isinstance(coverage, dict):
        return []
    covered, total = coverage["covered"], coverage["total"]
    measured = f"{100 * covered / total:.2f}% ({covered}/{total} statements and branches)"
    notes = [f"Lane {lane}: measured {measured}, required {FLOOR}% floor and {THRESHOLD}% report threshold."]
    missing = {}
    try:
        missing = {path: row.get("missing_lines", []) for path, row in json.loads(raw)["files"].items()}
    except (ValueError, KeyError, AttributeError):
        notes.append("(per-line misses unavailable: the coverage report could not be read)")
    ranked = sorted(
        (
            (path, sum(c for c, _ in row.values()), sum(t for _, t in row.values()))
            for path, row in coverage["files"].items()
        ),
        key=lambda item: (item[1] - item[2], item[0]),
    )
    for path, hit, count in ranked[:TOP_FILES]:
        if hit < count:
            lines = f"; missing lines {_ranges(missing[path])}" if missing.get(path) else ""
            notes.append(f"  {path}: {hit}/{count} ({100 * hit / count:.1f}%), {count - hit} uncovered{lines}")
    return notes


def _verify_workload(
    gate: Gate,
    source: GateSource,
    scope: Scope,
    read: Callable[[str], bytes],
    notes: list[str] | None = None,
) -> None:
    jobs = jobs_for(gate, source)
    expected = STATIC_JOBS | set(scope.workload.jobs)
    if source.run["event"] == "pull_request":
        expected |= PR_JOBS
    names = {job["name"]: job for job in jobs}
    marker = f"Main batch focused scope ({source.source.base})"
    if source.run["event"] == "push" and marker in names:
        expected.add(marker)
    require(
        len(names) == len(jobs) and {name for name, job in names.items() if job["conclusion"] != "skipped"} == expected,
        "focused workload job inventory is missing, unexpected or skipped",
    )
    for name in sorted(expected):
        _check(gate, source, names[name])
    run = source.run["id"]
    artifacts = _artifact_inventory(gate, run)
    by_lane = {lane: f"{ARTIFACT_PREFIX}-{lane}-{run}-1" for lane in scope.selection}
    require(set(artifacts) == set(by_lane.values()), "focused artifact lane inventory mismatch")
    for lane, name in by_lane.items():
        files = _artifact(read, names[f"Focused tests ({lane})"], artifacts[name], name)
        recorded = parse(files.pop(REPORT))
        if notes is not None:
            notes.extend(coverage_notes(lane, recorded, files.get(MEASUREMENT, b"")))
        require(
            canonical(recorded) == canonical(evidence(scope, lane, run, 1, files)),
            "focused typed evidence differs from exact source or recorded tests",
        )


def _verify_config(scope: Scope) -> None:
    config = config_policy(git("cat-file", "blob", scope.config_blob))
    require(
        config == config_policy(git("show", f"{scope.workload.base}:pyproject.toml")),
        "focused coverage policy changed and requires protected review",
    )


def _tested_source_after_main_moves(
    gate: Gate, source: GateSource, manifest: str, current_main: str, read: Callable[[str], bytes]
) -> GateSource:
    """Recover only an artifact-authenticated candidate; the detached plan still judges it."""
    require(len(manifest.encode()) <= MAX_PLAN, "focused plan registry exceeds its supported size")
    registry = json.loads(manifest or "{}", object_pairs_hook=unique_object)
    plan = registry.get(f"pull_request:{source.source.head}") if isinstance(registry, dict) else None
    require(isinstance(plan, dict) and isinstance(plan.get("selection"), dict), "missing reviewed focused plan")
    lanes = plan["selection"]
    require(lanes and set(lanes) <= set(LANES), "invalid focused lane inventory")
    base = plan.get("base")
    require(valid_sha(base), "invalid reviewed tested base")
    git("fetch", "--no-tags", "origin", base)
    require_pr_base_ancestor(base, current_main)
    jobs = jobs_for(gate, source)
    names = {job["name"]: job for job in jobs}
    expected = STATIC_JOBS | PR_JOBS | {f"Focused tests ({lane})" for lane in lanes}
    require(
        len(names) == len(jobs) and {n for n, j in names.items() if j["conclusion"] != "skipped"} == expected,
        "focused workload job inventory is missing, unexpected or skipped",
    )
    for name in sorted(expected):
        _check(gate, source, names[name])
    artifacts = _artifact_inventory(gate, source.run["id"])
    by_lane = {lane: f"{ARTIFACT_PREFIX}-{lane}-{source.run['id']}-1" for lane in lanes}
    require(set(artifacts) == set(by_lane.values()), "focused artifact lane inventory mismatch")
    commits = set()
    for lane, name in by_lane.items():
        files = _artifact(read, names[f"Focused tests ({lane})"], artifacts[name], name)
        commits.add(parse(files[REPORT]).get("commit"))
    require(len(commits) == 1, "focused artifacts disagree on tested commit")
    commit = commits.pop()
    require(valid_sha(commit), "invalid artifact tested commit")
    git("fetch", "--no-tags", "origin", commit)
    require(git("rev-parse", "FETCH_HEAD").decode().strip() == commit, "tested commit fetch changed")
    recovered = WorkloadSource(
        source.source.event,
        source.source.repository,
        source.source.ref,
        source.source.payload,
        base,
        source.source.head,
        raw_diff(base, commit),
    )
    return GateSource(source.run, recovered, commit)


def full_checkout(log: bytes) -> str:
    """Read the unique checkout action's actual commit, never a branch name or inferred head."""
    matches = re.findall(
        rb"(?m)^\d{4}-[^ \r\n]+ \[command\][^\r\n]+/git log -1 --format=%H\r?\n"
        rb"\d{4}-[^ \r\n]+ ([0-9a-f]{40})\r?$",
        log,
    )
    require(len(log) <= 1024 * 1024 and len(matches) == 1, "missing or ambiguous full CI checkout identity")
    return matches[0].decode()


def full_pr_inputs(source: GateSource, base: str, authorization: dict[str, Any] | None) -> None:
    """Authorize only exact reviewed Makefile changes from the protected registry, never from PR bytes."""
    actual = {path: git_blob(source.commit, path) for path in FULL_EXECUTION_INPUTS}
    baseline = {path: git_blob(base, path) for path in FULL_EXECUTION_INPUTS}
    if authorization is None:
        require(actual == baseline, "full PR execution inputs differ from protected main")
        return
    require(
        set(authorization) == {"schema", "kind", "repository", "head", "base", "tree", "changed", "execution"}
        and type(authorization["schema"]) is int
        and authorization["schema"] == 1
        and authorization["kind"] == FULL_PR_KIND
        and authorization["repository"] == REPOSITORY
        and authorization["head"] == source.source.head
        and authorization["base"] == base
        and authorization["tree"] == object_id(f"{source.commit}^{{tree}}"),
        "full PR authorization identity differs from the exact reviewed source",
    )
    changed = changed_paths(raw_diff(base, source.commit))
    require(
        authorization["changed"] == changed
        and set(FULL_EXECUTION_INPUTS).intersection(changed) == {"Makefile"}
        and changed.get("Makefile") == "M"
        and authorization["execution"] == actual
        and actual["Makefile"] != baseline["Makefile"]
        and all(actual[path] == baseline[path] for path in FULL_EXECUTION_INPUTS if path != "Makefile"),
        "full PR authorization must cover the exact change and only a reviewed Makefile execution input",
    )


def focused_candidate(
    gate: Gate, source: GateSource, scope: CandidatePlan, read: Callable[[str], bytes]
) -> list[str] | None:
    """The notes of a focused release candidate, or None when the run shows the full inventory.

    An rc whose diff to its base is the release bump alone (the plan names its focused inventory) may run that
    inventory instead of the full one: every job as named, the successful ones checked, and its base held to main's
    own full push run and macOS lane, whose Coverage job measured the whole project on the base.

    Raises:
        CandidateError: The run shows the focused inventory but a job or the base does not meet it.
    """
    inventory = dict(scope.focused_jobs)
    if not inventory:
        return None
    jobs = quarantine_lane(jobs_for(gate, source), source.run["id"], source.source.head)
    if {job["name"] for job in jobs} != set(inventory):
        return None  # the full inventory: judged as before
    require(len(jobs) == len(inventory), "focused candidate job inventory repeats a job")
    for job in jobs:
        require(job["conclusion"] == inventory[job["name"]], "focused candidate job did not meet its conclusion")
        if job["conclusion"] == "success":
            _check(gate, source, job)
    base = source.source.base
    focused_base(gate.github, lambda artifact: read(f"actions/artifacts/{artifact}/zip"), base)
    return [f"Scope: the release bump of v{scope.version} alone on the base {base[:9]}, tested by main's full runs."]


def selected_pr_registry(manifest: str, slots: tuple[str, ...], key: str) -> str:
    """Keep legacy focused duplicate compatibility, but require unique full-PR authorizations."""
    selected = selected_registry(manifest, slots, key)  # validate bounds and conflicts before decoding again
    seen = set()
    registries = [json.loads(manifest or "{}", object_pairs_hook=unique_object), *(decode_slot(slot) for slot in slots)]
    for registry in registries:
        for entry_key, entry in registry.items():
            if isinstance(entry, dict) and entry.get("kind") == FULL_PR_KIND:
                require(entry_key not in seen, "duplicate full PR authorization")
                seen.add(entry_key)
    return selected


SELECTOR_KEYS = frozenset(
    {
        "core",
        "site_only",
        "surface_only",
        "macos_full",
        "notifier",
        "contracts",
        "electron",
        "plugins",
        "release",
    }
)
# What GitHub names a matrix job that was skipped: the unexpanded template of its `name:` in ci.yml.
SKIPPED_TEMPLATES = {
    "setup": "make setup (${{ matrix.os }})",
    "test": (
        "Test (${{ matrix.os }}, Python ${{ matrix.python }}"
        "${{ matrix.levels && format(', {0}', matrix.levels) || '' }})"
    ),
    "e2e": "End-to-end ${{ matrix.suite }} (${{ matrix.os }})",
    "coverage": "Coverage tests (${{ matrix.part }})",
    "web": "Web component tests (${{ matrix.part }})",
    "electron": "Electron (${{ matrix.os }})",
    "consumer": "Consumer (${{ matrix.name }})",
}


def selector_output(log: bytes) -> dict[str, bool]:
    """Read the selection the `Changed paths` job printed, each key exactly once as true or false.

    Raises:
        CandidateError: The log is oversized or a key is missing, repeated, unknown or not a boolean.
    """
    require(len(log) <= 1024 * 1024, "oversized selector log")
    found = re.findall(rb"(?m)^\d{4}-[^ \r\n]+ selector-output: ([a-z_]+)=([^ \r\n]+)\r?$", log)
    values = {key.decode(): value == b"true" for key, value in found}
    keys = values.keys()
    require(
        len(found) == len(values)
        and all(value in (b"true", b"false") for _, value in found)
        and keys >= SELECTOR_KEYS
        and keys
        <= SELECTOR_KEYS
        | {"homepage_only", "upgrade", "apple_only", "full_matrix", "apple_build", "plugins_browser", "mac_affected"}
        and values.get("homepage_only", True)
        and values.get("apple_only", True)
        and values.get("plugins_browser", True)
        and values.get("mac_affected", True)
        and values.get("full_matrix", True),
        "missing or ambiguous selector output",
    )
    return values


def full_matrix(selected: dict[str, bool]) -> bool:
    """Whether an integration PR selected the candidate's complete run (L10; printed only when true).

    Raises:
        CandidateError: The full matrix is selected beside a narrowed path selection.
    """
    if not selected.get("full_matrix", False):
        return False
    narrowed = ("site_only", "surface_only", "homepage_only", "apple_only", "mac_affected")
    require(
        all(selected[key] for key in ("core", "macos_full", "notifier", "contracts", "electron"))
        and not any(selected.get(key, False) for key in narrowed)
        and selected.get("upgrade", True)
        and selected.get("apple_build", True),
        "contradictory full matrix selector output",
    )
    return True


def selected_pr_inventory(selected: dict[str, bool]) -> dict[str, str]:
    """Name every job of an ordinary pull request run: what the selector chose succeeds, the rest is skipped.

    The rules mirror the `if:` of each job in ci.yml (and its `Require the complete direct CI workload` step), so a
    selected job that was skipped, and a job that ran without being selected, both differ from the inventory.
    A release candidate run (the release step's flag) and an integration PR (full_matrix) keep the complete inventory.
    """
    inventory = expected_jobs("pull_request")
    inventory["Release candidate source"] = "skipped"  # ordinary full PRs are not release candidates
    homepage = selected.get("homepage_only", False)
    core, site, surface = selected["core"], selected["site_only"], selected["surface_only"]
    require(
        not homepage
        or (site and not any(selected[key] for key in ("release", "notifier", "contracts", "electron", "plugins"))),
        "contradictory homepage selector output",
    )
    apple = selected.get("apple_only", False)  # printed only when true: changes inside apple/ alone (fy713)
    require(not apple or (surface and not core and not site and not homepage), "contradictory apple selector output")
    if selected["release"] or full_matrix(selected):
        return inventory
    full = not homepage
    tested = full and core and not site
    upgrade = selected.get("upgrade", True)
    apple_build = selected.get("apple_build", selected["macos_full"])  # printed only when it differs from macos_full
    plugins_browser = selected.get("plugins_browser", selected["contracts"])  # printed only when it differs

    def rule(prefix: str, on: bool, template: str | None = None) -> None:
        names = [name for name in inventory if name.startswith(prefix)]
        for name in names:
            del inventory[name]
        if on:
            inventory.update(dict.fromkeys(names, "success"))
        elif template:
            inventory[template] = "skipped"
        else:
            inventory.update(dict.fromkeys(names, "skipped"))

    rule("Web component tests (", full and (core or surface), SKIPPED_TEMPLATES["web"])
    rule("make setup", full and core, SKIPPED_TEMPLATES["setup"])
    rule("Test (", tested, SKIPPED_TEMPLATES["test"])
    rule("Coverage tests (", tested, SKIPPED_TEMPLATES["coverage"])
    rule("End-to-end ", tested, SKIPPED_TEMPLATES["e2e"])
    rule("Electron (", full and selected["electron"], SKIPPED_TEMPLATES["electron"])
    rule("Consumer (heinzel-", full and selected["contracts"], SKIPPED_TEMPLATES["consumer"])
    mac_specific = (selected["macos_full"] or surface) and (core or surface) and not site
    mac_apple = (apple_build or surface) and (core or surface) and not site
    for name, on in {
        "Lint, contracts and types": homepage or core or surface,
        "Dependency audit": homepage or core,
        "Coverage": tested,
        "Browser image": tested,  # ci.yml: exactly when the e2e lanes run
        "Coverage floor": full,
        "Performance tests": tested,
        "Plugin template": full and not site and not apple,
        "macOS tests": full and ((tested and upgrade) or mac_specific),
        "macOS unit and integration tests": tested and upgrade and not selected.get("mac_affected", False),
        "macOS unit tests": tested and upgrade and not selected.get("mac_affected", False),
        "macOS web end-to-end": False,  # main, the nightly and candidates only
        "macOS supervised and web end-to-end": False,  # the same
        "macOS apps and CLI end-to-end": full and (mac_apple or selected["notifier"]),
        "Build": full and core,
        "Upgrade in place (published to candidate, Linux)": full and upgrade,
        "Plugin SDK candidate": full,
        "Optional source plugins": full and (selected["plugins"] or selected["contracts"]),
        "Public contract consumers": full and selected["contracts"],
        "Plugins in the browser": full and plugins_browser,
        "Site tests": site,
    }.items():
        inventory[name] = "success" if on else "skipped"
    return inventory


def homepage_diff(base: str, commit: str) -> bool:
    """Check the name-only paths of the same change the workflow classifies."""
    raw = git("diff", "--name-only", "--no-renames", "-z", "--end-of-options", base, commit, "--")
    try:
        paths = raw.decode("utf-8").split("\0")
    except UnicodeError:
        return False
    return (
        paths[-1] == ""
        and 0 < len(paths) - 1 < HOMEPAGE_PATH_LIMIT
        and all("\n" not in path and "\r" not in path and HOMEPAGE_PATH.fullmatch(path) for path in paths[:-1])
    )


def _full_pr_source(source: GateSource, base: str, authorization: dict[str, Any] | None = None) -> None:
    """Bind the full PR workload to protected execution inputs and the exact test merge."""
    require(source.run["event"] == "pull_request", "full PR evidence requires the PR event")
    associated = source.run["pull_requests"]
    require(len(associated) == 1 and associated[0]["base"]["sha"] == base, "full PR evidence has a stale tested base")
    full_pr_inputs(source, base, authorization)
    workflow = git("show", f"{base}:{WORKFLOW}")
    require(
        b"name: Run the complete CI workload without an external admission plan" in workflow
        and b"run: echo 'selected=true' >> \"$GITHUB_OUTPUT\"" in workflow,
        "protected main does not select unconditional full CI",
    )
    require(
        git("rev-list", "--parents", "-n", "1", source.commit).decode().split()
        == [source.commit, base, source.source.head],
        "full CI merge parents differ from the exact base and head",
    )


def _made_good(
    gate: Gate, source: GateSource, jobs: list[dict[str, Any]], read: Callable[[str], bytes]
) -> tuple[str, ...]:
    """The jobs a rerun executed again, when its latest attempt makes the earlier ones good.

    GitHub lists a job that a rerun kept under the new attempt with its old times and runner. `rerun_history` finds the
    attempt each passed job ran in; it refuses an earlier attempt of another run, head, branch or job inventory, and a
    failed execution is never a kept one. So the inventory `jobs`, green as a whole, is each job's own latest pass.
    Beyond that, nothing an earlier failure left behind may count: a repeated job checked out the tested merge, the
    coverage data of each part comes from the execution that passed and was there before `Coverage` started, and
    `CI OK` ran in the latest attempt, after all the others.

    Raises:
        CandidateError: The latest attempt does not stand for a whole green run.
    """
    run, attempts = source.run, {}
    for number in range(1, source.attempt):
        rows = jobs_for(gate, replace(source, attempt=number))
        attempts[number] = {
            "run": gate.github(f"actions/runs/{run['id']}/attempts/{number}"),
            "jobs": quarantine_lane(rows, run["id"], source.source.head, number),
        }
    executed, _ = rerun_history(run, jobs, attempts, source.source.head)
    names = by_name(jobs)
    judged = moment(names["CI OK"]["started_at"])
    require(
        executed.get("CI OK") == source.attempt
        and all(moment(names[name]["completed_at"]) <= judged for name in executed.keys() - {"CI OK"}),
        "the latest attempt did not judge the whole run again",
    )
    repeated = tuple(sorted(name for name, attempt in executed.items() if attempt > 1))
    for name in repeated:
        _same_checkout(source, names[name], read)
    if "Coverage" in executed:
        _coverage_parts(gate, run["id"], names)
    return repeated


def _same_checkout(source: GateSource, job: dict[str, Any], read: Callable[[str], bytes]) -> None:
    """Each checkout of this repository in a repeated job is the tested merge, in the Sonar scan the head (ci.yml).

    Checkouts of other repositories are not judged here.
    """
    tested, what = (source.source.head, "head") if job["name"] == "Sonar scan" else (source.commit, "merge commit")
    for step in job["steps"]:
        if step["name"].startswith("Run actions/checkout@") and step["conclusion"] == "success":
            log = read(f"actions/jobs/{job['id']}/steps/{step['number']}/logs")
            synced = re.findall(rb"(?m)^\d{4}-[^ \r\n]+ Syncing repository: ([^ \r\n]+)\r?$", log)
            require(len(synced) == 1, f"ambiguous checkout in the repeated job {job['name']}")
            require(
                synced[0].decode() != REPOSITORY or full_checkout(log) == tested,
                f"the repeated job {job['name']} tested another {what}",
            )


def _coverage_parts(gate: Gate, run_id: int, names: dict[str, dict[str, Any]]) -> None:
    """`Coverage` combined the data of each part's counted execution, never of one that failed."""
    listed = gate.github(f"actions/runs/{run_id}/artifacts?per_page={MAX_ARTIFACTS}")
    require(listed["total_count"] == len(listed["artifacts"]) < MAX_ARTIFACTS, "incomplete artifact inventory")
    parts = {f"coverage-data-{name[len(PART) : -1]}": job for name, job in names.items() if name.startswith(PART)}
    data = [row for row in listed["artifacts"] if row["name"].startswith("coverage-data-")]
    require(parts and {row["name"] for row in data} == set(parts), "coverage data without its counted part")
    for name, job in parts.items():
        produced_artifact(data, name, job)
        require(
            moment(job["completed_at"]) <= moment(names["Coverage"]["started_at"]),
            "Coverage ran before a part of it was repeated",
        )


def full_pr_jobs(
    gate: Gate,
    source: GateSource,
    base: str,
    read: Callable[[str], bytes],
    authorization: dict[str, Any] | None = None,
) -> FullPrWorkload:
    """Verify ordinary full CI without inventing a focused plan or release-candidate identity."""
    _full_pr_source(source, base, authorization)
    jobs = quarantine_lane(jobs_for(gate, source), source.run["id"], source.source.head, source.attempt)
    changed_jobs = [job for job in jobs if job["name"] == "Changed paths"]
    require(len(changed_jobs) == 1 and changed_jobs[0]["conclusion"] == "success", "full PR selector job is missing")
    log = read(f"actions/jobs/{changed_jobs[0]['id']}/logs")
    selected = selector_output(log)
    homepage = selected.get("homepage_only", False)
    if homepage:
        require(
            homepage_diff(base, source.commit),
            "homepage selector includes changes outside its presentation-only paths",
        )
    inventory = selected_pr_inventory(selected)
    require(
        len(jobs) == len(inventory) and {job["name"] for job in jobs} == set(inventory), "full PR job inventory differs"
    )
    for job in jobs:
        require(job["conclusion"] == inventory[job["name"]], "full PR job did not meet its required conclusion")
        if job["conclusion"] == "success":
            _check(gate, source, job)
    require(full_checkout(log) == source.commit, "full CI tested another merge commit")
    repeated = _made_good(gate, source, jobs, read) if source.attempt > 1 else ()
    return FullPrWorkload(jobs, homepage, repeated)


CAPACITY_NOT_ACQUIRED = "The job was not acquired by Runner of type hosted even after multiple attempts"
CAPACITY_NOTICE = "Due to capacity constraints, jobs targeting macOS arm64 runners may experience longer queue times."
CAPACITY_ATTEMPT = 2
_EXECUTION_FIELDS = (
    "name",
    "run_id",
    "head_sha",
    "status",
    "conclusion",
    "runner_id",
    "runner_name",
    "labels",
    "started_at",
    "completed_at",
    "steps",
)
_NOTIFIER_BUILD_STEPS = {
    "Run actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333",
    "Unpack Heinzel Notifier into the package",
    "Check the wheel ships Heinzel Notifier",
}
_RECOVERY_STEPS = {
    "macOS unit and integration tests": {
        "Unit tests, first quarter (4 workers, stop at the first failure)",
        "Integration tests, sessions 2, 4 and 6 (4 workers, stop at the first failure)",
    },
    "macOS unit tests": {
        f"Unit tests, {part} quarter (4 workers, stop at the first failure)" for part in ("second", "third", "fourth")
    },
    "macOS tests": {
        "Integration tests, sessions 1, 3, 5 and 7 (4 workers, stop at the first failure)",
        "Tests that only exercise macOS behaviour (marker macos_specific)",
    },
    "macOS web end-to-end": {"Install browser runtimes and host dependencies"}
    | {f"Run make test-e2e SUITE=web-{n}" for n in (1, 3, 5, 6, 8)},
    "macOS supervised and web end-to-end": {
        "Install browser runtimes and host dependencies",
        "Run make test-e2e SUITE=supervised",
        "Run make test-e2e SUITE=web-2",
        "Run make test-e2e SUITE=web-4",
        "Run make test-e2e SUITE=web-7",
        "Run make test-e2e SUITE=web-9",
    },
    "macOS apps and CLI end-to-end": {
        "Run make test-e2e SUITE=cli",
        "Build Heinzel Notifier",
        "Real launches leave no process behind (ADR 0043)",
        "Pack the app, keeping its executable bit and signature",
        "Upload Heinzel Notifier",
    },
    "CI OK": {"Fail if any required job failed", "Require the complete direct CI workload"},
    "Build": _NOTIFIER_BUILD_STEPS | {"Run make build", CANDIDATE_UPLOAD_NAME},
}


def _capacity_annotations(gate: Gate, source: GateSource, job: dict[str, Any]) -> None:
    require(
        job.get("check_run_url") == f"{GITHUB}/repos/{REPOSITORY}/check-runs/{job['id']}",
        "capacity annotation job identity differs",
    )
    check = gate.github(f"check-runs/{job['id']}")
    require(
        check.get("id") == job["id"]
        and check.get("name") == job["name"]
        and check.get("head_sha") == source.source.head
        and check.get("status") == "completed"
        and check.get("conclusion") == "cancelled"
        and check.get("app", {}).get("id") == ACTIONS_APP_ID
        and check.get("check_suite", {}).get("id") == source.run["check_suite_id"],
        "capacity cancellation check is not authentic",
    )
    rows = gate.github(f"check-runs/{job['id']}/annotations?per_page=100&page=1")
    require(isinstance(rows, list) and 0 < len(rows) < MAX_ARTIFACTS, "missing or unbounded capacity annotations")
    allowed = {("failure", CAPACITY_NOT_ACQUIRED), ("notice", CAPACITY_NOTICE)}
    require(
        all(
            isinstance(a, dict)
            and a.get("path") == ".github"
            and a.get("blob_href") == f"https://github.com/{REPOSITORY}/blob/{source.source.head}/.github"
            and (a.get("annotation_level"), a.get("message")) in allowed
            for a in rows
        )
        and {(a.get("annotation_level"), a.get("message")) for a in rows} == allowed,
        "capacity annotations are incomplete or unexpected",
    )


def _successful_steps(job: dict[str, Any]) -> None:
    require(
        _positive(job.get("runner_id"))
        and isinstance(job.get("runner_name"), str)
        and job["runner_name"]
        and isinstance(job.get("steps"), list)
        and job["steps"]
        and all(
            isinstance(step, dict)
            and step.get("status") == "completed"
            and step.get("conclusion") in {"success", "skipped"}
            for step in job["steps"]
        ),
        "successful workload has missing or failed steps",
    )


def _recovery_inventory(gate: Gate, source: GateSource) -> list[dict[str, Any]]:
    def second(path: str) -> Any:  # noqa: ANN401 - mirrors the existing GitHub transport
        return gate.github(path.replace("/attempts/1/jobs?", "/attempts/2/jobs?"))

    raw = job_inventory(second, source.run["id"])
    jobs = [job for job in raw if not _is_published_check(gate, source, job)]
    require(
        all(
            _positive(j.get("id"))
            and j.get("run_id") == source.run["id"]
            and j.get("head_sha") == source.source.head
            and j.get("run_attempt") == CAPACITY_ATTEMPT
            and j.get("status") == "completed"
            for j in jobs
        ),
        "recovered job identity differs",
    )
    return jobs


def _unchanged_carrier(old: dict[str, Any], job: dict[str, Any]) -> None:
    if old.get("conclusion") == "skipped":
        runner = (old.get("runner_id"), old.get("runner_name"))
        require(
            (runner == (None, None) or (type(runner[0]) is int and runner == (0, "")))
            and (job.get("runner_id"), job.get("runner_name")) == runner
            and old.get("steps") == job.get("steps") == []
            and all(
                job.get(key) == old.get(key) for key in _EXECUTION_FIELDS if key not in {"started_at", "completed_at"}
            ),
            "skipped carrier acquired execution",
        )
    else:
        require(all(job.get(key) == old.get(key) for key in _EXECUTION_FIELDS), "original execution changed")


def verify_full_pr_capacity(gate: Gate, run_id: int, read: Callable[[str], bytes]) -> dict[str, Any]:  # noqa: C901, PLR0915 - one continuous evidence boundary
    """Verify a separate capacity-recovered full PR proof, never release-candidate evidence."""
    snapshot = pull_identity(gate, gate.head)
    require(
        not release_version("pull_request", REPOSITORY, "", {"pull_request": snapshot[0]}),
        "release candidates cannot use PR capacity proof",
    )
    run = _authenticated_run(gate, run_id, candidate_composite=True)
    require(run["run_attempt"] == CAPACITY_ATTEMPT and run["event"] == "pull_request", "requires the second PR attempt")
    runs = gate.github(f"actions/workflows/{CI_WORKFLOW_ID}/runs?head_sha={gate.head}&event=pull_request&per_page=2")
    require(
        runs.get("total_count") == 1
        and len(runs.get("workflow_runs", [])) == 1
        and runs["workflow_runs"][0]["id"] == run_id,
        "ambiguous PR workflow runs",
    )
    source = _pr_source(gate, run, snapshot, candidate=False)
    _full_pr_source(source, snapshot[2])
    original_all = jobs_for(gate, source)
    original = quarantine_lane(original_all, run_id, gate.head)
    inventory = expected_jobs("pull_request")
    inventory["Release candidate source"] = "skipped"
    first = {j["name"]: j for j in original}
    require(
        len(first) == len(original) == len(inventory) and set(first) == set(inventory),
        "original PR inventory is incomplete or duplicated",
    )
    recovered_all = _recovery_inventory(gate, source)
    before = {j["name"]: j for j in original_all}
    after = {j["name"]: j for j in recovered_all}
    require(
        len(before) == len(original_all) == len(after) == len(recovered_all) and set(before) == set(after),
        "recovered PR inventory is incomplete or duplicated",
    )
    missing = set()
    for name, job in first.items():
        if inventory[name] == "skipped":
            require(job.get("conclusion") == "skipped" and job.get("steps") == [], "skipped job executed")
        elif job.get("conclusion") == "success":
            _check(gate, source, job)
            _successful_steps(job)
        elif name == "CI OK":
            check = gate.github(f"check-runs/{job['id']}")
            require(
                check.get("id") == job["id"]
                and check.get("name") == name
                and check.get("head_sha") == gate.head
                and check.get("app", {}).get("id") == ACTIONS_APP_ID
                and check.get("check_suite", {}).get("id") == run["check_suite_id"]
                and check.get("status") == "completed"
                and check.get("conclusion") == job.get("conclusion") == "failure"
                and _positive(job.get("runner_id"))
                and isinstance(job.get("steps"), list)
                and all(
                    s.get("status") == "completed" and s.get("conclusion") in {"success", "skipped", "failure"}
                    for s in job["steps"]
                )
                and {s.get("name") for s in job["steps"] if s.get("conclusion") == "failure"}
                == {"Fail if any required job failed"},
                "unexpected original aggregate failure",
            )
        else:
            require(
                name in _RECOVERY_STEPS
                and job.get("conclusion") == "cancelled"
                and type(job.get("runner_id")) is int
                and job["runner_id"] == 0
                and job.get("runner_name") == ""
                and job.get("steps") == []
                and job.get("labels") == ["macos-latest"],
                "job was not an unacquired macOS runner",
            )
            _capacity_annotations(gate, source, job)
            missing.add(name)
    require(missing and first["CI OK"]["conclusion"] == "failure", "no capacity recovery to prove")
    replacements = missing | {"CI OK"}
    if "macOS apps and CLI end-to-end" in missing:
        replacements.add("Build")
        require(
            {s["name"] for s in first["Build"]["steps"] if s.get("conclusion") == "skipped"} == _NOTIFIER_BUILD_STEPS,
            "original Build closure differs",
        )
    for name, job in after.items():
        old = before[name]
        if name in replacements:
            require(
                job["id"] not in {entry["id"] for entry in original_all} and job.get("conclusion") == "success",
                "missing successful replacement",
            )
            _check(gate, source, job)
            _successful_steps(job)
            require(
                all(
                    sum(s.get("name") == step and s.get("conclusion") == "success" for s in job["steps"]) == 1
                    for step in _RECOVERY_STEPS[name]
                ),
                "recovered workload did not run its required steps",
            )
            if name != "CI OK":
                require(
                    full_checkout(read(f"actions/jobs/{job['id']}/logs")) == source.commit,
                    "recovered workload checkout differs",
                )
        else:
            _unchanged_carrier(old, job)
    if "Build" in replacements:
        require(
            all(
                sum(s.get("name") == name and s.get("conclusion") == "success" for s in after["Build"]["steps"]) == 1
                for name in _NOTIFIER_BUILD_STEPS
            ),
            "recovered Build lacks notifier checks",
        )
    changed = first["Changed paths"]
    require(full_checkout(read(f"actions/jobs/{changed['id']}/logs")) == source.commit, "full CI checkout differs")
    coverage = first["Coverage"]
    artifacts = gate.github(f"actions/runs/{run_id}/artifacts?name={ARTIFACT}")
    require(
        artifacts["total_count"] == len(artifacts["artifacts"]) == 1
        and artifacts["artifacts"][0]["name"] == ARTIFACT
        and artifacts["artifacts"][0]["workflow_run"]["id"] == run_id,
        "original coverage artifact missing",
    )
    total = whole_total(_verified_archive(read, coverage, artifacts["artifacts"][0], ARTIFACT, CANDIDATE_UPLOAD_NAME))
    require(total >= red_below(Path(WORKFLOW).read_text()), "original coverage below floor")
    tree = git("rev-parse", f"{source.commit}^{{tree}}").decode().strip()
    require(valid_sha(tree), "invalid PR tree")
    require(
        pull_identity(gate, gate.head) == snapshot
        and _authenticated_run(gate, run_id, candidate_composite=True) == run
        and jobs_for(gate, source) == original_all
        and _recovery_inventory(gate, source) == recovered_all,
        "PR or run changed during recovery verification",
    )
    for name in missing:
        _capacity_annotations(gate, source, first[name])
    return {
        "type": "full-pr-capacity/v1",
        "head": gate.head,
        "base": snapshot[2],
        "tree": tree,
        "run": run_id,
        "attempt": 2,
        "original_attempt": 1,
    }


def _measured_total(gate: Gate, source: GateSource, coverage: dict[str, Any], read: Callable[[str], bytes]) -> float:
    """The total the counted execution of `Coverage` measured, from the artifact its own upload log names."""
    run_id = source.run["id"]
    response = gate.github(f"actions/runs/{run_id}/artifacts?name={ARTIFACT}")
    artifacts = response["artifacts"]
    require(
        response["total_count"] == len(artifacts)
        and 1 <= len(artifacts) <= source.attempt
        and all(row["name"] == ARTIFACT and row["workflow_run"]["id"] == run_id for row in artifacts),
        "candidate needs one coverage artifact from its own attempt",
    )
    # Each execution of Coverage leaves a total of its own.
    measured = produced_artifact(artifacts, ARTIFACT, coverage) if source.attempt > 1 else artifacts[0]
    return whole_total(_verified_archive(read, coverage, measured, ARTIFACT, CANDIDATE_UPLOAD_NAME))


def verify(  # noqa: PLR0913 - one linear verdict; the notes only describe it
    gate: Gate,
    run_id: int,
    manifest: str,
    read: Callable[[str], bytes],
    *,
    slots: tuple[str, ...] = (),
    notes: list[str] | None = None,
) -> str:
    """Return a typed verdict for the completed CI run, without publishing checks.

    An ordinary full run counts by its latest attempt (`_made_good`); focused evidence and a release candidate need
    their original one.

    `notes` collects what a reader of the check run needs: the scope and the measured and required coverage.
    """
    notes = [] if notes is None else notes
    snapshot = pull_identity(gate, gate.head)
    candidate = bool(release_version("pull_request", REPOSITORY, "", {"pull_request": snapshot[0]}))
    if not candidate:
        manifest = selected_pr_registry(manifest, slots, f"pull_request:{gate.head}")
    registry = json.loads(manifest, object_pairs_hook=unique_object) if not candidate else {}
    authorization = registry.get(f"pull_request:{gate.head}") if not candidate else None
    reviewed_full = isinstance(authorization, dict) and authorization.get("kind") == FULL_PR_KIND
    require(
        not isinstance(authorization, dict) or "kind" not in authorization or reviewed_full,
        "unknown PR authorization kind",
    )
    full = not candidate and (not registry or reviewed_full)
    run = _authenticated_run(gate, run_id, candidate_composite=candidate, rerun=full)
    source = _pr_source(gate, run, snapshot, candidate=candidate)
    source = replace(source, attempt=run["run_attempt"] if full else 1)
    if (
        not candidate
        and not full
        and json.loads(manifest, object_pairs_hook=unique_object).get(f"pull_request:{gate.head}", {}).get("base")
        != snapshot[2]
    ):
        source = _tested_source_after_main_moves(gate, source, manifest, snapshot[2], read)
    full_jobs = full_pr_jobs(gate, source, snapshot[2], read, authorization) if full else None
    if full_jobs is not None:
        notes.extend(full_jobs.rerun_notes(source.attempt))
    scope = None
    if not full:
        scope = resolve(
            source.source,
            source.commit,
            manifest,
            source.source.payload["pull_request"],
            pr_base_limit=None if candidate else snapshot[2],
        )
    focused = focused_candidate(gate, source, scope, read) if candidate and isinstance(scope, CandidatePlan) else None
    if full_jobs is not None and full_jobs.homepage_only:
        verdict = "Homepage presentation scope passed site and policy checks"
    elif focused is not None:
        notes.extend(focused)
        verdict = "Focused release candidate: whole-project coverage measured by its base's main run"
    elif not isinstance(scope, Scope):
        jobs = [
            job
            for job in (full_jobs.jobs if full_jobs is not None else jobs_for(gate, source))
            if job["name"] == "Coverage"
        ]
        require(len(jobs) == 1, "canonical candidate requires the exact Coverage job")
        _check(gate, source, jobs[0])
        total = _measured_total(gate, source, jobs[0], read)
        floor = red_below(Path(WORKFLOW).read_text())
        notes.append(f"Whole-project coverage: measured {total}%, required {floor}%. Scope: the whole project.")
        require(total >= floor, f"full candidate coverage {total}% is below its {floor}% floor")
        verdict = (
            "Whole-project coverage measured by full PR CI"
            if full
            else "Whole-project coverage measured by the full release candidate"
        )
    else:
        require(
            all(git_blob(source.commit, path) == scope.execution[path] for path in PROTECTED_FILES),
            "focused workflow or producer does not match the detached review",
        )
        _verify_config(scope)
        paths = sorted(scope.changed)
        shown = ", ".join(paths[:TOP_LINES]) + (f", ... ({len(paths)} files)" if len(paths) > TOP_LINES else "")
        notes.append(f"Scope: {len(paths)} changed file(s), {len(scope.production)} production: {shown}")
        _verify_workload(gate, source, scope, read, notes)
        verdict = (
            "PR scoped coverage passed; whole-project validation deferred to release candidate"
            if scope.production
            else "Python coverage: not applicable; web production changed"
            if any(web_production(path) for path in scope.changed)
            else "Python coverage: not applicable to the reviewed scope"
        )
    current, merge, main = pull_identity(gate, gate.head)
    require(
        main == snapshot[2]
        and (not (candidate or full) or current["base"]["sha"] == main)
        and (source.source.event != "pull_request" or merge == snapshot[1])
        and (not (candidate or full) or source.source.event != "pull_request" or merge == source.commit)
        and _authenticated_run(gate, run_id, candidate_composite=candidate, rerun=full) == run,
        "source or workflow attempt changed during verification",
    )
    if not candidate:
        require_pr_base_ancestor(source.source.base, main)
        require_pr_base_ancestor(current["base"]["sha"], main)
    return verdict


def verify_main(  # noqa: PLR0913 - preserve the independently supplied source, evidence and transport
    gate: Gate,
    run_id: int,
    base: str,
    manifest: str,
    read: Callable[[str], bytes],
    *,
    slots: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Verify focused resulting-main evidence for the caller's independently validated aggregate base.

    Raises:
        CandidateError: The run cannot establish focused evidence for this exact main commit and base.
    """
    run = _authenticated_run(gate, run_id)
    require(
        run["event"] == "push"
        and run["head_branch"] == "main"
        and run["head_repository"]["full_name"] == REPOSITORY
        and valid_sha(base)
        and gate.github("git/ref/heads/main")["object"]["sha"] == gate.head,
        "focused main evidence requires the actual current main push and aggregate base",
    )
    git("fetch", "--no-tags", "origin", "refs/heads/main")
    require(
        git("rev-parse", "FETCH_HEAD").decode().strip() == gate.head
        and git("merge-base", base, gate.head).decode().strip() == base,
        "main advanced or does not contain the expected aggregate base",
    )
    source = WorkloadSource("push", REPOSITORY, "refs/heads/main", {}, base, gate.head, raw_diff(base, gate.head))
    scope = resolve(source, gate.head, manifest, slots=slots)
    if not isinstance(scope, Scope):
        message = "focused main evidence cannot stand in for a full candidate"
        raise CandidateError(message)
    _verify_config(scope)
    _verify_workload(gate, GateSource(run, source, gate.head), scope, read)
    require(
        gate.github("git/ref/heads/main")["object"]["sha"] == gate.head and _authenticated_run(gate, run_id) == run,
        "main or its workflow attempt changed during verification",
    )
    return {
        "type": "focused-main/v1",
        "base": base,
        "head": gate.head,
        "tree": scope.tree,
        "run": run_id,
        "attempt": 1,
        "manifest_sha256": scope.manifest_digest,
    }


def main() -> None:
    """Run from the protected merge gate, with the workload Git tree fetched as data.

    Raises:
        CandidateError: The evidence does not meet the gate; the report names why.
    """
    gate = Gate(REPOSITORY, os.environ.get("PR_NUMBER", ""), os.environ["PR_HEAD_SHA"], os.environ["GITHUB_TOKEN"])

    def read(path: str) -> bytes:
        url = f"{GITHUB}/repos/{REPOSITORY}/{path}"
        limit = 1024 * 1024 if path.endswith("/logs") else MAX_ARCHIVE
        return fetch_evidence(url, gate.token, limit=limit)

    run = int(os.environ["CI_RUN_ID"])
    manifests = os.environ.get(PLAN_VARIABLE, "")
    if base := os.environ.get("FOCUSED_MAIN_BASE"):
        print(
            json.dumps(
                verify_main(gate, run, base, manifests, read, slots=registry_slots(dict(os.environ))), sort_keys=True
            )
        )
        return
    notes: list[str] = []
    try:
        verdict = verify(gate, run, manifests, read, slots=registry_slots(dict(os.environ)), notes=notes)
    except CandidateError as error:
        publish(f"coverage-floor FAILED (not met): {error}", notes)
        raise
    except Exception as error:
        # A tool error is not a coverage verdict: say so, so nobody hunts for a coverage gap that isn't there.
        publish(
            "coverage-floor TOOL ERROR (the gate itself broke, coverage was not judged): "
            f"{type(error).__name__}: {error}",
            notes,
        )
        raise
    publish(verdict, notes)


def publish(headline: str, notes: list[str]) -> None:
    """Print the verdict and hand it, with its details, to the workflow's report step."""
    text = "\n".join([headline, *notes])
    print(text)
    if path := os.environ.get("GITHUB_OUTPUT"):
        with Path(path).open("a", encoding="utf-8") as output:
            output.write(f"verdict<<GATE_EOF\n{text[:60000].replace('GATE_EOF', 'GATE EOF')}\nGATE_EOF\n")


if __name__ == "__main__":
    main()
