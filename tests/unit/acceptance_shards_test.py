"""Acceptance sharding preserves every case and refuses mixed or incomplete hosted-run evidence."""

import copy
import importlib.util
import json
import os
import subprocess
import sys
import urllib.error
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from heinzel.testing import process_hang

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
DIRECTORY = ROOT / "scripts/acceptance"
SPEC = importlib.util.spec_from_file_location("acceptance_reducer", DIRECTORY / "reduce.py")
assert SPEC
assert SPEC.loader
reducer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reducer)
harness = reducer.HARNESS
CHAIN = importlib.util.spec_from_file_location("release_chain", ROOT / "scripts/release_chain.py")
assert CHAIN
assert CHAIN.loader
release_chain = importlib.util.module_from_spec(CHAIN)
CHAIN.loader.exec_module(release_chain)
CI = {
    "repository": "example/project",
    "sha": "a" * 40,
    "run_id": "123",
    "run_attempt": "1",
    "workflow": "Acceptance sharding study",
    "event": "workflow_dispatch",
}
WHEEL, PROFILE = "b" * 64, "c" * 64


def receipts(candidate=False, runner_os="macOS"):
    args = SimpleNamespace(
        candidate_wheel_url=candidate, diagnostic_explicit_profile=False, candidate_wheel=None, bootstrap="literal"
    )
    result = []
    for name, selected in harness.SHARDS.items():
        cases = {
            ident: {
                "name": harness.CASES[ident],
                "status": "UNPROVABLE" if ident in ("11", "12") else "PASS",
                "forbidden_error_hits": [],
            }
            for ident in selected
        }
        if candidate:
            for ident in set(selected) & {"1", "5", "13"}:
                cases[ident]["status"] = "SKIPPED"
        result.append(
            {
                "schema": 2,
                "shard": {"name": name, "cases": list(selected)},
                "ci": CI | {"runner_os": runner_os, "runner_arch": "ARM64" if runner_os == "macOS" else "X64"},
                "harness_sha256": harness.file_sha256(DIRECTORY / "run_acceptance.py"),
                "guardian_sha256": harness.GUARDIAN_SHA256,
                "provenance_sha256": harness.PROVENANCE_SHA256,
                "mode": "candidate_release" if candidate else "acceptance_literal",
                "public_path_proof": not candidate,
                "expectation_supplied": True,
                "candidate_release" if candidate else "published": {
                    "expect_version": "1.2.3",
                    "expect_app_version": "1.2.3",
                    "core_wheel_sha256": WHEEL,
                    "profile_sha256": PROFILE,
                    "artifacts": {"heinzel": {"sha256": WHEEL}},
                },
                "preflight_seconds": 2.5,
                "started": "2026-01-01T00:00:00+0000",
                "finished": "2026-01-01T00:01:00+0000",
                "isolation": {
                    "live_untouched": True,
                    "logs_containing_session_tokens": 0,
                    "live_before": {"port": []},
                    "live_after": {"port": []},
                },
                "host": {"service_manager": {"applicable": runner_os == "macOS"}},
                "proof_root": f"/proof/hz-acceptance-{name}",
                "limits": harness.LIMITS,
                "github": {"way": harness.SIGNED_IN if runner_os == "macOS" else harness.ANONYMOUS},
                "cases": cases,
                "verdict": harness.verdict(args, cases),
                "lifecycle": {
                    "bootstrap": "release-candidate" if candidate else "literal",
                    "candidate": None,
                    "update_target": {"version": "1.2.3"},
                    "from_app": {"version": "1.2.2"} if name == "update" else None,
                },
            }
        )
    return result


def reduce(values, runner_os="macOS"):
    return reducer.reduce_receipts(values, runner_os, CI, WHEEL, PROFILE)


def test_partition_contains_every_existing_case_exactly_once():
    selected = [ident for cases in harness.SHARDS.values() for ident in cases]
    assert len(selected) == len(set(selected)) == 13
    assert set(selected) == set(harness.CASES)


