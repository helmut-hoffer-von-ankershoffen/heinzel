"""Reduce four same-run hosted-VM receipts per OS, refusing incomplete or mixed evidence. Stdlib only.

`--release` writes the release receipt that `acceptance.yml` uploads as `acceptance-result-<OS>` and prints its one
verdict line; without it the result is the sharding study's, which is never release evidence.
"""

import argparse
import copy
import datetime
import math
import importlib.util
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace


DIRECTORY = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("acceptance_harness", DIRECTORY / "run_acceptance.py")
HARNESS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HARNESS)
CI_KEYS = ("repository", "sha", "run_id", "run_attempt", "workflow", "event")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_object(pairs):
    """Duplicate JSON keys must never conceal a second case or a changed provenance field."""
    result = {}
    for key, value in pairs:
        require(key not in result, f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def validate_partition(receipt, sources):
    """Bind one receipt to its complete, unique fixed partition."""
    require(receipt.get("schema") == 2, "Unknown receipt schema")
    shard = receipt.get("shard", {})
    name = shard.get("name")
    require(name in HARNESS.SHARDS and name not in sources, "Unknown or duplicate shard")
    selected = HARNESS.SHARDS[name]
    require(
        shard.get("cases") == list(selected),
        "Shard declaration differs from its fixed partition",
    )
    require(
        set(receipt.get("cases", {})) == set(selected),
        "Missing or extra cases in shard",
    )
    return name


def validate_source(receipt, runner_os, expected_ci, expected_harness):
    """Require the hosted run, OS, architecture and reviewed source identities."""
    ci = receipt.get("ci", {})
    require(
        all(ci.get(key) == expected_ci[key] for key in CI_KEYS),
        "Mixed CI source, run or attempt",
    )
    require(ci.get("runner_os") == runner_os, "Mixed runner OS")
    require(
        ci.get("runner_arch") == ("ARM64" if runner_os == "macOS" else "X64"),
        "Unexpected runner architecture",
    )
    require(
        receipt.get("harness_sha256") == expected_harness,
        "Unreviewed harness identity",
    )
    require(
        receipt.get("guardian_sha256") == HARNESS.GUARDIAN_SHA256,
        "Guardian identity differs",
    )
    require(
        receipt.get("provenance_sha256") == HARNESS.PROVENANCE_SHA256,
        "Provenance identity differs",
    )


def validate_release(receipt, wheel_sha256, profile_sha256):
    """Bind literal or candidate evidence to the expected release bytes."""
    require(receipt.get("expectation_supplied") is True, "Unpinned expectations")
    require(
        receipt.get("mode") in ("acceptance_literal", "candidate_release"),
        "Diagnostic receipt",
    )
    candidate = receipt["mode"] == "candidate_release"
    require(
        receipt.get("public_path_proof") is (not candidate),
        "Contradictory public-path identity",
    )
    identity_key = "candidate_release" if candidate else "published"
    identity = receipt.get(identity_key, {})
    require(
        identity.get("core_wheel_sha256") == wheel_sha256,
        "Core differs from accepted hash",
    )
    require(
        identity.get("profile_sha256") == profile_sha256,
        "Profile differs from accepted hash",
    )
    return candidate, identity_key


def shard_timing(receipt):
    """Require complete, zoned and ordered execution timing."""
    require(receipt.get("started") and receipt.get("finished"), "Unfinished shard")
    started = datetime.datetime.fromisoformat(receipt["started"])
    finished = datetime.datetime.fromisoformat(receipt["finished"])
    require(started.utcoffset() is not None and finished.utcoffset() is not None, "Unzoned shard timing")
    require(finished >= started, "Reversed shard timing")
    preflight_seconds = receipt.get("preflight_seconds")
    require(
        type(preflight_seconds) in (int, float) and math.isfinite(preflight_seconds) and preflight_seconds >= 0,
        "Missing or invalid preflight timing",
    )
    return {
        "started": receipt["started"],
        "finished": receipt["finished"],
        "preflight_seconds": preflight_seconds,
        "harness_wall_seconds": (finished - started).total_seconds(),
    }


def validate_isolation(receipt):
    """Refuse failed preflight, changed live state, leaked tokens or manager refusal."""
    require(
        not receipt.get("preflight_failure") and not receipt.get("harness_warnings"),
        "Failed shard preflight or isolation",
    )
    isolation = receipt.get("isolation", {})
    require(isolation.get("live_untouched") is True, "Live identity was not preserved")
    require(
        isolation.get("logs_containing_session_tokens") == 0,
        "Session token reached a log",
    )
    require(isinstance(isolation.get("live_before"), dict), "Missing live snapshot")
    require(
        isolation.get("live_before") == isolation.get("live_after"),
        "Live snapshots differ",
    )
    require(
        not receipt.get("host", {}).get("service_manager", {}).get("refused"),
        "Service manager refused",
    )


def combine_cases(receipt, combined):
    """Preserve each case exactly once, including its original failure evidence."""
    for ident, case in receipt["cases"].items():
        require(ident not in combined, "Case executed more than once")
        require(case.get("name") == HARNESS.CASES[ident], "Case identity differs")
        require(
            case.get("status") in ("PASS", "FAIL", "REFUSED", "SKIPPED", "UNPROVABLE"),
            "Unknown case status",
        )
        require(
            case.get("status") != "PASS" or not case.get("forbidden_error_hits"),
            "Forbidden error in passing case",
        )
        combined[ident] = copy.deepcopy(case)


def validate_shared_identity(receipt, baseline, identity_key):
    """Require consistent release, lifecycle and limit identities across shards."""
    for key in ("mode", "public_path_proof", identity_key, "limits"):
        require(
            receipt.get(key) == baseline.get(key),
            f"Mixed shard identity: {key}",
        )
    for key in ("bootstrap", "candidate", "update_target"):
        require(
            receipt.get("lifecycle", {}).get(key) == baseline.get("lifecycle", {}).get(key),
            f"Mixed lifecycle identity: {key}",
        )


def reduce_receipts(receipts, runner_os, expected_ci, wheel_sha256, profile_sha256):
    """Require exactly-once complete coverage, unchanged preflight identities and same-attempt provenance."""
    require(runner_os in ("macOS", "Linux"), "Unknown target OS")
    require(len(receipts) == len(HARNESS.SHARDS), "Missing or extra shard receipts")
    require(
        all(expected_ci.get(key) for key in CI_KEYS),
        "Reducer lacks hosted CI provenance",
    )
    require(
        all(len(value) == 64 and set(value) <= set("0123456789abcdef") for value in (wheel_sha256, profile_sha256)),
        "Reducer lacks pinned release hashes",
    )
    expected_harness = HARNESS.file_sha256(DIRECTORY / "run_acceptance.py")
    combined = {}
    sources = {}
    roots = set()
    baseline = None
    args = None
    timing = {}
    for receipt in receipts:
        name = validate_partition(receipt, sources)
        validate_source(receipt, runner_os, expected_ci, expected_harness)
        candidate, identity_key = validate_release(receipt, wheel_sha256, profile_sha256)
        timing[name] = shard_timing(receipt)
        validate_isolation(receipt)
        root = receipt.get("proof_root")
        require(
            isinstance(root, str) and root and root not in roots,
            "Reused or missing proof root",
        )
        roots.add(root)
        current_args = SimpleNamespace(
            candidate_wheel_url=candidate,
            diagnostic_explicit_profile=False,
            candidate_wheel=None,
            bootstrap="literal",
        )
        require(
            receipt.get("verdict") == HARNESS.verdict(current_args, receipt["cases"]),
            "Incorrect shard verdict",
        )
        combine_cases(receipt, combined)
        if baseline is None:
            baseline, args = receipt, current_args
        else:
            validate_shared_identity(receipt, baseline, identity_key)
        sources[name] = copy.deepcopy(receipt)
    require(set(combined) == set(HARNESS.CASES), "Incomplete full acceptance")
    ways = {name: receipt["github"]["way"] for name, receipt in sources.items()}
    require(set(ways.values()) <= set(HARNESS.GITHUB_WAYS), "Unknown way to GitHub")
    # Without this nobody would notice that hz no longer works for a person without a login.
    require(runner_os != "Linux" or set(ways.values()) == {HARNESS.ANONYMOUS}, "A Linux shard had a GitHub login")
    combined_case_verdict = HARNESS.verdict(args, combined)
    earliest = min(datetime.datetime.fromisoformat(r["started"]) for r in receipts)
    latest = max(datetime.datetime.fromisoformat(r["finished"]) for r in receipts)
    return {
        "schema": "acceptance-sharding-study/v1",
        "mode": "acceptance_sharding_study",
        "public_path_proof": False,
        "release_eligible": False,
        "verdict": "STUDY_COMPLETE" if HARNESS.exit_code(combined_case_verdict) == 0 else "STUDY_CASES_FAILED",
        "combined_case_verdict": combined_case_verdict,
        "tested_mode": baseline["mode"],
        "release_identity": copy.deepcopy(baseline["candidate_release" if args.candidate_wheel_url else "published"]),
        "source_ci": {key: expected_ci[key] for key in CI_KEYS},
        "target_runner_os": runner_os,
        "cases": dict(sorted(combined.items(), key=lambda item: int(item[0]))),
        "lifecycle": copy.deepcopy(sources["update"]["lifecycle"]),
        "github": ways,
        "timing": {
            "scope": "Harness execution only; excludes workflow queue, runner setup, native prerequisites and upload",
            "earliest_harness_started": earliest.isoformat(),
            "latest_harness_finished": latest.isoformat(),
            "harness_wall_span_seconds": (latest - earliest).total_seconds(),
            "shards": timing,
        },
        "reviewed_sources": {
            "harness_sha256": expected_harness,
            "guardian_sha256": HARNESS.GUARDIAN_SHA256,
            "provenance_sha256": HARNESS.PROVENANCE_SHA256,
            "reducer_sha256": HARNESS.file_sha256(Path(__file__)),
        },
        "receipts": sources,
    }


def release_receipt(study, supplied):
    """The schema-2 receipt of one OS, made of four complete, validated shard receipts of the same run attempt.

    Every case keeps its original record; identities were required equal across shards by `reduce_receipts`. The
    verdict is the harness's own verdict over all thirteen cases, so a sharded run means what a serial run meant.
    """
    receipts = study["receipts"]
    baseline = receipts["public"]
    identity_key = "candidate_release" if baseline["mode"] == "candidate_release" else "published"
    combined = study["combined_case_verdict"]
    return {
        "schema": 2,
        "harness_sha256": study["reviewed_sources"]["harness_sha256"],
        "guardian_sha256": study["reviewed_sources"]["guardian_sha256"],
        "provenance_sha256": study["reviewed_sources"]["provenance_sha256"],
        "reducer_sha256": study["reviewed_sources"]["reducer_sha256"],
        "mode": baseline["mode"],
        "public_path_proof": baseline["public_path_proof"],
        "expectation_supplied": supplied,
        "started": min(r["started"] for r in receipts.values()),
        "finished": max(r["finished"] for r in receipts.values()),
        "host": {name: copy.deepcopy(r.get("host")) for name, r in receipts.items()},
        "ci": copy.deepcopy(baseline["ci"]),
        "limits": copy.deepcopy(baseline["limits"]),
        identity_key: copy.deepcopy(baseline[identity_key]),
        "lifecycle": copy.deepcopy(study["lifecycle"]),
        "github": copy.deepcopy(study["github"]),
        "isolation": {
            "live_untouched": True,
            "logs_containing_session_tokens": 0,
            "shards": {name: copy.deepcopy(r["isolation"]) for name, r in receipts.items()},
        },
        "verdict": combined,
        "why": HARNESS.why_refused(study["cases"]),
        "refused_before": {name: r["refused_before"] for name, r in receipts.items() if r.get("refused_before")},
        "cases": copy.deepcopy(study["cases"]),
        "sharding": {
            "shards": {name: list(HARNESS.SHARDS[name]) for name in HARNESS.SHARDS},
            "timing": copy.deepcopy(study["timing"]),
            "proof_roots": {name: r["proof_root"] for name, r in receipts.items()},
        },
    }


def load_receipts(directory, prefix, runner_os):
    files = sorted(directory.glob("*/result.json"))
    expected_names = {f"{prefix}-{runner_os}-{name}" for name in HARNESS.SHARDS}
    require(
        {path.parent.name for path in files} == expected_names,
        "Unexpected artifact inventory",
    )
    receipts = []
    for path in files:
        receipt = json.loads(path.read_text(), object_pairs_hook=unique_object)
        require(
            path.parent.name == f"{prefix}-{runner_os}-{receipt.get('shard', {}).get('name')}",
            "Artifact name differs from shard identity",
        )
        receipts.append(receipt)
    return receipts


def write_once(path, result):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        stream.write(json.dumps(result, indent=2) + "\n")


def main_release(args):
    """One verdict line, always: an incomplete or mixed set of shards is a failed acceptance, never a pass."""
    try:
        study = reduce_receipts(
            load_receipts(args.receipts, args.artifact_prefix, args.runner_os),
            args.runner_os,
            HARNESS.ci_record(),
            args.wheel_sha256,
            args.profile_sha256,
        )
    except (ValueError, KeyError, TypeError, OSError) as error:
        print(json.dumps({"verdict": "INCOMPLETE", "why": HARNESS.redact(f"{type(error).__name__}: {error}")[:300]}))
        return 1
    result = release_receipt(study, args.supplied == "true")
    write_once(args.output, result)
    failed = [ident for ident, case in result["cases"].items() if case["status"] in ("FAIL", "REFUSED")]
    line = {"verdict": result["verdict"], "failed_cases": failed, "why": result["why"], "result": str(args.output)}
    print(json.dumps(line))
    return HARNESS.exit_code(result["verdict"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipts", type=Path, required=True)
    parser.add_argument("--runner-os", choices=("macOS", "Linux"), required=True)
    parser.add_argument("--wheel-sha256", required=True)
    parser.add_argument("--profile-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--release", action="store_true", help="Write the release receipt, not the study's")
    parser.add_argument("--artifact-prefix", default="acceptance-study-shard")
    parser.add_argument("--supplied", choices=("true", "false"), default="true")
    args = parser.parse_args()
    if args.release:
        return main_release(args)
    receipts = load_receipts(args.receipts, args.artifact_prefix, args.runner_os)
    result = reduce_receipts(
        receipts,
        args.runner_os,
        HARNESS.ci_record(),
        args.wheel_sha256,
        args.profile_sha256,
    )
    write_once(args.output, result)
    print(json.dumps({"verdict": result["verdict"], "result": str(args.output)}))
    return 0 if result["verdict"] == "STUDY_COMPLETE" else 1


if __name__ == "__main__":
    sys.exit(main())