@pytest.mark.parametrize("candidate", [True, False])
@pytest.mark.parametrize("runner_os", ["macOS", "Linux"])
def test_complete_isolated_shards_retain_candidate_semantics_and_all_raw_receipts(candidate, runner_os):
    values = receipts(candidate, runner_os)
    original = copy.deepcopy(values)
    result = reduce(values, runner_os)
    assert result["verdict"] == "STUDY_COMPLETE"
    assert result["combined_case_verdict"] == ("CANDIDATE_" if candidate else "") + "ACCEPTED_EXCEPT_UNPROVABLE"
    assert result["public_path_proof"] is False
    assert result["release_eligible"] is False
    assert result["schema"] == "acceptance-sharding-study/v1"
    assert result["mode"] == "acceptance_sharding_study"
    assert harness.exit_code(result["verdict"]) != 0
    assert result["target_runner_os"] == runner_os
    assert set(result["cases"]) == set(harness.CASES)
    assert result["lifecycle"]["from_app"] == {"version": "1.2.2"}
    assert not {"proof_root", "host", "ci", "preflight_seconds", "started", "finished"} & result.keys()
    assert list(result["receipts"].values()) == values == original
    assert result["timing"]["harness_wall_span_seconds"] == 60
    assert {s["preflight_seconds"] for s in result["timing"]["shards"].values()} == {2.5}


@pytest.mark.parametrize("field", reducer.CI_KEYS)
def test_cross_run_attempt_source_workflow_and_repository_mixing_is_refused(field):
    values = receipts()
    values[0]["ci"][field] = "different"
    with pytest.raises(ValueError, match="Mixed CI"):
        reduce(values)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda r: r.pop(),
        lambda r: r.append(copy.deepcopy(r[0])),
        lambda r: r.__setitem__(1, copy.deepcopy(r[0])),
        lambda r: r[0]["cases"].pop("1"),
        lambda r: r[1]["cases"].update({"1": r[0]["cases"]["1"]}),
        lambda r: r[0]["cases"]["1"].update(status="UNKNOWN"),
        lambda r: r[0]["cases"]["1"].update(forbidden_error_hits=["403"]),
        lambda r: r[0].update(expectation_supplied=False),
        lambda r: r[0].update(mode="diagnostic_explicit_profile"),
        lambda r: r[0].update(public_path_proof=False),
        lambda r: r[0].update(harness_sha256="0" * 64),
        lambda r: r[0].update(guardian_sha256="0" * 64),
        lambda r: r[0].update(provenance_sha256="0" * 64),
        lambda r: r[0].update(finished=None),
        lambda r: r[0].update(verdict="ACCEPTED"),
        lambda r: r[0].update(harness_warnings=["changed live state"]),
        lambda r: r[0]["published"].update(core_wheel_sha256="0" * 64),
        lambda r: r[0]["published"].update(profile_sha256="0" * 64),
        lambda r: r[0]["published"].update(artifacts={}),
        lambda r: r[0]["ci"].update(runner_os="Linux"),
        lambda r: r[0]["ci"].update(runner_arch="X64"),
        lambda r: r[0]["isolation"].update(live_untouched=False),
        lambda r: r[0]["isolation"].update(logs_containing_session_tokens=1),
        lambda r: r[0]["isolation"].update(live_after={"changed": True}),
        lambda r: r[0]["host"]["service_manager"].update(refused="active service"),
        lambda r: r[1].update(proof_root=r[0]["proof_root"]),
        lambda r: r[1]["lifecycle"].update(update_target={"version": "1.2.4"}),
    ],
    ids=[
        "missing-shard",
        "extra-shard",
        "duplicate-shard",
        "missing-case",
        "extra-case",
        "unknown-status",
        "forbidden-error",
        "unbound",
        "diagnostic",
        "public-identity",
        "harness",
        "guardian",
        "provenance",
        "unfinished",
        "false-verdict",
        "warnings",
        "core",
        "profile",
        "artifacts",
        "os",
        "arch",
        "live-changed",
        "token",
        "snapshots",
        "manager",
        "root",
        "target",
    ],
)
def test_corrupt_or_incomplete_evidence_is_never_assembled(mutation):
    values = receipts()
    mutation(values)
    with pytest.raises(ValueError, match=r".+"):
        reduce(values)


@pytest.mark.parametrize("candidate", [True, False])
@pytest.mark.parametrize(("state", "expected"), [("FAIL", "REJECTED"), ("REFUSED", "REFUSED")])
def test_a_real_case_failure_or_refusal_is_preserved_in_final_verdict(candidate, state, expected):
    values = receipts(candidate)
    values[0]["cases"]["1"]["status"] = state
    values[0]["verdict"] = "CANDIDATE_REJECTED" if candidate and state == "FAIL" else expected
    result = reduce(values)
    assert result["cases"]["1"]["status"] == state
    assert result["verdict"] == "STUDY_CASES_FAILED"
    assert result["combined_case_verdict"] == values[0]["verdict"]
    assert harness.exit_code(result["verdict"]) != 0


def test_duplicate_json_keys_cannot_hide_cases_or_provenance():
    with pytest.raises(ValueError, match="Duplicate JSON key"):
        json.loads('{"cases": {}, "cases": {"1": {}}}', object_pairs_hook=reducer.unique_object)


@pytest.mark.parametrize(
    "extra",
    [
        ["--case", "1"],
        ["--bootstrap", "explicit"],
        ["--diagnostic-explicit-profile"],
        ["--candidate-wheel", "wheel.whl"],
    ],
)
def test_shards_cannot_omit_cases_or_run_diagnostics(extra):
    with pytest.raises(SystemExit):
        harness.parse_args(
            [
                "--expect-version",
                "1.2.3",
                "--expect-app-version",
                "1.2.3",
                "--shard",
                "public",
                "--accept-wheel-sha256",
                WHEEL,
                "--accept-profile-sha256",
                PROFILE,
                *extra,
            ]
        )


def test_shards_require_explicit_versions_and_pinned_hashes():
    for version, flags in [
        ("published", ["--accept-wheel-sha256", WHEEL, "--accept-profile-sha256", PROFILE]),
        ("1.2.3", []),
    ]:
        with pytest.raises(SystemExit):
            harness.parse_args(
                ["--expect-version", version, "--expect-app-version", version, "--shard", "public", *flags]
            )
    args = harness.parse_args(
        [
            "--expect-version",
            "1.2.3",
            "--expect-app-version",
            "1.2.3",
            "--shard",
            "public",
            "--accept-wheel-sha256",
            WHEEL,
            "--accept-profile-sha256",
            PROFILE,
        ]
    )
    assert args.case == list(harness.SHARDS["public"])


def test_study_is_manual_and_cannot_replace_or_publish_normal_release_receipts():
    workflow = yaml.safe_load((ROOT / ".github/workflows/acceptance-sharded.yml").read_text())
    events = workflow.get("on", workflow.get(True))
    assert set(events) == {"workflow_dispatch"}
    assert workflow["permissions"] == {}
    jobs = workflow["jobs"]
    matrix = jobs["shards"]["strategy"]["matrix"]
    assert matrix["os"] == ["macos-latest", "ubuntu-24.04"]
    assert set(matrix["shard"]) == set(harness.SHARDS)
    assert jobs["shards"]["strategy"]["fail-fast"] is False
    assert jobs["reduce"]["needs"] == "shards"
    assert jobs["reduce"]["if"] == "always()"
    assert jobs["reduce"]["strategy"]["matrix"]["runner_os"] == ["macOS", "Linux"]
    for job in jobs.values():
        assert job["permissions"] == {"contents": "read"}
        for step in job["steps"]:
            if "actions/upload-artifact@" in step.get("uses", ""):
                assert step["with"]["name"].startswith("acceptance-study-")


@pytest.mark.parametrize("defect", ["none", "missing", "wrong-name", "partial-only", "duplicate-json"])
def test_isolated_reducer_cli_uses_exact_artifact_inventory_and_never_overwrites(tmp_path, defect):
    values = receipts()
    for receipt in values:
        name = receipt["shard"]["name"]
        directory = tmp_path / "inputs" / f"acceptance-study-shard-macOS-{name}"
        directory.mkdir(parents=True)
        (directory / "result.json").write_text(json.dumps(receipt))
    public = tmp_path / "inputs" / "acceptance-study-shard-macOS-public" / "result.json"
    if defect == "missing":
        public.unlink()
    elif defect == "wrong-name":
        public.parent.rename(public.parent.with_name("different"))
    elif defect == "partial-only":
        public.parent.rename(public.parent.with_name("acceptance-study-partial-macOS-public"))
    elif defect == "duplicate-json":
        public.write_text('{"cases": {}, "cases": {}}')
    output = tmp_path / "result.json"
    command = [
        sys.executable,
        "-I",
        str(DIRECTORY / "reduce.py"),
        "--receipts",
        str(tmp_path / "inputs"),
        "--runner-os",
        "macOS",
        "--wheel-sha256",
        WHEEL,
        "--profile-sha256",
        PROFILE,
        "--output",
        str(output),
    ]
    ci_names = {
        "repository": "GITHUB_REPOSITORY",
        "sha": "GITHUB_SHA",
        "run_id": "GITHUB_RUN_ID",
        "run_attempt": "GITHUB_RUN_ATTEMPT",
        "workflow": "GITHUB_WORKFLOW",
        "event": "GITHUB_EVENT_NAME",
    }
    env = dict(os.environ) | {ci_names[key]: value for key, value in CI.items()}
    result = subprocess.run(command, env=env, capture_output=True, text=True, check=False, timeout=process_hang())
    if defect != "none":
        assert result.returncode != 0
        assert not output.exists()
        return
    assert result.returncode == 0, result.stderr
    original = output.read_bytes()
    assert json.loads(original)["verdict"] == "STUDY_COMPLETE"
    second = subprocess.run(command, env=env, capture_output=True, text=True, check=False, timeout=process_hang())
    assert second.returncode != 0
    assert output.read_bytes() == original


def test_study_summary_cannot_be_mistaken_for_production_acceptance():
    spec = importlib.util.spec_from_file_location("acceptance_summary", DIRECTORY / "summary.py")
    assert spec
    assert spec.loader
    summary = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(summary)
    text = summary.summarize(reduce(receipts()))
    assert "Study verdict: STUDY_COMPLETE" in text
    assert "Not eligible for release acceptance" in text
    assert "Combined case verdict (study evidence only)" in text
    assert "excludes workflow queue" in text
    assert "Preflight seconds" in text
    assert "**Verdict: ACCEPTED" not in text


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("preflight_seconds", None),
        ("preflight_seconds", -1),
        ("preflight_seconds", float("inf")),
        ("preflight_seconds", True),
        ("finished", "2025-12-31T23:59:00+0000"),
        ("started", "2026-01-01T00:00:00"),
    ],
)
def test_missing_or_misleading_timing_cannot_be_assembled(field, value):
    values = receipts()
    values[0][field] = value
    with pytest.raises(ValueError, match=r"timing"):
        reduce(values)


def test_partial_progress_is_preserved_separately_and_never_downloaded_by_reducer():
    workflow = yaml.safe_load((ROOT / ".github/workflows/acceptance-sharded.yml").read_text())
    shards = workflow["jobs"]["shards"]
    assert shards["timeout-minutes"] == 20
    run = next(s for s in shards["steps"] if s.get("name") == "Run the acceptance harness")
    assert run["timeout-minutes"] == 15
    partial = next(
        s for s in shards["steps"] if s.get("with", {}).get("name", "").startswith("acceptance-study-partial-")
    )
    assert partial["if"] == "always()"
    assert partial["with"]["path"] == "/tmp/hz-acceptance-*/result.json"  # noqa: S108 - exact existing harness artifact path
    reducer_job = workflow["jobs"]["reduce"]
    assert reducer_job["timeout-minutes"] == 10
    download = next(s for s in reducer_job["steps"] if s.get("uses", "").startswith("actions/download-artifact@"))
    assert download["with"]["pattern"] == "acceptance-study-shard-${{ matrix.runner_os }}-*"


def test_wall_bounds_and_preflight_durations_describe_all_shards_not_the_first():
    values = receipts()
    values[0]["started"] = "2026-01-01T00:00:10+0000"
    values[0]["preflight_seconds"] = 10
    values[-1]["finished"] = "2026-01-01T00:02:00+0000"
    values[-1]["preflight_seconds"] = 20
    result = reduce(values)
    assert result["timing"]["harness_wall_span_seconds"] == 120
    assert result["timing"]["shards"]["public"]["harness_wall_seconds"] == 50
    assert result["timing"]["shards"]["public"]["preflight_seconds"] == 10
    assert result["timing"]["shards"]["browser"]["preflight_seconds"] == 20
    assert "preflight_seconds" not in result


def test_release_receipt_satisfies_what_the_driver_reads():
    study = reducer.reduce_receipts(receipts(), "macOS", CI, WHEEL, PROFILE)
    receipt = reducer.release_receipt(study, supplied=True)
    assert receipt["schema"] == 2
    assert receipt["verdict"] == "ACCEPTED_EXCEPT_UNPROVABLE"
    assert receipt["public_path_proof"] is True
    assert receipt["ci"]["runner_os"] == "macOS"  # the shards' runner, not the reducer's Linux one
    assert receipt["ci"]["run_id"] == CI["run_id"]
    assert receipt["published"]["core_wheel_sha256"] == WHEEL
    assert receipt["published"]["profile_sha256"] == PROFILE
    assert set(receipt["cases"]) == set(harness.CASES)
    assert receipt["expectation_supplied"] is True
    assert reducer.release_receipt(study, supplied=False)["expectation_supplied"] is False


def test_a_failed_case_in_one_shard_rejects_the_whole_os():
    values = receipts()
    public = values[0]
    public["cases"]["2"]["status"] = "FAIL"
    public["verdict"] = harness.verdict(
        SimpleNamespace(
            candidate_wheel_url=False, diagnostic_explicit_profile=False, candidate_wheel=None, bootstrap="literal"
        ),
        public["cases"],
    )
    study = reducer.reduce_receipts(values, "macOS", CI, WHEEL, PROFILE)
    receipt = reducer.release_receipt(study, supplied=True)
    assert receipt["verdict"] == "REJECTED"
    assert harness.exit_code(receipt["verdict"]) == 1


def test_the_receipt_names_each_shards_way_to_github_and_no_linux_shard_has_a_login():
    values = receipts(runner_os="Linux")
    receipt = reducer.release_receipt(reduce(values, "Linux"), supplied=True)
    assert receipt["github"] == dict.fromkeys(harness.SHARDS, harness.ANONYMOUS)
    values[-1]["github"]["way"] = harness.SIGNED_IN  # one is enough: the browser shard is the one that asks GitHub
    with pytest.raises(ValueError, match="A Linux shard had a GitHub login"):
        reduce(values, "Linux")
    values[0]["github"]["way"] = "somehow"
    with pytest.raises(ValueError, match="Unknown way to GitHub"):
        reduce(values, "Linux")
    assert reduce(receipts())["github"] == dict.fromkeys(harness.SHARDS, harness.SIGNED_IN)


def test_an_acceptance_that_met_githubs_limit_says_so_beside_its_verdict(tmp_path):
    values = receipts(candidate=True)
    limit = "GitHub's limit is used up until 07:08 UTC."
    for ident in ("6", "10"):
        values[1]["cases"][ident] |= {"status": "REFUSED", "first_failure": {"refused": limit}}
    values[1]["verdict"] = "REFUSED"
    result, output = run_release_reducer(tmp_path, values)
    line = json.loads(result.stdout.splitlines()[-1])
    assert (result.returncode, line["verdict"], line["why"]) == (3, "REFUSED", limit)
    receipt = json.loads(output.read_text())
    snap = {"version": "1.2.3rc1", "wheel_sha256": WHEEL, "profile_sha256": PROFILE}
    assert (release_chain.receipt_ok(receipt, snap, CI["run_id"], "1", "macOS") or "").endswith(limit)


def run_release_reducer(tmp_path, values, *, drop=None):
    for receipt in values:
        name = receipt["shard"]["name"]
        if name == drop:
            continue
        directory = tmp_path / "inputs" / f"acceptance-shard-macOS-{name}"
        directory.mkdir(parents=True)
        (directory / "result.json").write_text(json.dumps(receipt))
    output = tmp_path / "out" / "result.json"
    names = {"repository": "GITHUB_REPOSITORY", "sha": "GITHUB_SHA", "run_id": "GITHUB_RUN_ID"}
    names |= {"run_attempt": "GITHUB_RUN_ATTEMPT", "workflow": "GITHUB_WORKFLOW", "event": "GITHUB_EVENT_NAME"}
    env = dict(os.environ) | {names[key]: value for key, value in CI.items()}
    command = [sys.executable, "-I", str(DIRECTORY / "reduce.py"), "--release", "--receipts", str(tmp_path / "inputs")]
    command += ["--artifact-prefix", "acceptance-shard", "--runner-os", "macOS", "--supplied", "true"]
    command += ["--wheel-sha256", WHEEL, "--profile-sha256", PROFILE]
    command += ["--output", str(output)]
    return subprocess.run(command, env=env, capture_output=True, text=True, check=False, timeout=process_hang()), output


def test_release_reducer_prints_exactly_one_verdict_line_and_writes_the_receipt(tmp_path):
    result, output = run_release_reducer(tmp_path, receipts())
    assert result.returncode == 0, result.stderr
    lines = [line for line in result.stdout.splitlines() if line.startswith('{"verdict"')]
    assert len(lines) == 1
    assert json.loads(lines[0])["verdict"] == "ACCEPTED_EXCEPT_UNPROVABLE"
    assert json.loads(output.read_text())["verdict"] == "ACCEPTED_EXCEPT_UNPROVABLE"


def test_release_reducer_fails_closed_on_a_missing_shard(tmp_path):
    result, output = run_release_reducer(tmp_path, receipts(), drop="update")
    assert result.returncode == 1
    assert json.loads(result.stdout.splitlines()[-1])["verdict"] == "INCOMPLETE"
    assert not output.exists()


def fake_fetch(responses):
    def fetch(url, *_args, **_kwargs):
        return responses[url]

    return fetch


PROFILE_URL = f"{harness.COLLECTION}/releases/download/app-v1.2.3/standard.json"


NO_CANDIDATE = dict.fromkeys(("candidate_wheel_url", "candidate_wheel_sha256", "candidate_profile_url"), "")
PULL_REQUEST = {
    "GITHUB_EVENT_NAME": "pull_request",
    "EXPECTED_VERSION": "published",
    "EXPECTED_APP_VERSION": "published",
    **dict.fromkeys(harness.INPUTS[2:], ""),
}


def listed(version, *, digest="c" * 64, draft=False, verdict=False):
    """One entry of GitHub's list of releases."""
    assets = [{"name": f"heinzel-{version}-py3-none-any.whl", "digest": f"sha256:{digest}"}] if digest else []
    assets += [{"name": "acceptance.json", "digest": f"sha256:{'9' * 64}"}] if verdict else []
    return {"tag_name": f"v{version}", "draft": draft, "assets": assets}


def dry_run(monkeypatch, apps, *releases, environ=PULL_REQUEST):
    """The pins of a run while PyPI's latest is 1.2.3; `apps` maps each published app to its Core's digest."""
    responses = {
        "https://pypi.org/pypi/heinzel/json": json.dumps({"info": {"version": "1.2.3"}}).encode(),
        "https://pypi.org/pypi/heinzel/1.2.3/json": json.dumps(
            {"urls": [{"packagetype": "bdist_wheel", "digests": {"sha256": "d" * 64}}]}
        ).encode(),
        PROFILE_URL: b"profile",
    } | {
        PROFILE_URL.replace("1.2.3", version): json.dumps({"artifacts": [{"name": "heinzel", "sha256": core}]}).encode()
        for version, core in apps.items()
    }

    def fetch(url, *_args):
        if url not in responses:
            raise urllib.error.HTTPError(url, 404, "Not Found", Message(), None)
        return responses[url]

    monkeypatch.setattr(harness, "fetch", fetch)
    monkeypatch.setattr(harness, "latest_app_version", lambda: "1.2.3")
    pages = {f"{harness.RELEASES}?per_page=50&page={place}": page for place, page in enumerate(releases, 1)}
    return harness.resolve_pins(environ, lambda path: json.dumps(pages.get(path, [])).encode())


def test_a_pull_request_proves_the_harness_on_the_newest_candidate_even_a_rejected_one(monkeypatch):
    """Pull request 1605 mended the harness and stayed red: the published version no longer installed at all."""
    releases = [listed("1.2.4rc9"), listed("1.2.4rc10", digest="a" * 64, verdict=True), listed("1.2.3")]
    pins = dry_run(monkeypatch, {"1.2.4rc9": "c" * 64, "1.2.4rc10": "a" * 64}, releases)
    profile = json.dumps({"artifacts": [{"name": "heinzel", "sha256": "a" * 64}]}).encode()
    assert pins == {
        "expected_version": "1.2.4rc10",
        "expected_app_version": "1.2.4rc10",
        "accept_wheel_sha256": "",
        "accept_profile_sha256": harness.sha256(profile),
        "reduce_wheel_sha256": "a" * 64,
        "candidate_wheel_url": (
            f"{harness.CORE_REPOSITORY}/releases/download/v1.2.4rc10/heinzel-1.2.4rc10-py3-none-any.whl"
        ),
        "candidate_wheel_sha256": "a" * 64,
        "candidate_profile_url": PROFILE_URL.replace("1.2.3", "1.2.4rc10"),
        "supplied": "false",  # so no release counts its receipt
    }
    assert harness.RELEASE_WHEEL_URL.fullmatch(pins["candidate_wheel_url"])


def test_a_candidate_that_is_a_draft_or_lacks_its_wheel_or_its_app_is_passed_over(monkeypatch):
    releases = [
        listed("1.2.4rc5", draft=True),
        listed("1.2.4rc4", digest=""),
        listed("1.2.4rc3"),
        listed("1.2.4.dev7"),
        listed("1.2.4rc2"),
    ]
    apps = dict.fromkeys(("1.2.4rc5", "1.2.4rc4", "1.2.4.dev7", "1.2.4rc2"), "c" * 64)
    assert dry_run(monkeypatch, apps, releases)["expected_version"] == "1.2.4rc2"
    # A login that may write sees every draft first: they filled the first page, and rc94 was not found.
    drafts, rest = releases[:1], releases[1:]
    assert dry_run(monkeypatch, apps, drafts, rest)["expected_version"] == "1.2.4rc2"


def test_without_a_newer_candidate_a_pull_request_takes_the_public_path(monkeypatch):
    for releases in ([], [listed("1.2.3rc9"), listed("1.2.3")]):
        pins = dry_run(monkeypatch, {"1.2.3rc9": "c" * 64}, releases)
        assert (pins["expected_version"], pins["accept_wheel_sha256"]) == ("1.2.3", "d" * 64)
        assert pins.items() >= NO_CANDIDATE.items()


def test_a_candidate_whose_app_selects_another_wheel_or_an_outage_ends_the_dry_run(monkeypatch):
    with pytest.raises(harness.StepFailed, match="differs from the wheel"):
        dry_run(monkeypatch, {"1.2.4rc1": "b" * 64}, [listed("1.2.4rc1")])

    def outage(url, *_args):
        raise urllib.error.HTTPError(url, 503, "Unavailable", Message(), None)

    monkeypatch.setattr(harness, "fetch", outage)
    with pytest.raises(urllib.error.HTTPError, match="503"):
        harness.newest_candidate([listed("1.2.4rc1")], "1.2.3")


@pytest.mark.parametrize(
    "given",
    [
        {"GITHUB_EVENT_NAME": "workflow_dispatch"},  # the public run after publishing, also asked for as `published`
        {"EXPECTED_VERSION": "1.2.3", "EXPECTED_APP_VERSION": "1.2.3"},
        {"EXPECTED_WHEEL_SHA256": "a" * 64},
    ],
)
def test_a_run_with_inputs_or_of_a_release_never_looks_for_a_candidate(monkeypatch, given):
    monkeypatch.setattr(harness, "newest_candidate", lambda *_: pytest.fail("must not look"))
    pins = dry_run(monkeypatch, {"1.2.4rc1": "c" * 64}, [listed("1.2.4rc1")], environ=PULL_REQUEST | given)
    assert pins["expected_version"] == "1.2.3"
    assert pins.items() >= NO_CANDIDATE.items()


def test_every_job_reads_the_candidate_from_the_pins():
    """One job with the inputs of its own would test the public path beside shards that test a candidate."""
    jobs = yaml.safe_load((ROOT / ".github/workflows/acceptance.yml").read_text(encoding="utf-8"))["jobs"]
    pins = jobs.pop("pins")
    for name in NO_CANDIDATE:
        assert pins["env"][name.upper()] == f"${{{{ inputs.{name} || '' }}}}"
        for job in ("shard", "second-host", "fresh-machine"):
            assert jobs[job]["env"][name.upper()] == f"${{{{ needs.pins.outputs.{name} }}}}"
    assert "inputs." not in json.dumps(jobs)
    printed = harness.resolve_pins(
        dict.fromkeys(harness.INPUTS[:2], "1.2.3") | dict.fromkeys(harness.INPUTS[2:4], "a" * 64)
    )
    assert pins["outputs"] == {name: f"${{{{ steps.pins.outputs.{name} }}}}" for name in printed}
    host = next(step for step in jobs["shard"]["steps"] if step.get("id") == "host")
    assert "env.CANDIDATE_WHEEL_URL == ''" in host["if"]


def test_pins_for_a_dry_run_bind_what_is_published_now(monkeypatch):
    responses = {
        "https://pypi.org/pypi/heinzel/json": json.dumps({"info": {"version": "1.2.3"}}).encode(),
        "https://pypi.org/pypi/heinzel/1.2.3/json": json.dumps(
            {"urls": [{"packagetype": "bdist_wheel", "digests": {"sha256": "d" * 64}}, {"packagetype": "sdist"}]}
        ).encode(),
        PROFILE_URL: b"profile",
    }
    monkeypatch.setattr(harness, "fetch", fake_fetch(responses))
    monkeypatch.setattr(harness, "latest_app_version", lambda: "1.2.3")
    pins = harness.resolve_pins({"EXPECTED_VERSION": "published", "EXPECTED_APP_VERSION": "published"})
    assert pins == {
        "expected_version": "1.2.3",
        "expected_app_version": "1.2.3",
        "accept_wheel_sha256": "d" * 64,
        "accept_profile_sha256": harness.sha256(b"profile"),
        "reduce_wheel_sha256": "d" * 64,
        **NO_CANDIDATE,
        "supplied": "false",
    }


def test_supplied_pins_are_kept_and_never_fetched(monkeypatch):
    monkeypatch.setattr(harness, "fetch", lambda *_a, **_k: pytest.fail("must not fetch"))
    environ = {
        "EXPECTED_VERSION": "1.2.3",
        "EXPECTED_APP_VERSION": "1.2.3",
        "EXPECTED_WHEEL_SHA256": "a" * 64,
        "EXPECTED_PROFILE_SHA256": "b" * 64,
    }
    pins = harness.resolve_pins(environ)
    assert pins["supplied"] == "true"
    assert pins["accept_wheel_sha256"] == pins["reduce_wheel_sha256"] == "a" * 64
    assert pins["accept_profile_sha256"] == "b" * 64


def test_candidate_pins_keep_the_candidate_wheel_and_pin_its_profile(monkeypatch):
    monkeypatch.setattr(harness, "fetch", fake_fetch({PROFILE_URL: b"candidate profile"}))
    environ = {
        "EXPECTED_VERSION": "1.2.3",
        "EXPECTED_APP_VERSION": "1.2.3",
        "CANDIDATE_WHEEL_URL": "the given URL",
        "CANDIDATE_WHEEL_SHA256": "c" * 64,
        "CANDIDATE_PROFILE_URL": PROFILE_URL,
    }
    pins = harness.resolve_pins(environ)
    assert {name: pins[name] for name in NO_CANDIDATE} == {name: environ[name.upper()] for name in NO_CANDIDATE}
    assert pins["accept_wheel_sha256"] == ""
    assert pins["reduce_wheel_sha256"] == "c" * 64
    assert pins["accept_profile_sha256"] == harness.sha256(b"candidate profile")


@pytest.mark.parametrize(
    "environ",
    [
        {"EXPECTED_VERSION": "1.2.3", "EXPECTED_APP_VERSION": "1.2.3", "EXPECTED_WHEEL_SHA256": "A" * 64},
        {
            "EXPECTED_VERSION": "1.2.3\nx=y",
            "EXPECTED_APP_VERSION": "1.2.3",
            "EXPECTED_WHEEL_SHA256": "a" * 64,
            "EXPECTED_PROFILE_SHA256": "b" * 64,
        },
        {
            "EXPECTED_VERSION": "1.2.3",
            "EXPECTED_APP_VERSION": "1.2.3",
            "CANDIDATE_PROFILE_URL": "https://example.invalid/standard.json",
            "CANDIDATE_WHEEL_SHA256": "c" * 64,
        },
        {"EXPECTED_VERSION": "1.2.3", "EXPECTED_APP_VERSION": "1.2.3", "CANDIDATE_PROFILE_URL": PROFILE_URL},
    ],
)
def test_pins_refuse_unsafe_or_incomplete_inputs(monkeypatch, environ):
    monkeypatch.setattr(harness, "fetch", lambda *_a, **_k: b"")
    with pytest.raises(harness.StepFailed):
        harness.resolve_pins(environ)


def early_case(tmp_path, *, target, bootstrap_version="1.2.3"):
    return SimpleNamespace(
        ctx={"update_target": target, "bootstrap": {"version": bootstrap_version}},
        provide_uv=lambda: pytest.fail("no home may be set up"),
        root=tmp_path,
    )


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_case_10_decides_unprovable_or_skipped_before_any_install(monkeypatch, tmp_path, platform):
    monkeypatch.setattr(harness.sys, "platform", platform)
    case = early_case(tmp_path, target={"version": "1.2.3"})
    expected = harness.Unprovable if platform == "linux" else harness.Skipped
    with pytest.raises(expected):
        harness.case_stopped_unit_update(case)
    if platform == "darwin":
        with pytest.raises(harness.Skipped, match="No update target"):
            harness.case_stopped_unit_update(early_case(tmp_path, target=None))


def test_case_3_on_linux_is_unprovable_before_any_install(monkeypatch, tmp_path):
    monkeypatch.setattr(harness.sys, "platform", "linux")
    with pytest.raises(harness.Unprovable, match="quiescence proof"):
        harness.case_retained(early_case(tmp_path, target=None))
