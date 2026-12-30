"""The CI release chain keeps the release rules: first-attempt cut, frozen main, unmoved base, marker before Latest."""

import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("release_chain", ROOT / "scripts/release_chain.py")
assert SPEC
assert SPEC.loader
chain = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = chain
SPEC.loader.exec_module(chain)

TIP, BASE, HEAD, OTHER = (c * 40 for c in "abcd")
WHEEL, PROFILE = "e" * 64, "f" * 64


MAIN_HEAD, STRANGE = "7" * 40, "9" * 40
"""The head of main, which every other commit here belongs to, and a commit that is on no branch."""


def of_main(path):
    """What GitHub answers about main and a tag of it, unless a test says something else; None for any other path."""
    if path == "git/ref/heads/main":
        return {"ref": "refs/heads/main", "object": {"type": "commit", "sha": MAIN_HEAD}}
    if path == "branches/main":
        return {"name": "main", "protected": True}
    if path.startswith("git/ref/tags/v"):
        return {"ref": path.removeprefix("git/").replace("ref/", "refs/", 1), "object": {"type": "commit", "sha": BASE}}
    if path.startswith("compare/") and re.fullmatch(r"[0-9a-f]{40}\.\.\.[0-9a-f]{40}", path.removeprefix("compare/")):
        return {"status": "diverged" if STRANGE in path else "ahead"}
    return None


def reader(routes):
    def read(path):
        for prefix, value in routes.items():
            if path == prefix or path.startswith(prefix + "?"):
                return value
        return of_main(path)

    return read


def release(version, *, marker=True, prerelease=False, wheel=WHEEL):
    assets = [
        {"name": f"heinzel-{version}-py3-none-any.whl", "digest": f"sha256:{wheel}"},
        {"name": "artifact-manifest.json", "digest": "sha256:" + "1" * 64},
    ]
    if marker:
        assets.append({"name": chain.MARKER, "digest": "sha256:" + "2" * 64})
    return {"tag_name": f"v{version}", "draft": False, "prerelease": prerelease, "assets": assets}


def pr(number, ref, title=None, sha=HEAD, repo=chain.REPOSITORY):
    return {
        "number": number,
        "title": title if title is not None else f"chore(release): v{ref.removeprefix('release/v')}",
        "head": {"ref": ref, "sha": sha, "repo": {"full_name": repo}},
    }


def run_row(event="push", status="completed", conclusion="success", attempt=1, run_id=7):
    return {
        "id": run_id,
        "event": event,
        "status": status,
        "conclusion": conclusion,
        "run_attempt": attempt,
        "head_sha": TIP,
        "head_branch": "main",
        "path": ".github/workflows/ci.yml",
        "repository": {"full_name": chain.REPOSITORY},
        "head_repository": {"full_name": chain.REPOSITORY},
        "display_title": f"CI macOS main {TIP}" if event == "workflow_dispatch" else "CI",
    }


def macos_run(**kwargs):
    return run_row(event="workflow_dispatch", run_id=9, **kwargs)


def jobs_for(run_id, runner):
    candidate = chain.load_candidate_module()
    required = chain.main_workload(candidate, runner)
    jobs = [
        {
            "id": index,
            "run_id": run_id,
            "head_sha": TIP,
            "run_attempt": 1,
            "status": "completed",
            "name": name,
            "conclusion": "skipped"
            if name in (candidate.QUARANTINE_IDLE, "Source plugin (${{ matrix.name }})")
            else "success",
            "runner_id": 123,
            "steps": [
                {"name": step, "status": "completed", "conclusion": "success"}
                for step in (required.get(name) or ("Run workload",))
            ],
        }
        for index, name in enumerate(
            [
                *required,
                candidate.QUARANTINE_PLAN,
                candidate.QUARANTINE_IDLE,
                "Source plugin (${{ matrix.name }})",
            ],
            1,
        )
    ]
    return {"total_count": len(jobs), "jobs": jobs}


def tail_run(version, status="in_progress"):
    return {"id": 3, "status": status, "display_title": f"Release tail v{version}"}


def failed_tail(version, run_id, **change):
    row = {
        "id": run_id,
        "display_title": f"Release tail v{version}",
        "status": "completed",
        "conclusion": "failure",
        "run_attempt": 1,
        "event": "workflow_dispatch",
        "head_branch": "main",
        "path": ".github/workflows/release-tail.yml",
        "repository": {"full_name": chain.REPOSITORY},
        "head_repository": {"full_name": chain.REPOSITORY},
    }
    return {**row, **change}


def routes(*, prs=(), rels=None, runs=None, commits=None, tails=()):
    rels = rels if rels is not None else [release("0.9.53"), release("0.9.52")]
    runs = runs if runs is not None else [run_row(), macos_run()]
    found = {
        "pulls": list(prs),
        "actions/workflows/release-tail.yml/runs": {"workflow_runs": list(tails), "total_count": len(tails)},
        "releases": rels,
        "releases/latest": {"tag_name": "v0.9.53"},
        f"actions/workflows/ci.yml/runs?head_sha={TIP}&per_page=100": {"workflow_runs": runs, "total_count": len(runs)},
        "actions/runs/7/attempts/1/jobs": jobs_for(7, "ubuntu-24.04"),
        "actions/runs/9/attempts/1/jobs": jobs_for(9, "macos-latest"),
        f"compare/v0.9.53...{TIP}": {
            "total_commits": len(commits if commits is not None else [1]),
            "commits": [{"commit": {"message": m}} for m in (commits if commits is not None else ["fix(web): a (#1)"])],
        },
    }
    for rel in rels:
        found[f"releases/tags/{rel['tag_name']}"] = rel
    return found


def test_bump_kind_takes_only_the_next_patch_minor_or_major():
    assert chain.bump_kind("0.9.53", "0.9.54") == "0.9.54"
    assert chain.bump_kind("0.9.53", "0.10.0") == "0.10.0"
    assert chain.bump_kind("0.9.53", "1.0.0") == "1.0.0"
    with pytest.raises(chain.ChainError):
        chain.bump_kind("0.9.53", "0.9.56")
    with pytest.raises(chain.ChainError):
        chain.bump_kind("0.9.53", "v0.9.54")


MALFORMED = ["0.9.99rc0", "0.9.99RC1", "0.9.99rc01", "0.9.99rc", "1.0rc1", "0.9.99.dev1", "0.9.99-rc1", "0.9.99rc1 "]


@pytest.mark.parametrize("wanted", ["0.9.54rc1", "0.9.54rc12", "0.10.0rc1", "1.0.0rc3"])
def test_bump_kind_takes_a_release_candidate_of_the_next_version_exactly(wanted):
    assert chain.bump_kind("0.9.53", wanted) == wanted


@pytest.mark.parametrize("wanted", [*MALFORMED, "0.9.56rc1", "0.9.53rc1", "0.9.52rc1"])
def test_bump_kind_refuses_a_malformed_or_skipping_release_candidate(wanted):
    with pytest.raises(chain.ChainError):
        chain.bump_kind("0.9.53", wanted)


def test_bump_kind_counts_only_from_a_final():
    with pytest.raises(chain.ChainError, match="no final version"):
        chain.bump_kind("0.9.54rc1", "0.9.54")


@pytest.mark.parametrize(
    "versions",
    [
        ["0.9.99rc1", "0.9.99"],
        ["0.9.98", "0.9.99rc1", "0.9.99rc2", "0.9.99rc10", "0.9.99", "0.9.100rc1", "0.10.0rc1", "0.10.0", "1.0.0rc1"],
    ],
)
def test_vkey_orders_like_pep_440(versions):
    from packaging.version import Version

    assert sorted(versions, key=chain.vkey) == sorted(versions, key=Version) == versions
    assert chain.vkey("0.9.99rc1") < chain.vkey("0.9.99")
    assert chain.vkey("0.9.99rc9") < chain.vkey("0.9.99rc10")


@pytest.mark.parametrize("version", MALFORMED)
def test_vkey_refuses_a_malformed_suffix(version):
    with pytest.raises(chain.ChainError):
        chain.vkey(version)


def test_a_release_candidate_is_never_a_final_release_even_if_unflagged():
    """Fail closed: an rc tag that GitHub wrongly shows as no pre-release is still no final, Latest or tail."""
    rels = [release("0.9.99rc1", prerelease=False, marker=False), release("0.9.98")]
    read = reader({"releases": rels, "releases/latest": {"tag_name": "v0.9.99rc1"}})
    assert [r["tag_name"] for r in chain.final_releases(read)] == ["v0.9.98"]
    assert chain.newest_final(read) == "0.9.98"
    assert chain.final_below(read, "0.9.100") == "0.9.98"
    assert chain.in_tail(read) == []
    with pytest.raises(chain.ChainError, match="Latest release is unverified"):
        chain.latest_final_version(read)


def test_the_latest_final_is_read_only_from_a_final_tag():
    assert chain.latest_final_version(reader({"releases/latest": {"tag_name": "v0.9.99"}})) == "0.9.99"


def test_a_release_candidate_pr_is_a_release_pr():
    assert chain.open_release_prs(reader({"pulls": [pr(5, "release/v0.9.99rc1")]})) == [pr(5, "release/v0.9.99rc1")]
    assert chain.open_release_prs(reader({"pulls": [pr(5, "release/v0.9.99rc01")]})) == []


@pytest.mark.parametrize(
    ("rows", "error"),
    [
        ([run_row(conclusion="failure")], chain.ChainError),
        ([run_row(attempt=2)], chain.ChainError),  # green only on a rerun: no known-flake exception
        ([run_row(status="in_progress", conclusion=None)], chain.Wait),
        ([], chain.Wait),
        ([run_row(), run_row(run_id=8)], chain.ChainError),
        ([run_row(), run_row(event="workflow_dispatch", conclusion="failure", run_id=9)], chain.ChainError),
    ],
)
def test_the_cut_needs_main_green_on_the_first_attempt(rows, error):
    with pytest.raises(error):
        chain.main_gate(reader(routes(runs=rows)), TIP)


def test_a_green_tip_with_a_running_macos_lane_waits():
    lane = macos_run(status="in_progress", conclusion=None)
    with pytest.raises(chain.Wait, match="macOS dispatch"):
        chain.main_gate(reader(routes(runs=[run_row(), lane])), TIP)


def test_main_proof_names_the_exact_two_original_runs():
    assert chain.main_gate(reader(routes()), TIP) == chain.MainCIProof(TIP, 7, 9)


def test_main_proof_refuses_missing_linux_upgrade_job():
    data = routes()
    inventory = data["actions/runs/7/attempts/1/jobs"]
    inventory["jobs"] = [
        job for job in inventory["jobs"] if job["name"] != "Upgrade in place (published to candidate, Linux)"
    ]
    inventory["total_count"] = len(inventory["jobs"])
    with pytest.raises(chain.ChainError, match="missing or ambiguous main job: Upgrade in place"):
        chain.main_gate(reader(data), TIP)


@pytest.mark.parametrize(
    ("rows", "error"),
    [
        ([run_row()], chain.Wait),
        ([run_row(), macos_run() | {"head_sha": OTHER}], chain.ChainError),
        ([run_row(), macos_run(attempt=2)], chain.ChainError),
        ([run_row(), macos_run(conclusion="cancelled")], chain.ChainError),
        ([run_row(), macos_run() | {"display_title": "CI"}], chain.Wait),
        ([run_row(), macos_run(), macos_run() | {"id": 10}], chain.ChainError),
    ],
)
def test_main_requires_exact_coalesced_original_dispatch(rows, error):
    with pytest.raises(error):
        chain.main_gate(reader(routes(runs=rows)), TIP)


@pytest.mark.parametrize("damage", ["run-pages", "job-pages", "runnerless", "skipped-step", "wrong-attempt", "missing"])
def test_main_refuses_incomplete_or_nonexecuting_jobs(damage):
    data = routes()
    page = data["actions/runs/9/attempts/1/jobs"]
    job = next(j for j in page["jobs"] if j["name"] == "macOS web end-to-end")
    if damage == "run-pages":
        data[f"actions/workflows/ci.yml/runs?head_sha={TIP}&per_page=100"]["total_count"] += 1
    elif damage == "job-pages":
        page["total_count"] += 1
    elif damage == "runnerless":
        job.update(runner_id=0, steps=[], conclusion="cancelled")
    elif damage == "skipped-step":
        job["steps"][0]["conclusion"] = "skipped"
    elif damage == "wrong-attempt":
        job["run_attempt"] = 2
    else:
        page["jobs"].remove(job)
        page["total_count"] -= 1
    with pytest.raises(chain.ChainError):
        chain.main_gate(reader(data), TIP)


@pytest.mark.parametrize("tested", [True, False])
def test_a_macos_lane_without_suites_counts_only_with_the_candidate_proof(monkeypatch, tested):
    data = routes()
    module = chain.load_candidate_module()
    for job in data["actions/runs/9/attempts/1/jobs"]["jobs"]:
        if job["name"] in (*module.MAC_JOBS, "Build"):
            job.update(conclusion="skipped", runner_id=0, steps=[])
    asked = []

    def tested_merge(_read, _download, commit):
        asked.append(commit)
        module.require(tested, "candidate is red")

    monkeypatch.setattr(module, "tested_merge", tested_merge)
    monkeypatch.setattr(chain, "load_candidate_module", lambda: module)
    if tested:
        assert chain.main_gate(reader(data), TIP) == chain.MainCIProof(TIP, 7, 9)
    else:
        with pytest.raises(chain.ChainError, match=r"macos-latest.*candidate is red"):
            chain.main_gate(reader(data), TIP)
    assert asked == [TIP]


@pytest.mark.parametrize("damage", ["skip", "remove"])
@pytest.mark.parametrize(
    ("run_id", "job_name", "step_name"),
    [
        (9, "macOS apps and CLI end-to-end", "Real launches leave no process behind (ADR 0043)"),
        (9, "Build", "Check the wheel ships Heinzel Notifier"),
        *[(9, "macOS web end-to-end", f"Run make test-e2e SUITE=web-{n}") for n in (1, 3, 5, 6, 8)],
        *[
            (9, "macOS supervised and web end-to-end", f"Run make test-e2e SUITE={s}")
            for s in ("supervised", "web-2", "web-4", "web-7", "web-9")
        ],
        (9, "macOS apps and CLI end-to-end", "Run make test-e2e SUITE=cli"),
        (9, "macOS unit and integration tests", "Unit tests, first quarter (4 workers, stop at the first failure)"),
        *[
            (9, "macOS unit tests", f"Unit tests, {part} quarter (4 workers, stop at the first failure)")
            for part in ("second", "third", "fourth")
        ],
        *[
            (9, job, f"Integration tests, sessions {pair} (4 workers, stop at the first failure)")
            for job, pair in (("macOS tests", "1, 3, 5 and 7"), ("macOS unit and integration tests", "2, 4 and 6"))
        ],
        (7, "make setup (ubuntu-24.04)", "Run make setup"),
        (7, "make setup (ubuntu-24.04-arm)", "Run make doctor"),
        (7, "Dependency audit", "Run make audit"),
        (7, "Lint, contracts and types", "Run make managed-backend-check"),
        *[(7, f"Web component tests ({part})", f"Run make test-web WEB_PART={part}") for part in ("1/2", "2/2")],
        (7, "Build", "Run make build"),
        (7, "Plugin SDK candidate", "Build core artifacts for isolated consumer checks"),
        (
            7,
            "Upgrade in place (published to candidate, Linux)",
            "The published release updates in place to this wheel",
        ),
        (
            7,
            "Secret scan",
            "Scan the history for credentials (gitleaks pinned in scripts/tools.toml, checksum verified)",
        ),
        (7, "Quarantine registry", "Run make quarantine-check"),
        (7, "Main batch admission", "Resolve the aggregate base and any explicit batch delegation"),
        (7, "Changed paths", "Run the complete CI workload without an external admission plan"),
        (
            7,
            "Optional source plugins",
            'Run make --no-print-directory -C .plugin-tooling plan BASE="$BASE" CONTRACT="$CONTRACT" > plan.json',
        ),
        (9, "macOS tests", "Build Heinzel Notifier for the real-launch tests"),
        (9, "macOS tests", "Tests that only exercise macOS behaviour (marker macos_specific)"),
        (9, "macOS apps and CLI end-to-end", "Run Apple fixtures without skips"),
        (9, "macOS apps and CLI end-to-end", "Compile the unsigned Swift Mac Release target"),
        (9, "macOS apps and CLI end-to-end", "Compile the unsigned Swift iOS Release target"),
        (7, "Performance tests", "Run make test-perf"),
        (7, "Coverage tests (unit-1)", "Run make test-cover"),
        (7, "Coverage tests (unit-1)", "Upload this part's coverage data"),
        (7, "Coverage tests (unit-2)", "Run make test-cover"),
        (7, "Coverage tests (unit-2)", "Upload this part's coverage data"),
        (7, "Coverage tests (integration-1)", "Run make test-cover"),
        (7, "Coverage tests (integration-1)", "Upload this part's coverage data"),
        (7, "Coverage tests (integration-2)", "Run make test-cover"),
        (7, "Coverage tests (integration-2)", "Upload this part's coverage data"),
        (7, "Coverage", "Run make coverage-combine"),
        (7, "Coverage", "Require every measured part to have passed"),
        (7, "Coverage", "Enforce coverage and record the measured total"),
        (7, "Plugin template", "Run make template-test AUDIT=1"),
        (
            7,
            "Public contract consumers",
            'Run make plan CONTRACT=core:plugin-api@1 CORE="$(realpath candidate/*.whl)" > plan.json',
        ),
        (7, "Consumer (heinzel-resource)", "Test one consumer against the built public contract"),
        (7, "Plugins in the browser", "Test the standard app's plugins in the browser against this core"),
    ],
)
def test_required_workload_cannot_pass_on_setup_alone(run_id, job_name, step_name, damage):
    data = routes()
    job = next(j for j in data[f"actions/runs/{run_id}/attempts/1/jobs"]["jobs"] if j["name"] == job_name)
    job["steps"].append({"name": "Set up job", "status": "completed", "conclusion": "success"})
    step = next(step for step in job["steps"] if step["name"] == step_name)
    if damage == "skip":
        step["conclusion"] = "skipped"
    else:
        job["steps"].remove(step)
    with pytest.raises(chain.ChainError, match=f"main workload step did not pass: {job_name.split(' (')[0]}"):
        chain.main_gate(reader(data), TIP)


@pytest.mark.parametrize("result", ["success", "skip", "remove", "mixed"])
def test_selected_source_plugin_requires_its_workload(result):
    data = routes()
    page = data["actions/runs/7/attempts/1/jobs"]
    idle = next(job for job in page["jobs"] if job["name"] == "Source plugin (${{ matrix.name }})")
    selected = idle | {
        "id": 1000,
        "name": "Source plugin (example)",
        "conclusion": "success",
        "steps": [
            {"name": "Set up job", "status": "completed", "conclusion": "success"},
            {"name": "Check, audit, build and accept only this plugin", "status": "completed", "conclusion": "success"},
        ],
    }
    if result == "skip":
        selected["steps"][1]["conclusion"] = "skipped"
    if result == "remove":
        selected["steps"].pop()
    if result != "mixed":
        page["jobs"].remove(idle)
        page["total_count"] -= 1
    page["jobs"].append(selected)
    page["total_count"] += 1
    if result == "success":
        assert chain.main_gate(reader(data), TIP) == chain.MainCIProof(TIP, 7, 9)
    else:
        with pytest.raises(chain.ChainError, match=r"source plugin selection|main workload step did not pass"):
            chain.main_gate(reader(data), TIP)


def test_plan_cuts_the_next_patch_from_a_green_tip_with_an_intro():
    result = chain.plan(reader(routes()), "", auto=False, tip=TIP)
    assert result["phase"] == "cut"
    assert result["version"] == "0.9.54"
    assert result["bump"] == "0.9.54"  # release.sh takes the exact version, also while main reads a candidate
    assert result["base"] == TIP
    assert result["intro"] == "A."


def test_plan_resumes_an_open_release_pr_and_refuses_another_version():
    read = reader(routes(prs=[pr(9, "release/v0.9.54"), pr(10, "fix/x", title="fix: x")]))
    assert chain.plan(read, "", auto=False, tip=TIP)["phase"] == "candidate"
    assert chain.plan(read, "", auto=False, tip=TIP)["pr"] == "9"
    with pytest.raises(chain.ChainError, match="in flight"):
        chain.plan(read, "0.9.55", auto=False, tip=TIP)


def test_two_open_release_prs_refuse():
    read = reader(routes(prs=[pr(9, "release/v0.9.54"), pr(11, "release/v0.9.55")]))
    with pytest.raises(chain.ChainError, match="more than one"):
        chain.plan(read, "", auto=False, tip=TIP)


def test_a_fork_or_mistitled_release_branch_is_no_release_pr():
    read = reader(routes(prs=[pr(9, "release/v0.9.54", repo="someone/fork"), pr(10, "release/v0.9.54", title="x")]))
    assert chain.open_release_prs(read) == []


def test_plan_resumes_a_published_release_without_marker_at_its_tail():
    rels = [release("0.9.54", marker=False), release("0.9.53")]
    result = chain.plan(reader(routes(rels=rels)), "", auto=False, tip=TIP)
    assert (result["phase"], result["version"]) == ("tail", "0.9.54")
    done = [tail_run("0.9.54", status="completed")]  # a stopped tail is resumed, not cut past
    assert chain.plan(reader(routes(rels=rels, tails=done)), "", auto=False, tip=TIP)["phase"] == "tail"


@pytest.mark.parametrize(
    ("change", "error"),
    [
        (None, None),
        ("rejected", "rejected or contradicts"),
        ("legacy", "rejected or contradicts"),
        ("wheel", "rejected or contradicts"),
        ("profile", "rejected or contradicts"),
        ("digest", "provider digest"),
        ("origin", "first-attempt tail run"),
        ("running", "already queued or running"),
        ("partial", "incomplete or ambiguous"),
        ("missing-inventory-origin", "incomplete or ambiguous"),
        ("competing", "in flight"),
        ("missing-latest", "Latest release is unverified"),
    ],
)
def test_explicit_plan_resumes_an_authenticated_accepted_tail(monkeypatch, change, error):
    version = "0.9.54"
    rel, raw, origin = marked_release(change)
    prs = [pr(9, "release/v0.9.55")] if change == "competing" else []
    tails = (
        [tail_run(version), tail_run("0.9.540", status="completed")] if change == "running" else [tail_run("0.9.540")]
    )
    for idx, tail in enumerate(tails, start=1):
        tail["id"] = idx
    if change != "missing-inventory-origin":
        tails.append({**tail_run(version, status="completed"), "id": origin["id"]})
    data = routes(rels=[rel, release("0.9.53")], prs=prs, tails=tails)
    data["actions/runs/5"] = origin
    data[f"compare/v{version}...{TIP}"] = data[f"compare/v0.9.53...{TIP}"]
    if change == "missing-latest":
        del data["releases/latest"]
    if change == "partial":
        data["actions/workflows/release-tail.yml/runs"]["total_count"] += 1
    monkeypatch.setattr(chain, "snapshot", lambda *_: SNAP)
    monkeypatch.setattr(chain, "fetch", lambda _: raw)
    read = reader(data)
    if error:
        with pytest.raises(chain.ChainError, match=error):
            chain.plan(read, version, auto=False, tip=TIP)
    else:
        result = chain.plan(read, version, auto=False, tip=TIP)
        assert (result["phase"], result["version"]) == ("tail", version)
        automatic = chain.plan(read, "", auto=True, tip=TIP)
        assert (automatic["phase"], automatic["version"]) != ("tail", version)


@pytest.mark.parametrize("latest", ["0.9.54", "0.9.55"])
def test_an_accepted_release_cannot_resume_after_latest_passes_it(monkeypatch, latest):
    version = "0.9.54"
    rel, raw, origin = marked_release(None)
    data = routes(rels=[rel, release("0.9.53")])
    data["actions/runs/5"] = origin
    monkeypatch.setattr(chain, "fetch", lambda _: raw)

    def verify_snapshot(*_):
        data["releases/latest"] = {"tag_name": f"v{latest}"}
        return SNAP

    monkeypatch.setattr(chain, "snapshot", verify_snapshot)
    assert chain.plan(reader(data), version, auto=False, tip=TIP)["phase"] == "done"


def test_recovery_tail_inventory_reads_every_page(monkeypatch):
    monkeypatch.setattr(chain, "PAGE", 1)
    read = reader(
        {
            "actions/workflows/release-tail.yml/runs?per_page=1&page=1": {
                "total_count": 2,
                "workflow_runs": [{**tail_run("0.9.54", status="completed"), "id": 1}],
            },
            "actions/workflows/release-tail.yml/runs?per_page=1&page=2": {
                "total_count": 2,
                "workflow_runs": [{**tail_run("0.9.54"), "id": 2}],
            },
        }
    )
    assert chain.recovery_tail_running(read, "0.9.54", 1)


def test_a_tail_workflow_not_yet_on_main_has_no_running_run():
    assert chain.tail_running(reader({}), "0.9.54") is False
    with pytest.raises(chain.ChainError, match="cannot read"):
        chain.tail_running(reader({"actions/workflows/release-tail.yml/runs": {"oops": 1}}), "0.9.54")


def test_no_cut_past_a_tail_that_is_not_running():
    # A Latest-less release is still final; without its marker and a tail run it is resumed first.
    rels = [release("0.9.53", marker=False)]
    assert chain.plan(reader(routes(rels=rels)), "", auto=False, tip=TIP)["phase"] == "tail"
    with pytest.raises(chain.ChainError, match="in flight"):
        chain.plan(reader(routes(rels=rels)), "0.9.54", auto=False, tip=TIP)


def test_the_next_release_is_cut_while_the_previous_tail_runs():
    """Pipelining: N in its tail (tag published, tail run going) leaves main open; N+1 is cut from the tip."""
    rels = [release("0.9.53", marker=False), release("0.9.52")]
    read = reader(routes(rels=rels, tails=[tail_run("0.9.53")]))
    result = chain.plan(read, "", auto=False, tip=TIP)
    assert (result["phase"], result["version"], result["previous"]) == ("cut", "0.9.54", "0.9.53")
    assert "pipelined behind v0.9.53" in result["reason"]
    # the freeze is only for an open release PR: N's tail freezes nothing
    assert chain.freeze_targets(reader(routes(rels=rels, prs=[pr(10, "fix/x", title="fix: x")])))[2] is None


def test_never_more_than_two_releases_in_flight():
    rels = [release("0.9.54", marker=False), release("0.9.53", marker=False), release("0.9.52")]
    tails = [tail_run("0.9.54"), tail_run("0.9.53")]
    with pytest.raises(chain.ChainError, match="at most 2 in flight"):
        chain.plan(reader(routes(rels=rels, tails=tails)), "", auto=False, tip=TIP)
    # an open N+1 release PR while N is in its tail resumes N+1's candidate, it never cuts a third
    read = reader(routes(rels=rels[1:], tails=tails[1:], prs=[pr(9, "release/v0.9.54")]))
    assert chain.plan(read, "", auto=False, tip=TIP)["phase"] == "candidate"


def test_a_newer_verdict_waits_for_the_older_tail_and_absorbs_a_rejected_one():
    rels = [release("0.9.54", marker=False), release("0.9.53", marker=False), release("0.9.52")]
    with pytest.raises(chain.Wait, match=r"v0\.9\.53 is still in its tail"):
        chain.older_open(reader(routes(rels=rels)), "0.9.54")
    chain.older_open(reader(routes(rels=rels)), "0.9.53")  # the older one never waits for the newer
    # the older one is terminal (its marker says accepted or not): the newer one goes ahead and absorbs it
    terminal = [release("0.9.54", marker=False), release("0.9.53"), release("0.9.52")]
    chain.older_open(reader(routes(rels=terminal)), "0.9.54")


def test_auto_cut_skips_when_nothing_releasable():
    read = reader(routes(commits=["docs: a (#1)", "test: b (#2)"]))
    assert chain.plan(read, "", auto=True, tip=TIP)["phase"] == "idle"
    assert chain.plan(read, "", auto=False, tip=TIP)["phase"] == "cut"


def test_a_done_version_is_reported_and_an_old_one_refused():
    assert chain.plan(reader(routes()), "0.9.53", auto=False, tip=TIP)["phase"] == "done"
    with pytest.raises(chain.ChainError, match="not newer"):
        chain.plan(
            reader(routes(rels=[release("0.9.53"), release("0.9.52", marker=False)])), "0.9.51", auto=False, tip=TIP
        )


def test_intro_names_combine_members_in_order():
    message = "chore: combine (#9)\n\nCombines #5 fix(web): first\nCombines #6 feat(ui): second\n  wrapped\n"
    assert chain.commit_subjects(message) == ["fix(web): first", "feat(ui): second wrapped"]
    assert chain.intro_from(["fix(web): first (#5)", "docs: x", "feat: b"]) == "First; B."
    assert chain.intro_from(["docs: x"]) == "Reliability and maintenance fixes."


def test_intro_names_integrated_changes_in_order():
    message = (
        "feat: integrate Heinzel 0.9.59 (#1010)\n\nSummary.\n\nIntegrated changes:\n\n"
        "- Integrates feat(web): first (#5) [bead ab12c]\n- Integrates fix: second\n  wrapped\n"
    )
    assert chain.commit_subjects(message) == ["feat(web): first (#5)", "fix: second wrapped"]


def test_the_notes_must_name_every_commit_and_every_combine_member():
    notes = f"- a ([abc]({TIP})) ([#5](u))"
    commits = [
        (TIP, "fix: a (#1)"),
        (BASE, "fix: b (#2)"),
        (OTHER, "chore: c\n\nCombines #5 fix: x\nCombines #6 fix: y"),
        (HEAD, "chore(release): v0.9.53 (#3)"),
    ]
    assert chain.missing_from_notes(commits, notes) == [f"{BASE[:9]} fix: b (#2)", f"#6 (in {OTHER[:9]})"]


def test_the_freeze_fails_every_other_pr_while_a_candidate_is_open():
    read = reader(routes(prs=[pr(9, "release/v0.9.54"), pr(10, "fix/x", title="fix: x", sha=OTHER)]))
    heads, verdicts, candidate = chain.freeze_targets(read)
    assert candidate == 9
    assert heads == {9: HEAD, 10: OTHER}
    assert verdicts == {HEAD: True, OTHER: False}
    assert chain.freeze_of_pr(read, 10)[0] is False
    assert chain.freeze_of_pr(read, 9)[0] is True
    posted = []
    chain.freeze_sync(read, lambda sha, passes, text: posted.append((sha, passes)))
    assert posted == [(HEAD, True), (OTHER, False)]


def test_no_freeze_without_a_candidate():
    read = reader(routes(prs=[pr(10, "fix/x", title="fix: x", sha=OTHER)]))
    assert chain.freeze_targets(read) == ({10: OTHER}, {OTHER: True}, None)
    assert chain.freeze_of_pr(read, 10)[0] is True
    assert chain.freeze_of_pr(read, 11)[0] is False


def test_bulk_freeze_uses_one_inventory_for_candidates_and_targets():
    ordinary = pr(10, "fix/x", title="fix: x", sha=OTHER)
    candidate = pr(9, "release/v0.9.54")
    calls = []

    def read(path):
        calls.append(path)
        return [ordinary] if len(calls) == 1 else [ordinary, candidate]

    posted = []
    chain.freeze_sync(read, lambda sha, passes, text: posted.append((sha, passes)))
    assert calls == [f"pulls?state=open&base=main&per_page={chain.PAGE}&page=1"]
    assert posted == [(OTHER, True)]


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("release_open", [False, True])
def test_freeze_posts_once_and_fails_closed_for_a_shared_candidate_head(reverse, release_open):
    ordinary = pr(10, "fix/x", title="fix: x")
    second = pr(9, "release/v0.9.54") if release_open else pr(9, "fix/y", title="fix: y")
    prs = [second, ordinary] if reverse else [ordinary, second]
    reads = []

    def read(path):
        reads.append(path)
        return prs

    posted = []
    chain.freeze_sync(read, lambda sha, passes, text: posted.append((sha, passes)))
    expected = not release_open
    assert posted == [(HEAD, expected)]
    for number in (9, 10):
        assert chain.freeze_of_pr(read, number)[0] is expected
    assert reads == [f"pulls?state=open&base=main&per_page={chain.PAGE}&page=1"] * 3


def test_freeze_refuses_an_ambiguous_pr_inventory_before_posting():
    read = reader(routes(prs=[pr(9, "release/v0.9.54"), pr(9, "fix/x", title="fix: x", sha=OTHER)]))
    posted = []
    with pytest.raises(chain.ChainError, match="invalid or duplicate identity"):
        chain.freeze_sync(read, lambda sha, passes, text: posted.append((sha, passes)))
    assert posted == []


def test_bulk_and_single_freeze_reject_competing_release_candidates():
    prs = [pr(9, "release/v0.9.54"), pr(10, "release/v0.9.55", sha=OTHER), pr(11, "fix/x", title="fix: x", sha=TIP)]
    read = reader(routes(prs=prs))
    posted = []
    chain.freeze_sync(read, lambda sha, passes, text: posted.append((sha, passes)))
    assert posted == [(HEAD, False), (OTHER, False), (TIP, False)]
    assert all(chain.freeze_of_pr(read, number)[0] is False for number in (9, 10, 11))


def test_the_merge_refuses_when_main_moved_since_the_candidate_base():
    read = reader({f"commits/{HEAD}": {"parents": [{"sha": BASE}]}, "commits/main": {"sha": OTHER}})
    assert "main moved" in chain.main_moved(read, HEAD)
    read = reader({f"commits/{HEAD}": {"parents": [{"sha": BASE}]}, "commits/main": {"sha": BASE}})
    assert chain.main_moved(read, HEAD) is None
    with pytest.raises(chain.ChainError, match="one parent"):
        chain.main_moved(reader({f"commits/{HEAD}": {"parents": []}}), HEAD)


def content(files=None, commits=None, subject="chore(release): v0.9.54"):
    files = (
        files
        if files is not None
        else [("pyproject.toml", "modified"), ("uv.lock", "modified"), ("CHANGELOG.md", "modified")]
    )
    commits = commits if commits is not None else [{"sha": HEAD, "commit": {"message": f"{subject}\n\nbody"}}]
    return {
        "total_commits": len(commits),
        "commits": commits,
        "files": [{"filename": n, "status": st} for n, st in files],
    }


def content_reader(data):
    return reader({f"commits/{HEAD}": {"parents": [{"sha": BASE}]}, f"compare/{BASE}...{HEAD}": data})


def test_the_release_pr_holds_exactly_the_release_commit():
    chain.verify_pr_content(content_reader(content()), pr(9, "release/v0.9.54"), "0.9.54")


@pytest.mark.parametrize(
    ("data", "match"),
    [
        (
            content(files=[("pyproject.toml", "modified"), ("uv.lock", "modified"), ("src/x.py", "modified")]),
            "src/x.py",
        ),
        (content(files=[("pyproject.toml", "modified"), ("uv.lock", "modified"), ("CHANGELOG.md", "added")]), "added"),
        (content(files=[("CHANGELOG.md", "modified")]), "no version and lock"),
        (
            content(
                commits=[{"sha": OTHER, "commit": {"message": "fix: x"}}, {"sha": HEAD, "commit": {"message": "x"}}]
            ),
            "exactly one commit",
        ),
        (content(subject="chore(release): v0.9.55"), "titled"),
        (None, "cannot compare"),
    ],
)
def test_a_release_pr_with_anything_else_is_refused(data, match):
    with pytest.raises(chain.ChainError, match=match):
        chain.verify_pr_content(content_reader(data), pr(9, "release/v0.9.54"), "0.9.54")


def test_merge_checks_the_pr_content_before_anything_else(monkeypatch):
    monkeypatch.setattr(chain, "run", lambda *_, **__: pytest.fail("merged a PR with foreign content"))
    data = content(files=[("pyproject.toml", "modified"), ("uv.lock", "modified"), ("src/x.py", "modified")])
    read = reader(
        {
            "pulls/9": {"merged": False, **pr(9, "release/v0.9.54")},
            f"commits/{HEAD}": {"parents": [{"sha": BASE}]},
            "commits/main": {"sha": BASE},
            f"compare/{BASE}...{HEAD}": data,
        }
    )
    with pytest.raises(chain.ChainError, match="more than the release files"):
        chain.merge(read, 9, "0.9.54", "token", CANDIDATE_PROOF)


def test_a_real_release_needs_the_owner_token(monkeypatch, capsys):
    monkeypatch.setenv("HAS_RELEASE_TOKEN", "false")
    assert chain.main(["need-token"]) == 1
    assert "RELEASE_TOKEN" in capsys.readouterr().out
    monkeypatch.setenv("HAS_RELEASE_TOKEN", "true")
    assert chain.main(["need-token"]) == 0


def test_merge_never_runs_gh_when_main_moved(monkeypatch):
    calls = []
    monkeypatch.setattr(chain, "run", lambda argv, **_: calls.append(argv) or "")
    read = reader(
        {
            "pulls/9": {"merged": False, **pr(9, "release/v0.9.54")},
            f"commits/{HEAD}": {"parents": [{"sha": BASE}]},
            "commits/main": {"sha": OTHER},
            f"compare/{BASE}...{HEAD}": content(),
        }
    )
    with pytest.raises(chain.ChainError, match="main moved"):
        chain.merge(read, 9, "0.9.54", "token", CANDIDATE_PROOF)
    assert calls == []


RULES = [
    {"type": "pull_request", "parameters": {}},
    {
        "type": "required_status_checks",
        "parameters": {"required_status_checks": [{"context": "CI OK"}, {"context": "SonarCloud"}]},
    },
]


def check(name, status="completed", conclusion="success", run_id=1):
    return {"name": name, "status": status, "conclusion": conclusion, "id": run_id}


def checks_reader(runs, statuses=()):
    return reader(
        {
            "rules/branches/main": RULES,
            f"commits/{HEAD}/check-runs?per_page=100&page=1": {"check_runs": list(runs)},
            f"commits/{HEAD}/status": {"statuses": list(statuses)},
        }
    )


def test_the_merge_waits_for_exactly_the_required_checks_not_the_merge_state():
    sonar = {"context": "SonarCloud", "state": "success"}
    required = chain.required_checks(checks_reader([]))
    assert required == ["CI OK", "SonarCloud"]
    chain.checks_pass(checks_reader([check("CI OK"), check("other", conclusion="failure")], [sonar]), HEAD, required)
    chain.checks_pass(checks_reader([check("CI OK", conclusion="neutral")], [sonar]), HEAD, required)
    with pytest.raises(chain.Wait, match="SonarCloud"):
        chain.checks_pass(checks_reader([check("CI OK")]), HEAD, required)
    with pytest.raises(chain.Wait, match="CI OK"):
        chain.checks_pass(
            checks_reader([check("CI OK", status="in_progress", conclusion=None)], [sonar]), HEAD, required
        )
    newest_red = [check("CI OK"), check("CI OK", conclusion="failure", run_id=2)]
    with pytest.raises(chain.ChainError, match="failed"):
        chain.checks_pass(checks_reader(newest_red, [sonar]), HEAD, required)
    with pytest.raises(chain.ChainError, match="failed"):
        chain.checks_pass(
            checks_reader([check("CI OK")], [{"context": "SonarCloud", "state": "error"}]), HEAD, required
        )


def test_rules_without_required_checks_refuse_the_merge():
    with pytest.raises(chain.ChainError, match="unguarded"):
        chain.required_checks(reader({"rules/branches/main": [{"type": "pull_request"}]}))
    with pytest.raises(chain.ChainError, match="cannot read"):
        chain.required_checks(reader({}))


@pytest.mark.parametrize(
    ("changed", "refusal"),
    [
        (None, None),
        ("head", "head differs"),
        ("run", "or run moved"),
        ("tree", "merged with a different tree"),
    ],
)
def test_merge_is_pinned_to_the_verified_candidate(monkeypatch, changed, refusal):
    calls = []
    state = {"merged": changed == "tree"}

    def fake_run(argv, **_):
        calls.append(argv)
        state["merged"] = True
        return ""

    monkeypatch.setattr(chain, "run", fake_run)
    monkeypatch.setattr(
        chain,
        "verify_candidate",
        lambda *_: {"head": HEAD, "tree": TREE, "run_id": 78 if changed == "run" else 77},
    )

    def read(path):
        if path == "pulls/9":
            pull = pr(9, "release/v0.9.54")
            if changed == "head":
                pull["head"]["sha"] = OTHER
            return {**pull, "merged": state["merged"], "merge_commit_sha": TIP}
        return {
            f"commits/{HEAD}": {"parents": [{"sha": BASE}]},
            "commits/main": {"sha": BASE},
            f"commits/{TIP}": {
                "parents": [{"sha": BASE}],
                "commit": {
                    "tree": {"sha": OTHER if changed == "tree" else TREE},
                    "message": "Heinzel-Release-Tail: 1729",
                },
            },
            f"compare/{BASE}...{HEAD}": content(),
            "rules/branches/main": RULES,
            f"commits/{HEAD}/check-runs?per_page=100&page=1": {"check_runs": [check("CI OK")]},
            f"commits/{HEAD}/status?per_page=100&page=1": {
                "sha": HEAD,
                "total_count": 1,
                "statuses": [{"context": chain.DEFER_LATEST_STATUS}],
            },
            f"commits/{HEAD}/status": {"statuses": [{"context": "SonarCloud", "state": "success"}]},
        }.get(path)

    if refusal:
        with pytest.raises(chain.ChainError, match=refusal):
            chain.merge(read, 9, "0.9.54", "token", CANDIDATE_PROOF)
        assert calls == []
        return
    assert chain.merge(read, 9, "0.9.54", "token", CANDIDATE_PROOF, chain_run="1729") == TIP
    assert "--match-head-commit" in calls[0]
    assert calls[0][calls[0].index("--match-head-commit") + 1] == HEAD
    assert calls[0][calls[0].index("--body") + 1] == "Heinzel-Release-Tail: 1729"


def test_an_unmarked_merge_cannot_resume_as_a_deferred_chain_release():
    commit = {"parents": [{"sha": BASE}], "commit": {"tree": {"sha": TREE}, "message": "chore(release): v0.9.54 (#9)"}}
    merged = {"merged": True, "merge_commit_sha": TIP}
    with pytest.raises(chain.ChainError, match="does not carry"):
        chain.verified_merge(reader({f"commits/{TIP}": commit}), 9, merged, BASE, TREE, require_tail=True)
    assert chain.verified_merge(reader({f"commits/{TIP}": commit}), 9, merged, BASE, TREE) == TIP


def test_unmarked_candidate_never_reaches_chain_squash(monkeypatch):
    monkeypatch.setattr(chain, "run", lambda *_args, **_kwargs: pytest.fail("unmarked candidate must not be merged"))
    facts = {
        "pulls/9": {"head": {"sha": HEAD}},
        f"commits/{HEAD}/status?per_page=100&page=1": {"sha": HEAD, "total_count": 0, "statuses": []},
    }
    with pytest.raises(chain.ChainError, match="lacks its durable defer-Latest status"):
        chain.merge(reader(facts), 9, "0.9.54", "token", CANDIDATE_PROOF, chain_run="1729")


@pytest.mark.parametrize("read_back", [True, False])
def test_marks_exact_sha_and_reads_it_back_before_admission(monkeypatch, read_back):
    posts = []
    snapshots = []

    def read(path):
        snapshots.append(path)
        assert path == f"commits/{HEAD}/status?per_page=100&page=1"
        rows = [{"context": chain.DEFER_LATEST_STATUS}] if posts and read_back else []
        return {"sha": HEAD, "total_count": len(rows), "statuses": rows}

    monkeypatch.setattr(chain, "run", posts.append)
    if read_back:
        chain.mark_tail(read, HEAD)
        chain.mark_tail(read, HEAD)
    else:
        with pytest.raises(chain.ChainError, match="not visible"):
            chain.mark_tail(read, HEAD)
    assert len(posts) == 1
    assert posts[0][:5] == [
        "gh",
        "api",
        "--method",
        "POST",
        f"repos/{chain.REPOSITORY}/statuses/{HEAD}",
    ]
    assert len(snapshots) == (3 if read_back else 2)


def test_a_durable_status_on_the_last_page_never_becomes_legacy():
    root = f"commits/{HEAD}/status?per_page=100&page="
    facts = {
        root + "1": {"sha": HEAD, "total_count": 101, "statuses": [{"context": f"other-{n}"} for n in range(100)]},
        root + "2": {"sha": HEAD, "total_count": 101, "statuses": [{"context": chain.DEFER_LATEST_STATUS}]},
    }
    assert chain.tail_required(reader(facts), HEAD)
    facts[root + "2"]["total_count"] += 1
    with pytest.raises(chain.ChainError, match="incomplete or ambiguous"):
        chain.tail_required(reader(facts), HEAD)


def app_release(version, profile_bytes, wheel=WHEEL):
    name = f"heinzel-{version}-py3-none-any.whl"
    return {
        "tag_name": f"app-v{version}",
        "draft": False,
        "prerelease": False,
        "assets": [
            {"name": "standard.json", "digest": "sha256:" + hashlib.sha256(profile_bytes).hexdigest()},
            {"name": name, "digest": f"sha256:{wheel}"},
        ],
    }


def profile(version, wheel=WHEEL):
    name = f"heinzel-{version}-py3-none-any.whl"
    url = f"https://github.com/{chain.PLUGINS}/releases/download/app-v{version}/{name}"
    data = {
        "format": 2,
        "sdk": 1,
        "core_version": version,
        "artifacts": [{"name": "heinzel", "version": version, "filename": name, "sha256": wheel, "url": url}],
    }
    return json.dumps(data).encode()


def test_the_profile_must_select_the_released_core_wheel():
    content = profile("0.9.54")
    app = app_release("0.9.54", content)
    assert chain.validate_profile(content, "0.9.54", WHEEL, app) == hashlib.sha256(content).hexdigest()
    other = profile("0.9.54", wheel="9" * 64)
    other_app = app_release("0.9.54", other, wheel="9" * 64)
    with pytest.raises(chain.ChainError, match="another Core wheel"):
        chain.validate_profile(other, "0.9.54", WHEEL, other_app)
    with pytest.raises(chain.ChainError, match="provider digest"):
        chain.validate_profile(content + b" ", "0.9.54", WHEEL, app)


@pytest.mark.parametrize("publish_digest", [False, True])
@pytest.mark.parametrize("profile_digest", [False, True])
def test_each_plugin_artifact_needs_matching_provider_and_profile_digests(publish_digest, profile_digest):
    version = "0.9.54"
    filename = "heinzel_example-1.0-py3-none-any.whl"
    digest = "8" * 64
    plugin = {
        "name": "heinzel-example",
        "filename": filename,
        "url": f"https://github.com/{chain.PLUGINS}/releases/download/app-v{version}/{filename}",
    }
    if profile_digest:
        plugin["sha256"] = digest
    data = json.loads(profile(version))
    data["artifacts"].append(plugin)
    content = json.dumps(data).encode()
    app = app_release(version, content)
    asset = {"name": filename}
    if publish_digest:
        asset["digest"] = f"sha256:{digest}"
    app["assets"].append(asset)

    if publish_digest and profile_digest:
        assert chain.validate_profile(content, version, WHEEL, app) == hashlib.sha256(content).hexdigest()
    else:
        with pytest.raises(chain.ChainError, match=r"heinzel-example.*outside the app release"):
            chain.validate_profile(content, version, WHEEL, app)


def test_snapshot_waits_for_pypi_and_refuses_a_different_pypi_wheel(monkeypatch):
    content = profile("0.9.54")
    read = reader(
        {
            "releases/tags/v0.9.54": release("0.9.54", marker=False),
            "git/ref/tags/v0.9.54": {"ref": "refs/tags/v0.9.54", "object": {"type": "commit", "sha": TIP}},
        }
    )
    app = app_release("0.9.54", content)
    monkeypatch.setattr(chain, "pypi_wheel_digest", lambda _: None)
    with pytest.raises(chain.Wait, match="PyPI"):
        chain.snapshot(read, lambda _: app, "0.9.54", lambda _: content)
    monkeypatch.setattr(chain, "pypi_wheel_digest", lambda _: "0" * 64)
    with pytest.raises(chain.ChainError, match="differs"):
        chain.snapshot(read, lambda _: app, "0.9.54", lambda _: content)
    monkeypatch.setattr(chain, "pypi_wheel_digest", lambda _: WHEEL)
    snap = chain.snapshot(read, lambda _: app, "0.9.54", lambda _: content)
    assert snap["wheel_sha256"] == WHEEL
    assert snap["commit"] == TIP


@pytest.mark.parametrize("digest", [None, "0" * 64, WHEEL])
@pytest.mark.parametrize("held", [False, True])
def test_compose_wheel_output_requires_matching_pypi_publication(monkeypatch, tmp_path, digest, held):
    core = release("0.9.54", marker=False, prerelease=held)
    monkeypatch.setattr(chain, "get", reader({"releases/tags/v0.9.54": core}))
    monkeypatch.setattr(chain, "pypi_wheel_digest", lambda _: digest)
    output = tmp_path / "step-output"
    monkeypatch.setenv(chain.RUN_OUTPUT, str(output))
    result = chain.main(["core-published", "--version", "0.9.54", "--wait=-1"])
    if digest == WHEEL and not held:
        assert result == 0
        assert output.read_text() == (
            f"wheel_url=https://github.com/{chain.REPOSITORY}/releases/download/v0.9.54/heinzel-0.9.54-py3-none-any.whl\n"
        )
    else:
        assert result == 1
        assert not output.exists()


def test_an_rcs_wheel_is_verified_on_github_alone_only_while_its_upload_runs(monkeypatch, tmp_path):
    monkeypatch.setattr(chain, "pypi_wheel_digest", lambda _: pytest.fail("the upload may still run"))
    output = tmp_path / "step-output"
    monkeypatch.setenv(chain.RUN_OUTPUT, str(output))
    given = {f"releases/tags/v{RC}": release(RC, marker=False, prerelease=True)}
    monkeypatch.setattr(chain, "get", reader(given))
    assert chain.main(["core-published", "--version", RC, "--wait=-1", "--github-only"]) == 0
    assert output.read_text().endswith(f"/releases/download/v{RC}/heinzel-{RC}-py3-none-any.whl\n")
    output.unlink()
    given[f"releases/tags/v{RC}"]["prerelease"] = False
    assert chain.main(["core-published", "--version", RC, "--wait=-1", "--github-only"]) == 1
    monkeypatch.setattr(chain, "get", reader({"releases/tags/v0.9.54": release("0.9.54", marker=False)}))
    assert chain.main(["core-published", "--version", "0.9.54", "--wait=-1", "--github-only"]) == 1
    assert not output.exists()
    monkeypatch.setattr(chain, "get", reader({f"releases/tags/v{RC}": release(RC, marker=False, prerelease=True)}))
    monkeypatch.setattr(chain, "pypi_wheel_digest", lambda _: "0" * 64)
    assert chain.main(["core-published", "--version", RC, "--wait=-1"]) == 1  # the proof after the upload


@pytest.mark.parametrize(
    ("version", "yanked", "expected"),
    [("0.9.54", False, WHEEL), ("0.9.53", False, None), ("0.9.54", True, None)],
)
def test_pypi_metadata_must_name_the_exact_version_and_active_wheel(monkeypatch, version, yanked, expected):
    metadata = {
        "info": {"version": version},
        "urls": [{"filename": "heinzel-0.9.54-py3-none-any.whl", "digests": {"sha256": WHEEL}, "yanked": yanked}],
    }
    reply = SimpleNamespace(returncode=0, stdout=json.dumps(metadata))
    monkeypatch.setattr(chain.subprocess, "run", lambda *_args, **_kwargs: reply)
    assert chain.pypi_wheel_digest("0.9.54") == expected


def receipt(os_name, *, verdict="ACCEPTED", run_id="5", attempt="1", wheel=WHEEL):
    shards = {"public": ["1"], "update": ["2"], "plugins": ["3"], "browser": ["4"]}
    return {
        "schema": 2,
        "verdict": verdict,
        "public_path_proof": True,
        "expectation_supplied": True,
        "sharding": {"shards": shards, "proof_roots": {name: f"proof/{name}" for name in shards}},
        "ci": {"repository": chain.REPOSITORY, "run_id": run_id, "run_attempt": attempt, "runner_os": os_name},
        "published": {
            "expect_version": "0.9.54",
            "expect_app_version": "0.9.54",
            "core_wheel_sha256": wheel,
            "profile_sha256": PROFILE,
        },
    }


def write_receipts(folder, *, edit=None, **overrides):
    for os_name, artifact in chain.RECEIPTS.items():
        (folder / artifact).mkdir(parents=True)
        data = receipt(os_name, **overrides.get(os_name, {}))
        if edit and os_name == "macOS":
            edit(data)
        (folder / artifact / "result.json").write_text(json.dumps(data))


SNAP = {"version": "0.9.54", "wheel_sha256": WHEEL, "profile_sha256": PROFILE}


def test_both_first_attempt_receipts_accept(tmp_path):
    write_receipts(tmp_path)
    assert chain.judge(tmp_path, SNAP, "5", "1")[0] is True


@pytest.mark.parametrize(
    "overrides",
    [
        {"Linux": {"verdict": "REJECTED"}},
        {"macOS": {"wheel": "0" * 64}},
        {"macOS": {"run_id": "6"}},
    ],
)
def test_one_bad_receipt_rejects(tmp_path, overrides):
    write_receipts(tmp_path, **overrides)
    assert chain.judge(tmp_path, SNAP, "5", "1")[0] is False


@pytest.mark.parametrize(
    "edit",
    [
        lambda r: r.pop("sharding"),  # a serial receipt: acceptance must be the sharded workflow
        lambda r: r.update(schema=1),
        lambda r: r["sharding"]["proof_roots"].pop("browser"),  # a shard without its own proof
        lambda r: r.update(expectation_supplied=False),  # pinned to whatever was published, not the snapshot
    ],
    ids=["serial", "old-schema", "shard-without-proof", "unpinned"],
)
def test_only_a_pinned_sharded_reduction_counts(tmp_path, edit):
    write_receipts(tmp_path, edit=edit)
    good, lines = chain.judge(tmp_path, SNAP, "5", "1")
    assert good is False
    assert any(line.startswith("macOS:") and ("sharded" in line or "pinned" in line) for line in lines)


@pytest.mark.parametrize(
    "untested", [{"macOS": {"verdict": "REFUSED"}}, {"macOS": {"verdict": "REFUSED"}, "Linux": {"verdict": "REFUSED"}}]
)
def test_a_platform_that_could_not_be_tested_gives_no_verdict(tmp_path, untested):
    """GitHub's hourly limit says nothing about the release: it is no rejection, and never a pass."""
    write_receipts(tmp_path, **untested)
    with pytest.raises(chain.ChainError, match=r"REFUSED.*not tested, so no verdict, no marker"):
        chain.judge(tmp_path, SNAP, "5", "1")


@pytest.mark.parametrize("fault", [{"verdict": "REJECTED"}, {"wheel": "0" * 64}])
def test_a_fault_on_one_platform_rejects_although_the_other_could_not_be_tested(tmp_path, fault):
    write_receipts(tmp_path, macOS={"verdict": "REFUSED"}, Linux=fault)
    assert chain.judge(tmp_path, SNAP, "5", "1")[0] is False


def test_a_missing_receipt_is_incomplete_and_a_rerun_never_counts(tmp_path):
    with pytest.raises(chain.ChainError, match="no readable receipt"):
        chain.judge(tmp_path, SNAP, "5", "1")
    write_receipts(tmp_path, Linux={"attempt": "2"}, macOS={"attempt": "2"})
    with pytest.raises(chain.ChainError, match="first attempt"):
        chain.judge(tmp_path, SNAP, "5", "2")


def test_latest_only_after_the_marker_never_backwards(monkeypatch):
    calls = []
    monkeypatch.setattr(chain, "run", lambda argv, **_: calls.append(argv) or "")
    newer = reader({"releases/tags/v0.9.54": release("0.9.54"), "releases/latest": {"tag_name": "v0.9.55"}})
    with pytest.raises(chain.ChainError, match="newer"):
        chain.promote(newer, "0.9.54", SNAP)
    unknown = reader({"releases/tags/v0.9.54": release("0.9.54"), "releases/latest": {"tag_name": "unknown"}})
    with pytest.raises(chain.ChainError, match="Latest release is unverified"):
        chain.promote(unknown, "0.9.54", SNAP)
    unmarked = reader(
        {"releases/tags/v0.9.54": release("0.9.54", marker=False), "releases/latest": {"tag_name": "v0.9.53"}}
    )
    with pytest.raises(chain.ChainError, match="marker"):
        chain.promote(unmarked, "0.9.54", SNAP)
    changed = reader(
        {"releases/tags/v0.9.54": release("0.9.54", wheel="0" * 64), "releases/latest": {"tag_name": "v0.9.53"}}
    )
    with pytest.raises(chain.ChainError, match="wheel differs"):
        chain.promote(changed, "0.9.54", SNAP)
    assert calls == []


def test_the_marker_is_written_once(monkeypatch):
    monkeypatch.setattr(chain, "run", lambda *_, **__: pytest.fail("no upload over an existing marker"))
    with pytest.raises(chain.ChainError, match="terminal"):
        chain.publish_marker(reader({"releases/tags/v0.9.54": release("0.9.54")}), "0.9.54", {})
    data = chain.marker("0.9.54", "5", good=True, snap=SNAP)
    assert (data["project"], data["version"], data["accepted"], data["acceptance_run"]) == (
        "heinzel",
        "0.9.54",
        True,
        5,
    )


@pytest.mark.parametrize("accepted", [False, True])
def test_tail_promotes_only_after_its_independent_acceptance_receipts(tmp_path, monkeypatch, accepted):
    write_receipts(tmp_path, **({} if accepted else {"macOS": {"verdict": "REJECTED"}}))
    effects = []
    monkeypatch.setattr(chain, "snapshot", lambda *_: SNAP)
    monkeypatch.setattr(chain, "older_open", lambda *_: None)
    monkeypatch.setattr(chain, "release_of", lambda *_: None)
    monkeypatch.setattr(
        chain, "publish_marker", lambda _read, _version, data: effects.append(("marker", data["accepted"]))
    )
    monkeypatch.setattr(chain, "promote", lambda *_: effects.append(("latest", True)))
    args = SimpleNamespace(
        receipts=tmp_path,
        dry_run=False,
        run_id="5",
        attempt="1",
        version="0.9.54",
        wheel_sha256=SNAP["wheel_sha256"],
        profile_sha256=SNAP["profile_sha256"],
    )
    assert chain.cmd_verdict(args) == (0 if accepted else 1)
    assert effects == [("marker", True), ("latest", True)] if accepted else effects == [("marker", False)]


@pytest.mark.parametrize(
    ("change", "diagnostic"),
    [
        ("wheel", "differs from the acceptance snapshot"),
        ("profile", "differs from the acceptance snapshot"),
        ("older", "is still in its tail"),
    ],
)
def test_serial_verdict_rechecks_before_any_write_and_never_waits(tmp_path, monkeypatch, change, diagnostic):
    write_receipts(tmp_path)
    current = SNAP if change == "older" else {**SNAP, f"{change}_sha256": "0" * 64}
    monkeypatch.setattr(chain, "snapshot", lambda *_: current)
    rels = [release("0.9.54", marker=False), release("0.9.53", marker=False)]
    monkeypatch.setattr(chain, "get", reader(routes(rels=rels)))
    monkeypatch.setattr(chain, "poll", lambda *_: pytest.fail("the shared writer cannot wait"))
    monkeypatch.setattr(chain, "publish_marker", lambda *_: pytest.fail("an unverified verdict cannot write a marker"))
    monkeypatch.setattr(chain, "promote", lambda *_: pytest.fail("an unverified verdict cannot promote"))
    args = SimpleNamespace(receipts=tmp_path, dry_run=False, run_id="5", attempt="1", **SNAP)
    with pytest.raises(chain.ChainError, match=diagnostic):
        chain.cmd_verdict(args)


def test_the_read_only_wait_can_poll_an_older_tail(monkeypatch):
    open_release = [release("0.9.53", marker=False)]
    completed_release = [release("0.9.53")]
    inventories = iter([open_release, completed_release])
    monkeypatch.setattr(chain, "get", lambda path: next(inventories) if path == "releases?per_page=100" else None)
    sleeps = []
    monkeypatch.setattr(chain.time, "sleep", sleeps.append)
    monkeypatch.setattr(chain, "run", lambda *_a, **_kw: pytest.fail("the older-tail wait tried a command write"))
    assert chain.main(["wait-older", "--version", "0.9.54", "--wait", "60"]) == 0
    assert sleeps == [chain.POLL]


def marked_release(change):
    data = chain.marker("0.9.54", "5", good=True, snap=SNAP)
    if change == "rejected":
        data["accepted"] = False
    elif change in ("wheel", "profile"):
        data[f"{change}_sha256"] = "0" * 64
    elif change == "legacy":
        del data["profile_sha256"]
    raw = json.dumps(data).encode()
    rel = release("0.9.54")
    rel["assets"][-1]["digest"] = "sha256:" + ("0" * 64 if change == "digest" else hashlib.sha256(raw).hexdigest())
    origin = run_row(event="workflow_dispatch", run_id=5)
    origin.update(path=".github/workflows/release-tail.yml", display_title="Release tail v0.9.54")
    if change == "origin":
        origin["run_attempt"] = 2
    return rel, raw, origin


@pytest.mark.parametrize("change", [None, "rejected", "wheel", "profile", "digest", "origin", "legacy"])
def test_resume_requires_original_accepted_marker_and_matching_bytes(monkeypatch, change):
    rel, raw, origin = marked_release(change)
    monkeypatch.setattr(chain, "fetch", lambda _: raw)
    read = reader({"releases/tags/v0.9.54": rel, "actions/runs/5": origin})
    if change is None:
        chain.resume_marker(read, "0.9.54", SNAP)
    else:
        with pytest.raises(chain.ChainError):
            chain.resume_marker(read, "0.9.54", SNAP)


@pytest.mark.parametrize("accepted", [False, True])
def test_retry_rechecks_acceptance_before_resuming_latest(tmp_path, monkeypatch, accepted):
    write_receipts(tmp_path, **({} if accepted else {"macOS": {"verdict": "REJECTED"}}))
    effects = []
    monkeypatch.setattr(chain, "snapshot", lambda *_: SNAP)
    monkeypatch.setattr(chain, "older_open", lambda *_: None)
    monkeypatch.setattr(chain, "release_of", lambda *_: release("0.9.54"))
    monkeypatch.setattr(chain, "resume_marker", lambda *_: effects.append("authenticated"))
    monkeypatch.setattr(chain, "existing_marker", lambda *_: ({"accepted": True}, b"", ""))
    monkeypatch.setattr(chain, "promote", lambda *_: effects.append("latest"))
    args = SimpleNamespace(
        receipts=tmp_path,
        dry_run=False,
        run_id="5",
        attempt="1",
        version="0.9.54",
        wheel_sha256=WHEEL,
        profile_sha256=PROFILE,
    )
    if accepted:
        assert chain.cmd_verdict(args) == 0
        assert effects == ["authenticated", "latest"]
    else:
        with pytest.raises(chain.ChainError, match="fresh acceptance rejected"):
            chain.cmd_verdict(args)
        assert not effects


def git(cwd, *args):
    done = subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True, timeout=scaled(60)
    )
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.name", "t")
    git(tmp_path, "config", "user.email", "t@example.invalid")
    for name in ("pyproject.toml", "uv.lock", "CHANGELOG.md", "README.md"):
        (tmp_path / name).write_text("0\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "fix: base")
    git(tmp_path, "switch", "-qc", "release/v0.9.54")
    return tmp_path, git(tmp_path, "rev-parse", "HEAD")


def release_commit(cwd, *files, subject="chore(release): v0.9.54"):
    for name in files:
        (cwd / name).write_text("1\n")
    git(cwd, "commit", "-qam", subject)


def test_scope_accepts_only_the_release_files(repo):
    cwd, base = repo
    release_commit(cwd, "pyproject.toml", "uv.lock", "CHANGELOG.md")
    assert chain.verify_scope(cwd, base, "0.9.54") == git(cwd, "rev-parse", "HEAD")


@pytest.mark.parametrize(
    ("files", "subject", "match"),
    [
        (("pyproject.toml", "uv.lock", "README.md"), "chore(release): v0.9.54", "outside"),
        (("pyproject.toml",), "chore(release): v0.9.54", "no version and lock"),
        (("pyproject.toml", "uv.lock"), "chore(release): v0.9.55", "titled"),
    ],
)
def test_scope_refuses_anything_else(repo, files, subject, match):
    cwd, base = repo
    release_commit(cwd, *files, subject=subject)
    with pytest.raises(chain.ChainError, match=match):
        chain.verify_scope(cwd, base, "0.9.54")


def test_scope_refuses_two_commits_or_another_base(repo):
    cwd, base = repo
    release_commit(cwd, "pyproject.toml", "uv.lock")
    release_commit(cwd, "CHANGELOG.md")
    with pytest.raises(chain.ChainError, match="one commit"):
        chain.verify_scope(cwd, base, "0.9.54")


def test_audit_notes_reads_the_new_section(repo):
    cwd, base = repo
    git(cwd, "tag", "v0.9.53", base)
    (cwd / "README.md").write_text("2\n")
    git(cwd, "commit", "-qam", "fix: later")
    later = git(cwd, "rev-parse", "HEAD")
    (cwd / "CHANGELOG.md").write_text(f"## [0.9.54]\n\n- later ({later})\n\n## [0.9.53]\n")
    chain.audit_notes(cwd, "0.9.53", later, "0.9.54")
    (cwd / "CHANGELOG.md").write_text(f"## [0.9.54]\n\n- none\n\n## [0.9.53]\n- {later}\n")
    with pytest.raises(chain.ChainError, match="do not name"):
        chain.audit_notes(cwd, "0.9.53", later, "0.9.54")
    (cwd / "CHANGELOG.md").write_text(f"## [0.9.54]\n\n- 0.9.54 combine of 7 and 8 ({later})\n\n## [0.9.53]\n")
    with pytest.raises(chain.ChainError, match="show a combine instead of one entry per change"):
        chain.audit_notes(cwd, "0.9.53", later, "0.9.54")


# ------------------------------------------------------------------------------------------------ dry runs

CUT = "9" * 40


def pinned_routes(**kwargs):
    found = routes(**kwargs)
    found[f"compare/{TIP}...main"] = {"status": "ahead"}
    found[f"compare/{CUT}...main"] = {"status": "diverged"}
    return found


def test_a_pinned_plan_replans_the_cut_whatever_is_in_flight():
    rels = [release("0.9.54", marker=False), release("0.9.53")]
    read = reader(pinned_routes(rels=rels, prs=[pr(9, "release/v0.9.54")]))
    result = chain.plan(read, "0.9.54", auto=False, tip=TIP, pinned=True)
    assert (result["phase"], result["version"], result["base"], result["previous"]) == ("cut", "0.9.54", TIP, "0.9.53")


@pytest.mark.parametrize(
    ("version", "tip", "match"),
    [("", TIP, "needs the version"), ("0.9.54", CUT, "not a commit of main"), ("0.9.54", "abc", "full commit SHA")],
)
def test_a_pinned_plan_needs_a_version_and_a_commit_of_main(version, tip, match):
    with pytest.raises(chain.ChainError, match=match):
        chain.plan(reader(pinned_routes()), version, auto=False, tip=tip, pinned=True)


def test_a_real_plan_refuses_a_pinned_cut(capsys):
    assert chain.main(["plan", "--tip", TIP, "--version", "0.9.54", "--pinned"]) == 1
    assert "dry run only" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ([run_row(), macos_run()], "Linux push 7 and macOS dispatch 9"),
        ([run_row(status="queued", conclusion=None)], "would wait"),
        ([run_row(attempt=2)], "would refuse"),
    ],
)
def test_a_dry_plan_reports_the_gate_and_never_waits(rows, expected):
    result, lines = chain.dry_plan(reader(pinned_routes(runs=rows)), "0.9.54", tip=TIP, pinned=True)
    assert result["phase"] == "cut"
    assert len(lines) == 1
    assert expected in lines[0]


def test_a_dry_plan_turns_a_refusal_into_its_phase():
    rels = [release("0.9.53", marker=False), release("0.9.52", marker=False), release("0.9.51")]
    result, _ = chain.dry_plan(reader(pinned_routes(rels=rels)), "0.9.54", tip=TIP, pinned=True)
    assert result["phase"] == "refused"
    assert "at most 2 in flight" in result["reason"]


def test_the_release_pr_of_a_version_is_the_newest_same_repo_one():
    rows = [
        pr(9, "release/v0.9.54"),
        pr(12, "release/v0.9.54", repo="someone/fork"),
        pr(11, "release/v0.9.54", title="x"),
        pr(10, "release/v0.9.54"),
    ]
    assert chain.release_pr_number(reader({"pulls": rows}), "0.9.54") == 10
    assert chain.release_pr_number(reader({"pulls": []}), "0.9.54") is None


def test_the_dry_candidate_verdict(monkeypatch):
    rows = [pr(9, "release/v0.9.54")]
    parents = {"parents": [{"sha": TIP}]}
    read = reader({"pulls": rows, "pulls/9": rows[0] | {"state": "open"}, f"commits/{HEAD}": parents})
    closed = reader({"pulls": rows, "pulls/9": rows[0] | {"state": "closed"}})
    good, lines = chain.dry_candidate(closed, "0.9.54", TIP)
    assert good is True
    assert "only while its PR is open" in lines[0]
    none = ["candidate: no release PR of v0.10.0; no candidate verdict"]
    assert chain.dry_candidate(read, "0.10.0", "") == (True, none)

    def finished(_read, number, version):
        assert (number, version) == (9, "0.9.54")
        return {"run_id": 77, "head": HEAD}

    monkeypatch.setattr(chain, "verify_candidate", finished)
    good, lines = chain.dry_candidate(read, "0.9.54", TIP)
    assert good is True
    assert "OK, run 77" in lines[0]
    good, lines = chain.dry_candidate(read, "0.9.54", CUT)
    assert good is False
    assert "not on the cut SHA" in lines[-1]

    def running(*_):
        msg = "candidate CI is running"
        raise chain.Wait(msg)

    monkeypatch.setattr(chain, "verify_candidate", running)
    assert chain.dry_candidate(read, "0.9.54", TIP)[0] is True

    def refused(*_):
        msg = "the candidate is refused: partial"
        raise chain.ChainError(msg)

    monkeypatch.setattr(chain, "verify_candidate", refused)
    good, lines = chain.dry_candidate(read, "0.9.54", TIP)
    assert good is False
    assert "REFUSED" in lines[0]


def test_the_dry_candidate_never_merges_or_writes(monkeypatch):
    monkeypatch.setattr(chain, "run", lambda *_a, **_k: pytest.fail("a dry candidate ran a command"))
    monkeypatch.setattr(chain, "post_check", lambda *_a: pytest.fail("a dry candidate posted a check"))
    monkeypatch.setattr(chain, "get", reader({"pulls": []}))
    assert chain.main(["candidate", "--dry-run", "--version", "0.9.54"]) == 0
    assert chain.main(["candidate", "--version", "0.9.54"]) == 1  # a real candidate needs its PR


def test_the_real_receipts_of_a_sharded_release_are_judged_by_the_same_rules():
    """The workflow pins the sharded acceptance by workflow_call; the verdict reads its result artifacts."""
    workflow = (ROOT / ".github/workflows/release-tail.yml").read_text()
    assert "uses: ./.github/workflows/acceptance.yml" in workflow
    acceptance = (ROOT / ".github/workflows/acceptance.yml").read_text()
    assert "workflow_call:" in acceptance
    assert "reduce.py --release" in acceptance
    for artifact in chain.RECEIPTS.values():
        assert artifact.removesuffix(artifact.rsplit("-", 1)[1]) + "${{ matrix.runner_os }}" in acceptance


# ------------------------------------------------------------------------------------------------ R3, R4, probe

TREE, PRHEAD = "7" * 40, "8" * 40
CANDIDATE_PROOF = (HEAD, TREE, "77")


@pytest.mark.parametrize(
    ("variant", "expected"),
    [
        ("exact", "publication is pending"),
        ("other-tree", "different tree"),
        ("other-parent", "did not merge as one commit"),
        ("unrelated-pr", "is not the release PR"),
        ("ambiguous", "ambiguous unpublished"),
        ("unnumbered", "ambiguous unpublished"),
    ],
)
def test_plan_refuses_a_second_cut_after_an_unpublished_merge(variant, expected):
    subject = "chore(release): v0.9.54" if variant == "unnumbered" else "chore(release): v0.9.54 (#9)"
    commits = [{"sha": TIP, "commit": {"message": subject}}]
    if variant == "ambiguous":
        commits.append({"sha": OTHER, "commit": {"message": "chore(release): v0.9.55 (#10)"}})
    data = routes()
    pull = pr(9, "fix/other", title="fix: other") if variant == "unrelated-pr" else pr(9, "release/v0.9.54")
    data.update(
        {
            f"compare/v0.9.53...{TIP}": {"total_commits": len(commits), "commits": commits},
            "pulls/9": pull
            | {
                "base": {"ref": "main", "repo": {"full_name": chain.REPOSITORY}},
                "merged": True,
                "merge_commit_sha": TIP,
            },
            f"compare/{TIP}...main": {"status": "identical"},
            f"compare/{BASE}...{HEAD}": content(),
            f"commits/{HEAD}": {"parents": [{"sha": BASE}], "commit": {"tree": {"sha": TREE}}},
            f"commits/{TIP}": {
                "parents": [{"sha": OTHER if variant == "other-parent" else BASE}],
                "commit": {"tree": {"sha": OTHER if variant == "other-tree" else TREE}},
            },
        }
    )
    for requested in ("", "0.9.54", "0.9.55"):
        result, _ = chain.dry_plan(reader(data), requested, tip=TIP, pinned=False)
        assert result["phase"] == "refused"
        assert expected in result["reason"]
        if variant == "exact":
            assert TIP in result["reason"]


def test_an_unpublished_release_candidate_merge_blocks_a_cut_too():
    data = routes()
    data[f"compare/v0.9.53...{TIP}"] = {
        "total_commits": 1,
        "commits": [{"commit": {"message": "chore(release): v0.9.54rc1"}}],
    }
    result, _ = chain.dry_plan(reader(data), "", tip=TIP, pinned=False)
    assert result["phase"] == "refused"
    assert "ambiguous unpublished" in result["reason"]


def test_the_chain_cuts_rc1_rc2_and_the_final_after_them():
    """Main reads 0.9.54rc1, then rc2: each next cut is the exact version, and a published candidate blocks nothing."""
    merged = []
    for version in ("0.9.54rc1", "0.9.54rc2", "0.9.54"):
        data = routes(commits=[*merged, "fix(web): a (#1)"])
        for done in merged:
            tag = done.split(": ")[1].split(" ")[0]
            data[f"releases/tags/{tag}"] = release(tag[1:], prerelease=True, marker=False)
        result = chain.plan(reader(data), version, auto=False, tip=TIP)
        assert (result["phase"], result["version"], result["bump"], result["previous"]) == (
            "cut",
            version,
            version,
            "0.9.53",
        )
        merged.append(f"chore(release): v{version} (#{len(merged) + 20})")


def test_an_unpublished_release_candidate_merge_still_blocks_the_final():
    data = routes()
    data[f"compare/v0.9.53...{TIP}"] = {
        "total_commits": 1,
        "commits": [{"sha": TIP, "commit": {"message": "chore(release): v0.9.54rc1"}}],
    }
    with pytest.raises(chain.ChainError, match="ambiguous unpublished"):
        chain.plan(reader(data), "0.9.54", auto=False, tip=TIP)


def test_plan_cuts_a_release_candidate_by_its_exact_version():
    result = chain.plan(reader(routes()), "0.9.54rc1", auto=False, tip=TIP)
    assert (result["phase"], result["version"], result["bump"], result["previous"]) == (
        "cut",
        "0.9.54rc1",
        "0.9.54rc1",
        "0.9.53",
    )


@pytest.mark.parametrize(
    ("channels", "version", "refused"),
    [
        ("rc", "0.9.54rc1", True),
        ("stable, rc", "0.9.54rc1", True),
        ("rc", "0.9.54", False),  # finals keep the release PR
        ("", "0.9.54rc1", False),  # before the owner's last switch, a candidate still has its release PR
        ("stable", "0.9.54rc1", False),
        ("edgy", "0.9.54rc1", False),
    ],
)
def test_a_candidate_release_pr_is_retired_once_candidates_are_cut_on_their_branch(
    monkeypatch, capsys, channels, version, refused
):
    monkeypatch.setattr(chain, "get", reader(routes() | {"rulesets": []}))
    monkeypatch.setattr(chain, "main_gate", lambda *_: "Linux push 7")
    monkeypatch.setenv("RELEASE_CHANNELS", channels)
    phases = []
    monkeypatch.setattr(chain, "output", lambda found: phases.append(found["phase"]))
    code = chain.main(["plan", "--tip", TIP, "--version", version, "--wait", "0"])
    out = capsys.readouterr().out
    assert code == (1 if refused else 0), out
    assert ("never by a release PR" in out) is refused
    assert phases == ([] if refused else ["cut"])  # a refused real plan outputs nothing: no job after it runs
    assert chain.main(["plan", "--tip", TIP, "--version", version, "--dry-run"]) == 0
    assert phases[-1] == ("refused" if refused else "cut")


def tag_ruleset(pattern="refs/tags/v*rc*", rule="creation", enforcement="active"):
    return {
        "id": 5,
        "enforcement": enforcement,
        "target": "tag",
        "conditions": {"ref_name": {"include": [pattern], "exclude": []}},
        "rules": [{"type": rule}],
        "bypass_actors": [{"actor_type": "DeployKey"}],
    }


def rulesets_read(*found, broken=False):
    def read(path):
        if broken:
            msg = "boom"
            raise chain.ChainError(msg)
        if path.startswith("rulesets?"):
            return [{"id": one["id"], "enforcement": one["enforcement"]} for one in found]
        return next((one for one in found if path == f"rulesets/{one['id']}"), None)

    return read


@pytest.mark.parametrize("phase", ["cut", "candidate"])
@pytest.mark.parametrize(
    ("read", "channels", "refused"),
    [
        (rulesets_read(tag_ruleset()), "", "creation of v*rc* tags is restricted"),
        (rulesets_read(tag_ruleset("refs/tags/v*")), "", "creation of v*rc* tags is restricted"),
        (rulesets_read(broken=True), "", "cannot be read"),
        (rulesets_read(), "rc", "RELEASE_CHANNELS names rc"),
        (rulesets_read(), "", ""),
        (rulesets_read(tag_ruleset(rule="update")), "", ""),  # B4a alone does not stop the tag push
        (rulesets_read(tag_ruleset(enforcement="evaluate")), "", ""),
    ],
    ids=["rc-rule", "v-rule", "unreadable", "rc", "none", "update-only", "evaluate-only"],
)
def test_an_rc_release_pr_is_refused_by_the_tag_ruleset_in_every_phase_and_finals_are_not(
    phase, read, channels, refused
):
    plan = chain.step_plan("0.9.54rc1", phase, "x")
    result = chain.retired_candidate_pr(plan, channels, read)
    assert (result["phase"] == "refused") is bool(refused)
    assert refused in result["reason"] if refused else result == plan
    final = chain.step_plan("0.9.54", phase, "x")
    assert chain.retired_candidate_pr(final, channels, read) == final
    assert chain.rc_release_pr_refusal("0.9.54", channels, read) == ""


@pytest.mark.parametrize(
    ("version", "read", "code"),
    [
        ("0.9.54rc1", rulesets_read(tag_ruleset()), 1),
        ("0.9.54rc1", rulesets_read(broken=True), 1),
        ("0.9.54", rulesets_read(tag_ruleset()), None),
        ("0.9.54", rulesets_read(broken=True), None),
    ],
    ids=["rc-rule", "rc-unreadable", "final-rule", "final-unreadable"],
)
def test_merge_refuses_an_rc_release_pr_before_main_changes_and_never_a_final(monkeypatch, capsys, version, read, code):
    monkeypatch.setattr(chain, "get", read)
    monkeypatch.setenv("RELEASE_TOKEN", "t")
    monkeypatch.setenv("GITHUB_RUN_ID", "5")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    monkeypatch.setenv("RELEASE_CHANNELS", "")
    reached = []

    def stop(*_a, **_k):
        reached.append(True)
        msg = "reached the merge"
        raise chain.ChainError(msg)

    monkeypatch.setattr(chain, "merge", stop)
    args = ["merge", "--pr", "7", "--version", version, "--candidate-head", "a" * 40]
    args += ["--candidate-tree", "b" * 40, "--candidate-run", "9", "--wait", "0"]
    if code is None:
        assert chain.main(args) == 1
        assert reached
        assert "reached the merge" in capsys.readouterr().out
    else:
        assert chain.main(args) == code
        assert not reached
        assert "release candidate" in capsys.readouterr().out


def test_the_chain_reads_the_channel_switch_where_it_plans():
    workflow = (ROOT / ".github/workflows/release-chain.yml").read_text()
    plan = workflow[workflow.index("      - id: plan\n") : workflow.index("\n  cut:")]
    assert "          RELEASE_CHANNELS: ${{ vars.RELEASE_CHANNELS }}" in plan
    assert "scripts/release_chain.py plan" in plan


def test_the_merge_step_reads_the_channel_switch_where_it_merges():
    workflow = (ROOT / ".github/workflows/release-chain.yml").read_text()
    merge = workflow[workflow.index("      - id: merge\n") : workflow.index("\n      - name: Lift the freeze")]
    assert "          RELEASE_CHANNELS: ${{ vars.RELEASE_CHANNELS }}" in merge
    assert "scripts/release_chain.py merge" in merge


def test_a_release_title_in_an_unrelated_commit_body_does_not_block_a_cut():
    data = routes(commits=["fix: keep a release note\n\nchore(release): v0.9.54 (#9)"])
    assert chain.plan(reader(data), "", auto=False, tip=TIP)["phase"] == "cut"


def test_compose_runs_only_after_core_publication_is_proven_and_snapshot_waits_for_both():
    workflow = (ROOT / ".github/workflows/release-tail.yml").read_text()
    publish = workflow[workflow.index("\n  publish:") : workflow.index("\n  acceptance:")]
    upload = publish.index("Publish the exact GitHub release bytes to PyPI")
    proof = publish.index("id: core-published")
    compose = publish.index("Compose the standard app")
    assert upload < proof < compose < publish.index("id: snapshot")
    assert "scripts/release_chain.py core-published" in publish[proof:compose]
    assert "steps.core-published.outputs.wheel_url" in publish[compose:]
    assert "curl -fsSIL" in publish[compose : publish.index("gh workflow run compose.yml")]


def _applies(step, **commit):
    """Whether a step of the tail's publish job runs, by the outputs of its step `commit`."""
    condition = step.get("if", "'true' == 'true'")
    for name, value in commit.items():
        condition = condition.replace(f"steps.commit.outputs.{name}", repr(value))
    return eval(condition.replace("&&", " and "), {"__builtins__": {}})  # noqa: S307 - the workflow's own text


@pytest.mark.parametrize(
    ("candidate", "pypi", "proofs"),
    [
        ("false", "true", ["before compose"]),  # a final's app becomes Latest: only from a wheel PyPI serves
        ("true", "true", ["after compose"]),  # an rc
        ("true", "false", []),  # a candidate under its plain number: PyPI must have nothing
    ],
)
def test_only_an_rc_is_composed_beside_its_upload_and_every_upload_is_verified_before_the_snapshot(
    candidate, pypi, proofs
):
    import yaml

    workflow = yaml.safe_load((ROOT / ".github/workflows/release-tail.yml").read_text())
    steps = [s for s in workflow["jobs"]["publish"]["steps"] if _applies(s, candidate=candidate, pypi=pypi)]
    index = {step["id"]: number for number, step in enumerate(steps) if "id" in step}
    recorded = [n for n, step in enumerate(steps) if "status pypi success" in step.get("run", "")]
    assert ["before compose" if n < index["compose"] else "after compose" for n in recorded] == proofs
    assert all(n < index["snapshot"] for n in recorded)
    assert ("pypi" in index) == (pypi == "true")
    if proofs == ["after compose"]:
        (number,) = recorded
        proof = steps[number]["run"]
        watched, verified, done = (
            proof.index(t) for t in (" run-succeeded ", " core-published ", "status pypi success")
        )
        assert watched < verified < done
        assert steps[number]["name"].startswith("Verify PyPI serves ")
        assert "--github-only" not in proof
        assert steps[number]["env"]["PYPI_RUN"] == "${{ steps.pypi.outputs.run }}"
    rc = "steps.commit.outputs.candidate == 'true' && steps.commit.outputs.pypi == 'true'"
    assert steps[index["core-published"]]["env"]["GITHUB_ONLY"] == f"${{{{ {rc} && '--github-only' || '' }}}}"
    assert steps[index["core-published"]]["name"].startswith(f"Verify ${{{{ {rc} && 'GitHub' || 'PyPI' }}}} serves ")
    assert '${GITHUB_ONLY:+"$GITHUB_ONLY"}' in steps[index["core-published"]]["run"]


@pytest.mark.parametrize(
    ("before", "used"), [("41 completed", 42), ("0 completed", 42), ("41 in_progress", 41), ("41 queued", 41)]
)
@pytest.mark.parametrize(("rc", "watched"), [("true", False), ("false", True)])
def test_the_upload_of_an_rc_is_started_and_named_and_a_finals_is_awaited(tmp_path, rc, watched, before, used):
    """An upload that a failed tail left running is taken over: two uploads of one version never run."""
    import yaml

    workflow = yaml.safe_load((ROOT / ".github/workflows/release-tail.yml").read_text())
    (step,) = [s for s in workflow["jobs"]["publish"]["steps"] if s.get("id") == "pypi"]
    assert step["env"]["RC"] == "${{ steps.commit.outputs.candidate }}"
    calls, output = tmp_path / "calls", tmp_path / "output"
    (tmp_path / "curl").write_text("#!/bin/sh\nexit 22\n")  # PyPI does not have the version yet
    (tmp_path / "gh").write_text(
        f'#!/bin/sh\necho "$*" >> "{calls}"\n'
        f'if [ "$1 $2" = "run list" ]; then grep -q "^workflow run" "{calls}" && echo 42 || echo {before}; fi\n'
    )
    (tmp_path / "uv").write_text(f'#!/bin/sh\necho "$*" >> "{calls}"\n')
    for name in ("curl", "gh", "uv"):
        (tmp_path / name).chmod(0o755)
    subprocess.run(
        ["/bin/bash", "-e", "-o", "pipefail", "-c", step["run"]],
        env={
            "PATH": f"{tmp_path}:/usr/bin:/bin",
            "VERSION": "0.9.99rc1" if rc == "true" else "0.9.99",
            "GITHUB_REPOSITORY": "o/r",
            "GITHUB_OUTPUT": str(output),
            "RC": rc,
        },
        check=True,
        timeout=scaled(60),
    )
    assert output.read_text() == f"run={used}\n"
    made = calls.read_text().splitlines()
    assert any(f"scripts/release_chain.py run-succeeded --run {used} --wait " in call for call in made) is watched
    assert sum(call.startswith("workflow run pypi.yml") for call in made) == (used == 42)


@pytest.mark.parametrize("unread", [None, chain.ChainError("GitHub read actions/runs/42 failed: HTTP 502")])
def test_a_run_github_does_not_show_yet_is_waited_for(monkeypatch, unread):
    """v0.9.99rc73: the upload was 14 seconds old, GitHub knew no jobs of it yet, and the whole tail ended."""
    answers = iter(
        [unread, {"status": "queued"}, {"status": "in_progress"}, {"status": "completed", "conclusion": "success"}]
    )
    read = []

    def get(path):
        read.append(path)
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    sleeps = []
    monkeypatch.setattr(chain, "get", get)
    monkeypatch.setattr(chain.time, "sleep", sleeps.append)
    assert chain.main(["run-succeeded", "--run", "42", "--wait", "60"]) == 0
    assert read == ["actions/runs/42"] * 4  # never its list of jobs, which comes later than the run itself
    assert sleeps == [chain.POLL] * 3


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out", None])
def test_a_run_that_did_not_succeed_ends_the_wait_at_once(monkeypatch, capsys, conclusion):
    monkeypatch.setattr(chain, "get", lambda _path: {"status": "completed", "conclusion": conclusion})
    monkeypatch.setattr(chain.time, "sleep", lambda _s: pytest.fail("a run that ended is not waited for"))
    assert chain.main(["run-succeeded", "--run", "42", "--wait", "60"]) == 1
    assert "/actions/runs/42" in capsys.readouterr().out


def test_a_run_that_is_never_shown_ends_the_wait_red(monkeypatch, capsys):
    monkeypatch.setattr(chain, "get", lambda _path: None)
    monkeypatch.setattr(chain.time, "sleep", lambda _s: None)
    assert chain.main(["run-succeeded", "--run", "42", "--wait", "-1"]) == 1
    assert "timed out" in capsys.readouterr().out


def _jobs(workflow: str) -> dict[str, Any]:
    import yaml

    return yaml.safe_load((ROOT / ".github/workflows" / workflow).read_text())["jobs"]


def _waits(job: dict[str, Any]) -> list[int]:
    """The seconds a job waits for each run it started."""
    runs = "\n".join(step.get("run", "") for step in job.get("steps", ()))
    return [int(wait) for wait in re.findall(r' run-succeeded --run "\$\w+" --wait (\d+)$', runs, re.MULTILINE)]


def test_a_wait_for_a_run_is_as_long_as_the_run_may_take_and_ends_before_its_job():
    """A good run is never called red for taking long: a release tag run took 32 minutes on 25 December.

    The job itself would end without a word on which run it waited for.
    """
    workflows = [path.name for path in (ROOT / ".github/workflows").glob("*.yml")]
    waits = {(name, key): _waits(job) for name in workflows for key, job in _jobs(name).items()}
    assert {where for where, found in waits.items() if found} == {
        ("release-chain.yml", "publish"),
        ("release-tail.yml", "publish"),
    }
    texts = [(ROOT / ".github/workflows" / name).read_text() for name in workflows]
    assert sum(map(len, waits.values())) == sum(text.count(" run-succeeded ") for text in texts)

    # The whole Publish may take longer than the job that waits for it, so that job's own time is the limit: without
    # its setup and the up to 6 minutes until the run is there.
    (wait,) = waits["release-chain.yml", "publish"]
    assert 8 <= _jobs("release-chain.yml")["publish"]["timeout-minutes"] - wait / 60 <= 12

    upload = sum(job["timeout-minutes"] for job in _jobs("pypi.yml").values())  # one after the other
    for wait in waits["release-tail.yml", "publish"]:  # a final's upload, and an rc's
        assert upload < wait / 60 < _jobs("release-tail.yml")["publish"]["timeout-minutes"] / 2


def test_nobody_waits_for_a_run_without_saying_how_long():
    with pytest.raises(SystemExit):
        chain.main(["run-succeeded", "--run", "42"])


def test_no_workflow_watches_a_run_by_its_jobs():
    """`gh run watch` reads the jobs first and gives up on the 404 of a run GitHub made a moment ago."""
    workflows = (ROOT / ".github/workflows").glob("*.yml")
    assert [path.name for path in workflows if "gh run watch" in path.read_text()] == []


def test_the_token_reaches_the_probe_only_on_a_dispatched_dry_run_from_main():
    workflow = (ROOT / ".github/workflows/release-chain.yml").read_text()
    probe = workflow[workflow.index("\n  probe:") : workflow.index("\n  dry-candidate:")]
    assert "github.event_name == 'workflow_dispatch'" in probe
    assert "github.ref == 'refs/heads/main'" in probe
    assert "inputs.probe" in probe
    assert "inputs.dry_run" in probe


def test_hosted_release_writes_stay_inactive_until_queue_and_freeze_are_protected():
    import yaml

    workflows = ROOT / ".github/workflows"
    chain_source = (workflows / "release-chain.yml").read_text()
    mode = chain_source.split("id: mode", 1)[1].split("id: plan", 1)[0]
    assert "token probes are disabled" in mode
    assert "hosted release writes require the protected freeze and queue integration" in mode
    assert "dry=false" not in mode
    source = yaml.load((workflows / "release-freeze.yml").read_text(), Loader=yaml.BaseLoader)
    assert "workflow_call" not in source["on"]
    for job_name in ("freeze", "sync"):
        assert source["jobs"][job_name]["if"] == "github.event_name == 'workflow_call'"
    # ADR 0172: the tail runs, dispatched on main by Release tag after Publish (or again to resume); never called.
    tail = yaml.load((workflows / "release-tail.yml").read_text(), Loader=yaml.BaseLoader)
    assert "workflow_call" not in tail["on"]
    assert (
        tail["jobs"]["publish"]["if"] == "github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main'"
    )
    publish = (workflows / "publish.yml").read_text()
    assert "DEFER_LATEST: ${{ steps.latest.outputs.defer_latest }}" in publish
    assert "true) latest=(--latest=false) ;;" in publish


@pytest.mark.parametrize(
    ("inputs", "accepted"),
    [
        (("workflow_dispatch", False, False, "refs/heads/main"), False),
        (("schedule", False, False, "refs/heads/main"), False),
        (("workflow_dispatch", True, True, "refs/heads/main"), False),
        (("workflow_dispatch", False, False, "refs/heads/old-release-workflow"), False),
        (("workflow_dispatch", True, False, "refs/heads/main"), True),
        (("pull_request", False, False, "refs/pull/1/merge"), True),
    ],
)
def test_release_mode_never_grants_a_hosted_writer(tmp_path, inputs, accepted):
    """Execute the shipped admission step, including scheduled and stale-ref inputs."""
    import yaml

    workflow = yaml.safe_load((ROOT / ".github/workflows/release-chain.yml").read_text())
    mode = next(step for step in workflow["jobs"]["plan"]["steps"] if step.get("id") == "mode")
    output = tmp_path / "output"
    event, dry, probe, ref = inputs
    result = subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", mode["run"]],
        env={
            "EVENT": event,
            "DRY": "true" if dry else "false",
            "PROBE": "true" if probe else "false",
            "VERSION": "0.9.56",
            "CUT_SHA": "",
            "REF": ref,
            "GITHUB_OUTPUT": str(output),
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=process_hang(),
    )
    if accepted:
        assert result.returncode == 0, result.stderr
        assert output.read_text().splitlines() == ["dry=true", "version=0.9.56"]
    else:
        assert result.returncode == 1
        assert not output.exists()


class FakeShell:
    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail
        self.branch = False

    def __call__(self, argv, env=None):
        self.calls.append(argv)
        if self.fail and self.fail in argv:
            msg = f"{self.fail} failed"
            raise chain.ChainError(msg)
        if argv[:3] == ["gh", "api", "user"]:
            return "owner 42\n"
        if "rev-parse" in argv:
            return PRHEAD + "\n"
        if "push" in argv:
            self.branch = "--delete" not in argv
        if argv[:3] == ["gh", "pr", "create"]:
            return f"https://github.com/{chain.REPOSITORY}/pull/77\n"
        if argv[:3] == ["gh", "pr", "close"]:
            self.branch = False
        return ""


def probe_reader(shell, *, freeze=True):
    base = {
        "commits/main": {"sha": TIP},
        "rules/branches/main": RULES,
        "pulls": [],
        f"commits/{PRHEAD}/check-runs?per_page=100&page=1": {
            "check_runs": [check(chain.FREEZE_CHECK)] if freeze else []
        },
    }

    def read(path):
        if path.startswith("git/ref/heads/"):
            return {"ref": path} if shell.branch else None
        return reader(base)(path)

    return read


def test_the_probe_proves_the_token_and_removes_what_it_made(monkeypatch):
    monkeypatch.setattr(chain, "post_check", lambda *_: None)
    shell = FakeShell()
    good, lines = chain.probe(probe_reader(shell), shell, Path(), "secret")
    assert good is True, lines
    pushed = [c for c in shell.calls if "push" in c and "--delete" not in c]
    assert pushed[0][-1] == f"HEAD:refs/heads/{chain.PROBE_BRANCH}{TIP[:7]}"
    assert any(c[:3] == ["gh", "pr", "create"] and "--draft" in c for c in shell.calls)
    assert any(c[:3] == ["gh", "pr", "close"] and "--delete-branch" in c for c in shell.calls)
    assert not any("merge" in c or "workflow" in c for c in shell.calls)  # nothing merged or dispatched
    assert any("CI OK, SonarCloud" in line for line in lines)
    assert any(line.startswith("not probed: pypi.yml") for line in lines)
    assert not chain.PROBE_BRANCH.startswith("release/")  # never a release branch, so never a candidate


def test_a_failed_probe_still_removes_its_branch(monkeypatch):
    monkeypatch.setattr(chain, "post_check", lambda *_: None)
    shell = FakeShell(fail="create")
    good, lines = chain.probe(probe_reader(shell), shell, Path(), "secret")
    assert good is False
    assert any("--delete" in c for c in shell.calls)
    assert shell.branch is False
    shell = FakeShell()
    good, lines = chain.probe(probe_reader(shell, freeze=False), shell, Path(), "secret")
    assert good is False
    assert any("did not reach" in line for line in lines)


def test_the_probe_needs_the_token(monkeypatch, capsys):
    monkeypatch.delenv("RELEASE_TOKEN", raising=False)
    assert chain.main(["probe"]) == 1
    assert "RELEASE_TOKEN" in capsys.readouterr().out


def test_the_tail_runs_apart_from_the_chain_so_two_releases_overlap():
    """N's tail and N+1's front never share a concurrency group; the chain ends at the tag and starts the tail."""
    import yaml

    chain_wf = yaml.safe_load((ROOT / ".github/workflows/release-chain.yml").read_text())
    tail_wf = yaml.safe_load((ROOT / ".github/workflows/release-tail.yml").read_text())
    assert tail_wf["concurrency"]["group"] == "release-tail-${{ inputs.version }}"
    assert tail_wf["concurrency"]["cancel-in-progress"] is False
    assert "release-tail" not in chain_wf["concurrency"]["group"]
    assert not {"acceptance", "verdict"} & set(chain_wf["jobs"])
    assert {"publish", "acceptance", "verdict"} <= set(tail_wf["jobs"])
    steps = chain_wf["jobs"]["publish"]["steps"]
    dispatch = steps[-1]["run"]
    assert "actions/workflows/release-tail.yml/dispatches" in dispatch
    assert '-f ref=main -f "inputs[version]=$VERSION" -F return_run_details=true' in dispatch
    assert ".workflow_run_id" in dispatch
    assert "gh run list" not in dispatch
    assert not any("pypi.yml" in str(step.get("run", "")) for step in steps)
    # the freeze lifts at the merge, before the tag and its tail
    merge_steps = chain_wf["jobs"]["merge"]["steps"]
    assert "freeze-sync" in merge_steps[-1]["run"]


def test_the_older_tail_wait_never_holds_the_shared_latest_writer():
    import yaml

    jobs = yaml.safe_load((ROOT / ".github/workflows/release-tail.yml").read_text())["jobs"]
    wait = jobs["wait-for-older"]
    verdict = jobs["verdict"]
    assert wait["needs"] == ["publish", "acceptance"]
    assert wait["permissions"] == {"contents": "read"}
    assert "scripts/release_chain.py wait-older" in wait["steps"][-1]["run"]
    assert verdict["needs"] == ["publish", "wait-for-older"]
    assert "needs.wait-for-older.result == 'success'" in verdict["if"]
    assert verdict["concurrency"] == {"group": "core-release-latest", "cancel-in-progress": False, "queue": "max"}
    assert [name for name, job in jobs.items() if "concurrency" in job] == ["verdict"]
    assert [name for name, job in jobs.items() if job["permissions"].get("contents") == "write"] == ["verdict"]
    assert "--wait" not in verdict["steps"][-1]["run"]


def test_a_failed_tail_dispatches_a_fresh_run_and_stops_after_three():
    import yaml

    jobs = yaml.safe_load((ROOT / ".github/workflows/release-tail.yml").read_text())["jobs"]
    again = jobs["dispatch-again"]
    close = jobs["close-tail"]
    assert close["permissions"] == {"contents": "read", "actions": "read", "checks": "read", "statuses": "write"}
    said = next(step for step in close["steps"] if "STOPPED" in step.get("env", {}))
    assert close["steps"].index(said) > [step.get("id") for step in close["steps"]].index("retry")
    assert "steps.retry.outputs.stopped != ''" in said["if"]
    assert said["env"]["STOPPED"] == "${{ steps.retry.outputs.stopped }}"
    assert 'status tail failure --commit "$COMMIT" --description "$STOPPED"' in said["run"]
    assert close["outputs"]["retry"] == "${{ steps.retry.outputs.retry }}"
    status = next(step for step in close["steps"] if "status tail" in step.get("run", ""))
    assert status["if"] == "needs.publish.outputs.commit != ''"
    retry = next(step for step in close["steps"] if step.get("id") == "retry")
    assert retry["if"] == "${{ !cancelled() && (needs.verdict.result != 'success' || failure()) }}"
    assert retry["env"]["VERSION"] == "${{ inputs.version }}"
    assert 'scripts/release_chain.py tail-retry --version "$VERSION"' in retry["run"]
    assert again["if"] == (
        "${{ failure() && !cancelled() && github.ref == 'refs/heads/main'"
        " && needs.close-tail.outputs.retry == 'true' }}"
    )
    assert {"publish", "acceptance", "verdict", "close-tail"} <= set(again["needs"])
    assert again["name"] == chain.AGAIN_JOB  # left out when two failures are compared
    assert again["permissions"] == {"actions": "write"}
    script = again["steps"][0]["run"]
    assert "-ge 3 ]" in script
    assert script.index("exit 1") < script.index("gh workflow run release-tail.yml")


def test_chain_identity_precedes_pr_open_and_uses_the_real_freeze_jobs_token():
    import yaml

    jobs = yaml.safe_load((ROOT / ".github/workflows/release-chain.yml").read_text())["jobs"]
    cut = jobs["cut"]["steps"]
    cut_marker = next(step for step in cut if chain.DEFER_LATEST_CANDIDATE in step.get("run", ""))
    open_pr = next(step for step in cut if step.get("id") == "open")
    assert cut.index(cut_marker) < cut.index(open_pr)
    assert 'if [ "$DRY" != true ]; then' in cut_marker["run"]
    assert "statuses" not in jobs["cut"]["permissions"]
    assert jobs["freeze"]["permissions"]["statuses"] == "write"
    freeze = jobs["freeze"]["steps"][-1]
    assert freeze["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert freeze["run"].index("mark-tail") < freeze["run"].index("freeze-sync")
    assert jobs["merge"]["permissions"]["statuses"] == "read"


def judged_release(version, accepted, run_id):
    """A listed final release and its digest-bound marker; accepted None means no marker (its tail is pending)."""
    if accepted is None:
        return release(version, marker=False), None
    snap = {"version": version, "wheel_sha256": WHEEL, "profile_sha256": PROFILE}
    raw = json.dumps(chain.marker(version, str(run_id), good=accepted, snap=snap)).encode()
    rel = release(version)
    rel["assets"][-1]["digest"] = "sha256:" + hashlib.sha256(raw).hexdigest()
    return rel, raw


def judged_reader(monkeypatch, rows, latest):
    built = {version: judged_release(version, accepted, run_id) for version, accepted, run_id in rows}
    by_url = {
        f"https://github.com/{chain.REPOSITORY}/releases/download/v{v}/{chain.MARKER}": raw
        for v, (_, raw) in built.items()
    }
    monkeypatch.setattr(chain, "fetch", lambda url: by_url[url])
    listed = [rel for rel, _ in built.values()]
    routes = {"releases": listed, "releases/latest": {"tag_name": f"v{latest}"}}
    routes |= {f"releases/tags/v{v}": rel for v, (rel, _) in built.items()}
    routes |= {f"actions/runs/{run_id}": tail_origin(v, run_id) for v, accepted, run_id in rows if accepted}
    return reader(routes)


@pytest.mark.parametrize(("accepted", "retry"), [(False, "false"), (None, "true"), (True, "true")])
@pytest.mark.parametrize("version", ["0.9.75", "0.9.75rc1"])
def test_tail_retry_never_supersedes_rejection(monkeypatch, tmp_path, version, accepted, retry):
    output = tmp_path / "output"
    monkeypatch.setenv(chain.RUN_OUTPUT, str(output))
    monkeypatch.setattr(chain, "get", judged_reader(monkeypatch, [(version, accepted, 5)], version))
    assert chain.main(["tail-retry", "--version", version]) == 0
    assert output.read_text() == f"retry={retry}\n"


@pytest.mark.parametrize(
    "rel",
    [
        None,
        {"tag_name": "v0.9.75", "draft": False},
        *(release("0.9.75") | {"assets": assets} for assets in (None, [], [{}], [None])),
    ],
)
def test_tail_retry_requires_a_readable_release(monkeypatch, tmp_path, rel):
    output = tmp_path / "output"
    monkeypatch.setenv(chain.RUN_OUTPUT, str(output))
    monkeypatch.setattr(chain, "get", reader({"releases/tags/v0.9.75": rel}))
    assert chain.main(["tail-retry", "--version", "0.9.75"]) == 1
    assert not output.exists()


BIND = "Bind the bytes acceptance proves (GitHub wheel equal to PyPI, composed profile)"
PUBLISH_JOB = "Publish Core and compose v0.9.75rc1"


def failure(run_id, *errors, job=PUBLISH_JOB, step=BIND):
    """The routes of one failed tail run: its jobs, and the annotations of the failed one."""
    steps = [{"name": "Set up job", "conclusion": "success"}, {"name": step, "conclusion": "failure"}]
    again = {"id": run_id * 10 + 1, "name": chain.AGAIN_JOB, "conclusion": "failure", "steps": []}
    jobs = [
        {"id": run_id * 10, "name": job, "conclusion": "failure", "steps": steps},
        {"id": run_id * 10 + 2, "name": "Record release/tail", "conclusion": "success", "steps": []},
        again,
    ]
    notes = [*errors, "Process completed with exit code 1."]
    return {
        f"actions/runs/{run_id}/jobs": {"jobs": jobs},
        f"check-runs/{run_id * 10}/annotations": [{"annotation_level": "failure", "message": m} for m in notes],
    }


def compose_error(run_id, reason):
    return (
        f"compose of v0.9.75rc1 ended failure (compose: Build [{reason}]): app-v0.9.75rc1 will not be published by "
        f"this tail. Read https://github.com/{chain.PLUGINS}/actions/runs/{run_id}, fix the composition"
    )


CLOCK = "heinzel-clock: tests/browser/mobile_test.py::test_contract[contrast.mjs]"


def retry_of(monkeypatch, tmp_path, tails, found, current=512576):
    output = tmp_path / "output"
    monkeypatch.setenv(chain.RUN_OUTPUT, str(output))
    monkeypatch.setenv("GITHUB_RUN_ID", str(current))
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    data = routes(rels=[release("0.9.75rc1", marker=False, prerelease=True)], tails=tails)
    monkeypatch.setattr(chain, "get", reader(data | found))
    assert chain.main(["tail-retry", "--version", "0.9.75rc1"]) == 0
    return dict(line.split("=", 1) for line in output.read_text().splitlines())


def test_a_tail_that_failed_like_the_one_before_it_starts_no_further_tail_and_says_so(monkeypatch, tmp_path, capsys):
    """v0.9.99rc38: the same two browser tests failed the composition three times in eleven minutes."""
    tails = [failed_tail("0.9.75rc1", 512570), tail_run("0.9.75rc1") | {"id": 512576}]
    found = failure(512570, compose_error(512564839, CLOCK)) | failure(512576, compose_error(512570783, CLOCK))
    said = retry_of(monkeypatch, tmp_path, tails, found)
    assert said["retry"] == "false"
    assert said["stopped"].startswith(f"stopped, the same failure twice: {PUBLISH_JOB}: {BIND}: compose of")
    assert CLOCK in said["stopped"]
    assert "::error::v0.9.75rc1: two tails in a row failed for the same reason" in capsys.readouterr().out


TRIED_AGAIN = [
    (
        "another reason",
        failure(512570, compose_error(512564839, "HTTP Error 404")) | failure(512576, compose_error(512570783, CLOCK)),
    ),
    ("another step", failure(512570, "same", step="PyPI") | failure(512576, "same")),
    ("another job", failure(512570, "same", job="Acceptance") | failure(512576, "same")),
    ("no reason named", failure(512570) | failure(512576)),
    (
        "the composition names no reason",
        failure(512570, compose_error(512564839, chain.NO_CAUSE))
        | failure(512576, compose_error(512570783, chain.NO_CAUSE)),
    ),
    ("unreadable", failure(512576, "same")),
    *(
        (f"transient {number}", failure(512570, reason) | failure(512576, reason))
        for number, reason in enumerate(
            (
                compose_error(1, 'heinzel-clock: signing failed: POST "https://rekor.example/api": 502 Bad Gateway'),
                "GitHub read releases/tags/v0.9.75rc1 failed: gh: Server Error (HTTP 502)",
                "The hosted runner lost communication with the server. Anything in your workflow that terminates it",
                "The runner has received a shutdown signal. This can happen when the runner service is stopped",
                "The job has exceeded the maximum execution time of 1h30m0s",
                "release bytes: timed out after 60 min (app-v0.9.75rc1 is not composed as a pre-release yet)",
                "HTTP Error 429: Too Many Requests",
                "GitHub read releases/latest timed out after 300 s",
                "curl failed (28): curl: (28) Operation timed out after 60001 milliseconds with 0 bytes received",
                "The action 'Verify' has timed out after 10 minutes.",
                "<urlopen error The read operation timed out>",
                "connection reset by peer",
            )
        )
    ),
]


TAILSCALE = (
    "heinzel-tailscale: tests/browser/web_test.py::"
    "test_mounted_sharing_hot_applies_copies_and_disables_without_os_changes: "
    'Failed: Tailscale failure lifecycle: {"unavailable":true,"boundary":"uncaughtExceptionMonitor"}'
)


@pytest.mark.parametrize(
    "reason",
    [
        TAILSCALE,
        "heinzel-clock: test_x: TimeoutError: page.waitForSelector: Timeout 30000ms exceeded",
        "heinzel-clock: test_x: AssertionError: answered after 500 ms",
        "heinzel-clock: test_x: AssertionError: 2 of 503 tests",
        "heinzel-clock: test_x: Command '['node', 'contrast.mjs']' timed out after 90 seconds",
        "heinzel-clock: test_x: timed out waiting for the menu",
    ],
)
def test_a_failed_test_of_a_plugin_is_a_reason(monkeypatch, tmp_path, reason):
    """v0.9.99rc39: the words of run 51290583743 of the plugins; a number or a wait in them is no broken network."""
    tails = [failed_tail("0.9.75rc1", 512570), tail_run("0.9.75rc1") | {"id": 512576}]
    found = failure(512570, compose_error(512564839, reason)) | failure(512576, compose_error(512570783, reason))
    said = retry_of(monkeypatch, tmp_path, tails, found)
    assert said["retry"] == "false"
    assert reason in said["stopped"]


@pytest.mark.parametrize("found", [pytest.param(found, id=name) for name, found in TRIED_AGAIN])
def test_any_other_or_unnamed_failure_is_tried_again(monkeypatch, tmp_path, found):
    tails = [failed_tail("0.9.75rc1", 512570), tail_run("0.9.75rc1") | {"id": 512576}]
    assert retry_of(monkeypatch, tmp_path, tails, found) == {"retry": "true"}


@pytest.mark.parametrize(
    "tails",
    [
        pytest.param([], id="the-first-tail"),
        pytest.param([failed_tail("0.9.75rc1", 512570, conclusion="cancelled")], id="cancelled-before"),
        pytest.param([failed_tail("0.9.75", 512570)], id="another-version"),
        pytest.param([failed_tail("0.9.75rc1", 512580)], id="a-later-tail"),
        pytest.param(
            [failed_tail("0.9.75rc1", 512570), failed_tail("0.9.75rc1", 512573, conclusion="cancelled")],
            id="not-the-one-before",
        ),
    ],
)
def test_only_the_tail_right_before_is_compared(monkeypatch, tmp_path, tails):
    found = failure(512570, "same") | failure(512576, "same") | failure(512580, "same") | failure(512573, "same")
    assert retry_of(monkeypatch, tmp_path, tails, found) == {"retry": "true"}


def test_a_read_error_while_comparing_never_stops_the_repeat(monkeypatch, tmp_path):
    def refuse(*_):
        msg = "GitHub read failed"
        raise chain.ChainError(msg)

    monkeypatch.setattr(chain, "tail_failure", refuse)
    tails = [failed_tail("0.9.75rc1", 512570)]
    assert retry_of(monkeypatch, tmp_path, tails, {}) == {"retry": "true"}
    monkeypatch.undo()
    assert chain.job_errors(refuse, {"id": 5}) == ""


def test_an_error_becomes_an_annotation_only_in_actions(monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    chain.annotate("50% of\nthem")
    assert capsys.readouterr().out == "error: 50% of\nthem\n"
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    chain.annotate("50% of\nthem")
    assert capsys.readouterr().out.splitlines()[-1] == "::error::50%25 of%0Athem"


def test_tail_retry_never_assumes_a_corrupt_marker_is_absent(monkeypatch, tmp_path):
    output = tmp_path / "output"
    monkeypatch.setenv(chain.RUN_OUTPUT, str(output))
    monkeypatch.setattr(chain, "get", judged_reader(monkeypatch, [("0.9.75", False, 5)], "0.9.75"))
    monkeypatch.setattr(chain, "fetch", lambda _: b'{"accepted": true}')
    assert chain.main(["tail-retry", "--version", "0.9.75"]) == 1
    assert not output.exists()


def tail_origin(version, run_id, **change):
    """The completed first attempt of the hosted tail of `version`, as the runs API names it."""
    origin = run_row(event="workflow_dispatch", run_id=run_id)
    origin.update(path=".github/workflows/release-tail.yml", display_title=f"Release tail v{version}")
    return origin | change


def test_the_dry_tail_picks_the_newest_accepted_release_past_absorbed_and_pending_ones(monkeypatch):
    read = judged_reader(
        monkeypatch, [("0.9.73", True, 3), ("0.9.76", None, 0), ("0.9.75", False, 5), ("0.9.74", True, 4)], "0.9.75"
    )
    version, run_id, lines = chain.newest_accepted(read)
    assert (version, run_id) == ("0.9.74", 4)
    assert lines == [
        "skip v0.9.76: no acceptance marker, its tail is pending",
        "skip v0.9.75: NOT ACCEPTED (run 5), absorbed by its successor",
    ]


def test_no_accepted_release_or_a_forged_marker_refuses_the_pick(monkeypatch):
    with pytest.raises(chain.ChainError, match="no listed Core release is accepted"):
        chain.newest_accepted(judged_reader(monkeypatch, [("0.9.75", False, 5)], "0.9.75"))
    read = judged_reader(monkeypatch, [("0.9.74", True, 4)], "0.9.74")
    monkeypatch.setattr(chain, "fetch", lambda _: b'{"accepted": true}')
    with pytest.raises(chain.ChainError, match="differs from its provider digest"):
        chain.newest_accepted(read)


def test_the_dry_latest_check_accepts_only_an_unaccepted_newer_latest(monkeypatch, capsys):
    monkeypatch.setattr(chain, "run", lambda *_a, **_k: pytest.fail("a dry Latest check ran a command"))
    absorbed = judged_reader(monkeypatch, [("0.9.75", False, 5), ("0.9.74", True, 4)], "0.9.75")
    chain.promote(absorbed, "0.9.74", SNAP | {"version": "0.9.74"}, dry=True)
    assert "v0.9.75 is Latest and not accepted" in capsys.readouterr().out
    accepted = judged_reader(monkeypatch, [("0.9.75", True, 5), ("0.9.74", True, 4)], "0.9.75")
    with pytest.raises(chain.ChainError, match="is accepted and newer"):
        chain.promote(accepted, "0.9.74", SNAP | {"version": "0.9.74"}, dry=True)
    with pytest.raises(chain.ChainError, match="newer"):
        chain.promote(absorbed, "0.9.74", SNAP | {"version": "0.9.74"})


def test_the_dry_latest_check_refuses_a_range_the_one_listed_page_does_not_hold(monkeypatch):
    """The repository has exactly one page of releases: with Latest or the judged release off it, a newer accepted
    release could be missing too, and the check used to print ok."""
    monkeypatch.setattr(chain, "run", lambda *_a, **_k: pytest.fail("a dry Latest check ran a command"))
    rows = [("0.9.75", False, 5), ("0.9.74", True, 4)]
    read = judged_reader(monkeypatch, rows, "0.9.76")  # Latest is not on the page
    with pytest.raises(chain.ChainError, match=r"v0\.9\.76 is not among the newest 100 listed releases"):
        chain.promote(read, "0.9.74", SNAP | {"version": "0.9.74"}, dry=True)
    with pytest.raises(chain.ChainError, match=r"v0\.9\.73 is not among the newest 100 listed releases"):
        chain.unaccepted_above(judged_reader(monkeypatch, rows, "0.9.75"), "0.9.73", "0.9.75")
    chain.unaccepted_above(judged_reader(monkeypatch, rows, "0.9.75"), "0.9.74", "0.9.75")


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        ("no_digest", "has no unique provider digest"),
        ("not_json", "is unreadable"),
        ("other_version", "names another release"),
        ("other_project", "names another release"),
        ("schema", "has another schema or is not bound"),
        ("verdict", "has another schema or is not bound"),
        ("wheel", "has another schema or is not bound"),
        ("no_wheel_asset", "has another schema or is not bound"),
        ("profile", "has another schema or is not bound"),
    ],
)
def test_a_listed_marker_is_bound_to_its_release_like_a_resumed_one(monkeypatch, change, refusal):
    data = chain.marker("0.9.74", "4", good=True, snap=SNAP | {"version": "0.9.74"})
    data |= {
        "other_version": {"version": "0.9.73"},
        "other_project": {"project": "other"},
        "schema": {"schema": 2},
        "verdict": {"accepted": "yes"},
        "wheel": {"wheel_sha256": "0" * 64},
        "profile": {"profile_sha256": "short"},
    }.get(change, {})
    raw = b"{not json" if change == "not_json" else json.dumps(data).encode()
    rel = release("0.9.74")
    rel["assets"][-1]["digest"] = "sha256:" + hashlib.sha256(raw).hexdigest()
    if change == "no_digest":
        del rel["assets"][-1]["digest"]
    if change == "no_wheel_asset":
        rel["assets"] = rel["assets"][1:]
    monkeypatch.setattr(chain, "fetch", lambda _: raw)
    with pytest.raises(chain.ChainError, match=refusal):
        chain.marker_of(rel)
    assert chain.marker_of(release("0.9.74", marker=False)) is None


@pytest.mark.parametrize(
    "change",
    [
        {"run_attempt": 2},
        {"status": "in_progress"},
        {"display_title": "Release tail v0.9.73"},
        {"head_branch": "x"},
        {"head_sha": STRANGE},  # a tag called `main` shows the same head_branch
        None,
    ],
)
def test_the_dry_tail_pick_needs_the_trusted_first_attempt_tail_run_of_its_marker(monkeypatch, change):
    rel, raw = judged_release("0.9.74", accepted=True, run_id=4)
    monkeypatch.setattr(chain, "fetch", lambda _: raw)
    origin = tail_origin("0.9.74", 4, **change) if change else None  # None: the run cannot be read
    read = reader({"releases": [rel], "actions/runs/4": origin})
    with pytest.raises(chain.ChainError, match="has no trusted first-attempt tail run"):
        chain.newest_accepted(read)
    assert chain.trusted_tail_run(reader({"actions/runs/4": tail_origin("0.9.74", 4)}), "0.9.74", 4)


def test_newest_accepted_prints_the_skipped_releases_and_writes_the_outputs(tmp_path, monkeypatch, capsys):
    read = judged_reader(monkeypatch, [("0.9.75", False, 5), ("0.9.74", True, 4)], "0.9.75")
    monkeypatch.setattr(chain, "get", read)
    output = tmp_path / "out"
    monkeypatch.setenv(chain.RUN_OUTPUT, str(output))
    assert chain.main(["newest-accepted"]) == 0
    assert output.read_text() == "version=0.9.74\nacceptance_run=4\n"
    assert "skip v0.9.75: NOT ACCEPTED (run 5), absorbed by its successor" in capsys.readouterr().out
    monkeypatch.setattr(chain, "get", judged_reader(monkeypatch, [("0.9.75", False, 5)], "0.9.75"))
    assert chain.main(["newest-accepted"]) != 0  # no accepted release: the command fails, it never names one
    assert output.read_text() == "version=0.9.74\nacceptance_run=4\n"


def test_the_dry_tail_job_reads_the_newest_accepted_release_not_latest():
    import yaml

    jobs = yaml.safe_load((ROOT / ".github/workflows/release-chain.yml").read_text())["jobs"]
    script = jobs["dry-tail"]["steps"][-1]["run"]
    assert "scripts/release_chain.py newest-accepted" in script
    assert "releases/latest" not in script
    assert jobs["dry-tail"]["permissions"] == {"contents": "read", "actions": "read"}


STUCK = [release("0.9.94", marker=False), release("0.9.93", marker=False), release("0.9.92")]


def stuck(tails, rels=STUCK):
    return reader(routes(rels=rels, tails=tails))


def test_a_newer_tail_absorbs_an_older_release_whose_tail_failed_out(capsys):
    """0.9.93's tail failed three times before acceptance: 0.9.94 goes ahead; 0.9.93 is never accepted or Latest."""
    tails = [failed_tail("0.9.93", n) for n in (1, 2, 3)] + [tail_run("0.9.94") | {"id": 4}]
    chain.older_open(stuck(tails), "0.9.94")
    assert "v0.9.93: its tail failed out and none is running; absorbed by v0.9.94" in capsys.readouterr().out
    # absorbing writes nothing: 0.9.93 has no marker, so it stays pending and is never the newest accepted release
    assert chain.in_tail(stuck(tails)) == ["0.9.93", "0.9.94"]
    with pytest.raises(chain.ChainError, match="no acceptance marker"):
        chain.promote(stuck(tails), "0.9.93", SNAP)


@pytest.mark.parametrize(
    "tails",
    [
        pytest.param([failed_tail("0.9.93", n) for n in (1, 2)], id="only-two-runs"),
        pytest.param([*(failed_tail("0.9.93", n) for n in (1, 2, 3)), tail_run("0.9.93") | {"id": 4}], id="running"),
        pytest.param(
            [*(failed_tail("0.9.93", n) for n in (1, 2, 3)), failed_tail("0.9.93", 4, status="queued")], id="queued"
        ),
        pytest.param([*(failed_tail("0.9.93", n) for n in (1, 2)), failed_tail("0.9.93", 3, conclusion="cancelled")]),
        pytest.param([*(failed_tail("0.9.93", n) for n in (1, 2)), failed_tail("0.9.93", 3, conclusion="success")]),
        pytest.param([*(failed_tail("0.9.93", n) for n in (1, 2)), failed_tail("0.9.93", 3, run_attempt=2)]),
        pytest.param([*(failed_tail("0.9.93", n) for n in (1, 2)), failed_tail("0.9.93", 3, event="push")]),
        pytest.param([*(failed_tail("0.9.93", n) for n in (1, 2)), failed_tail("0.9.93", 3, head_branch="x")]),
        pytest.param([*(failed_tail("0.9.93", n) for n in (1, 2)), failed_tail("0.9.93", 3, path="x.yml")]),
        pytest.param(
            [*(failed_tail("0.9.93", n) for n in (1, 2)), failed_tail("0.9.93", 3, repository={"full_name": "a/b"})]
        ),
        pytest.param(
            [
                *(failed_tail("0.9.93", n) for n in (1, 2)),
                failed_tail("0.9.93", 3, head_repository={"full_name": "f/k"}),
            ]
        ),
        pytest.param([*(failed_tail("0.9.93", n) for n in (1, 2)), failed_tail("0.9.930", 3)], id="other-title"),
        pytest.param([failed_tail("0.9.93", 1)] * 3, id="duplicate-ids"),
    ],
)
def test_an_older_tail_is_absorbed_only_when_it_failed_out(tails):
    with pytest.raises(chain.Wait, match=r"v0\.9\.93 is still in its tail"):
        chain.older_open(stuck(tails), "0.9.94")


def test_a_tail_that_stopped_after_the_same_failure_twice_failed_out_too():
    """No third run starts by itself then, so a newer final must not wait hours for one."""
    tails = [failed_tail("0.9.93", n) for n in (1, 2)]
    same = failure(1, "the same reason") | failure(2, "the same reason")
    newer = reader(routes(rels=STUCK, tails=tails) | same)
    assert chain.absorbed(newer, ["0.9.93"], "0.9.94") == {"0.9.93"}
    for found in (failure(1, "one") | failure(2, "other"), failure(1) | failure(2)):
        assert chain.absorbed(reader(routes(rels=STUCK, tails=tails) | found), ["0.9.93"], "0.9.94") == set()
    running = [*tails, tail_run("0.9.93") | {"id": 3}]
    assert chain.absorbed(reader(routes(rels=STUCK, tails=running) | same), ["0.9.93"], "0.9.94") == set()


def test_absorbing_refuses_on_any_doubt_about_the_reads():
    tails = [failed_tail("0.9.93", n) for n in (1, 2, 3)]
    gaps = routes(rels=STUCK, tails=tails)
    gaps["actions/workflows/release-tail.yml/runs"] = {"workflow_runs": tails, "total_count": 4}  # a page is missing
    unreadable = routes(rels=STUCK, tails=tails)
    del unreadable["actions/workflows/release-tail.yml/runs"]
    prerelease = routes(rels=[release("0.9.94", marker=False, prerelease=True), *STUCK[1:]], tails=tails)
    unpublished = routes(rels=STUCK[1:], tails=tails)
    for data in (gaps, unreadable, prerelease, unpublished):
        with pytest.raises(chain.Wait, match=r"v0\.9\.93"):
            chain.older_open(reader(data), "0.9.94")

    def failing(path):
        if path.startswith("actions/"):
            msg = "GitHub read failed"
            raise chain.ChainError(msg)
        return reader(routes(rels=STUCK, tails=tails))(path)

    with pytest.raises(chain.Wait):
        chain.older_open(failing, "0.9.94")


def test_only_a_newer_release_absorbs_and_never_itself():
    tails = [failed_tail("0.9.93", n) for n in (1, 2, 3)]
    assert chain.absorbed(stuck(tails), ["0.9.93"], "0.9.93") == set()
    assert chain.absorbed(stuck(tails), ["0.9.93"], "0.9.92") == set()
    assert chain.absorbed(stuck(tails), ["0.9.93"], "0.9.94") == {"0.9.93"}
    # two stuck older releases: one failed out, one still pending, so the newer one waits for the pending one only
    rels = [release("0.9.95", marker=False), *STUCK]
    with pytest.raises(chain.Wait, match=r"the older v0\.9\.94 is still in its tail"):
        chain.older_open(stuck(tails, rels), "0.9.95")


def test_the_recovery_inventory_still_refuses_a_missing_origin():
    with pytest.raises(chain.ChainError, match=r"inventory for v0\.9\.54"):
        chain.recovery_tail_running(reader(routes(tails=[tail_run("0.9.54")])), "0.9.54", 99)
    with pytest.raises(chain.ChainError, match=r"inventory for v0\.9\.54"):
        chain.recovery_tail_running(reader({}), "0.9.54", 3)


# ------------------------------------------------------------------ a release candidate never reaches stable (9z155)

RC = "0.9.55rc1"
RC_SNAP = {"version": RC, "wheel_sha256": WHEEL, "profile_sha256": PROFILE}


def rc_receipt(os_name, *, version=RC, mode="candidate"):
    data = receipt(os_name)
    identity = data.pop("published")
    identity.update(expect_version=version, expect_app_version=version)
    if mode == "candidate":
        data.update(verdict="CANDIDATE_ACCEPTED_EXCEPT_UNPROVABLE", public_path_proof=False)
        identity["wheel_url"] = (
            f"https://github.com/{chain.REPOSITORY}/releases/download/v{version}/heinzel-{version}-py3-none-any.whl"
        )
        identity["profile_url"] = f"https://github.com/{chain.PLUGINS}/releases/download/app-v{version}/standard.json"
        data["candidate_release"] = identity
    else:
        data["published"] = identity
    return data


def test_an_rc_is_proved_only_by_the_candidate_proof_of_its_own_release_assets():
    assert chain.receipt_ok(rc_receipt("Linux"), RC_SNAP, "5", "1", "Linux") is None
    # A public-path ACCEPTED receipt is no proof of an rc: the public path selects only finals.
    assert "verdict" in chain.receipt_ok(rc_receipt("Linux", mode="public"), RC_SNAP, "5", "1", "Linux")
    # A pull request's dry run tests the newest candidate's very bytes, and still proves no release.
    dry = {**rc_receipt("Linux"), "expectation_supplied": False}
    assert "pinned" in chain.receipt_ok(dry, RC_SNAP, "5", "1", "Linux")
    # A candidate proof is never a final's proof.
    assert "public path" in chain.receipt_ok(rc_receipt("Linux", version="0.9.54"), SNAP, "5", "1", "Linux")
    other = rc_receipt("Linux")
    other["candidate_release"]["wheel_url"] = other["candidate_release"]["wheel_url"].replace("/v0.9.55rc1/", "/x-v")
    assert "candidate assets" in chain.receipt_ok(other, RC_SNAP, "5", "1", "Linux")
    other = rc_receipt("Linux")
    other["candidate_release"]["profile_url"] = other["candidate_release"]["profile_url"].replace("rc1", "rc2")
    assert "candidate assets" in chain.receipt_ok(other, RC_SNAP, "5", "1", "Linux")
    public = rc_receipt("Linux")
    public["public_path_proof"] = True  # a candidate receipt claiming the public path is no proof of an rc
    assert "public path" in chain.receipt_ok(public, RC_SNAP, "5", "1", "Linux")
    with pytest.raises(chain.ChainError, match=r"X\.Y\.ZrcN"):
        chain.receipt_ok(rc_receipt("Linux"), {**RC_SNAP, "version": "0.9.55rc0"}, "5", "1", "Linux")


def test_the_rc_snapshot_needs_core_and_app_flagged_pre_release(monkeypatch):
    content = profile(RC)
    app = {**app_release(RC, content), "prerelease": True}
    monkeypatch.setattr(chain, "pypi_wheel_digest", lambda _: WHEEL)
    read = reader(
        {
            f"releases/tags/v{RC}": release(RC, marker=False, prerelease=True),
            f"git/ref/tags/v{RC}": {"ref": f"refs/tags/v{RC}", "object": {"type": "commit", "sha": TIP}},
        }
    )
    snap = chain.snapshot(read, lambda _: app, RC, lambda _: content)
    assert (snap["version"], snap["wheel_sha256"]) == (RC, WHEEL)
    unflagged = reader(
        {
            f"releases/tags/v{RC}": release(RC, marker=False),
            f"git/ref/tags/v{RC}": {"ref": f"refs/tags/v{RC}", "object": {"type": "commit", "sha": TIP}},
        }
    )
    with pytest.raises(chain.ChainError, match="without the pre-release flag"):
        chain.snapshot(unflagged, lambda _: app, RC, lambda _: content)
    with pytest.raises(chain.ChainError, match="without the pre-release flag"):
        chain.snapshot(read, lambda _: {**app, "prerelease": False}, RC, lambda _: content)
    with pytest.raises(chain.Wait, match="pre-release yet"):
        chain.snapshot(read, lambda _: {**app, "draft": True}, RC, lambda _: content)
    for bad in ("0.9.55rc0", "0.9.55-rc1", "0.9.55rc"):
        with pytest.raises(chain.ChainError):
            chain.published_core_wheel(read, bad)


def test_promote_never_marks_an_rc_latest_even_with_an_accepted_marker(monkeypatch):
    monkeypatch.setattr(chain, "run", lambda *_a, **_kw: pytest.fail("an rc must never be marked Latest"))
    read = reader({f"releases/tags/v{RC}": release(RC, prerelease=True), "releases/latest": {"tag_name": "v0.9.54"}})
    for dry in (False, True):
        with pytest.raises(chain.ChainError, match="never Latest"):
            chain.promote(read, RC, RC_SNAP, dry=dry)


@pytest.mark.parametrize("resume", [False, True])
def test_the_rc_verdict_writes_its_marker_and_never_touches_latest(tmp_path, monkeypatch, resume):
    for os_name, artifact in chain.RECEIPTS.items():
        (tmp_path / artifact).mkdir(parents=True)
        (tmp_path / artifact / "result.json").write_text(json.dumps(rc_receipt(os_name)))
    effects = []
    monkeypatch.setattr(chain, "snapshot", lambda *_: RC_SNAP)
    monkeypatch.setattr(chain, "older_open", lambda *_: None)
    monkeypatch.setattr(chain, "latest_stays_final", lambda *_: effects.append("latest final"))
    monkeypatch.setattr(chain, "release_of", lambda *_: release(RC, marker=resume, prerelease=True))
    monkeypatch.setattr(chain, "resume_marker", lambda *_: effects.append("authenticated"))
    monkeypatch.setattr(chain, "existing_marker", lambda *_: ({"accepted": True}, b"", ""))
    monkeypatch.setattr(chain, "publish_marker", lambda _r, _v, data: effects.append(("marker", data["accepted"])))
    monkeypatch.setattr(chain, "run", lambda *_a, **_kw: pytest.fail("an rc verdict must never run gh release edit"))
    monkeypatch.setattr(chain, "promote", lambda *_a, **_kw: pytest.fail("an rc verdict must never promote"))
    args = SimpleNamespace(
        receipts=tmp_path,
        dry_run=False,
        run_id="5",
        attempt="1",
        version=RC,
        wheel_sha256=WHEEL,
        profile_sha256=PROFILE,
    )
    assert chain.cmd_verdict(args) == 0
    assert effects == ["latest final", "authenticated" if resume else ("marker", True)]
    assert chain.cmd_verdict(SimpleNamespace(**{**vars(args), "dry_run": True})) == 0


@pytest.mark.parametrize(
    ("core", "app", "refusal"),
    [
        ("v0.9.54", "app-v0.9.54", None),
        ("v0.9.55rc1", "app-v0.9.54", "Core Latest"),
        ("v0.9.54", "app-v0.9.55rc1", "app Latest"),
        (None, "app-v0.9.54", "Core Latest"),
        ("v0.9.54", None, "app Latest"),
        ("app-v0.9.54", "app-v0.9.54", "Core Latest"),
        ("v0.9.54", "v0.9.54", "app Latest"),
    ],
)
def test_an_rc_gets_its_marker_only_while_core_and_app_latest_are_finals(core, app, refusal):
    def answer(tag):
        return reader({"releases/latest": {"tag_name": tag}} if tag else {})

    if refusal is None:
        chain.latest_stays_final(RC, answer(core), answer(app))
    else:
        with pytest.raises(chain.ChainError, match=refusal):
            chain.latest_stays_final(RC, answer(core), answer(app))
    chain.latest_stays_final("0.9.54", answer("v0.9.55rc1"), answer("app-v0.9.55rc1"))  # a final is not judged here


def test_the_rc_verdict_writes_no_marker_when_latest_is_an_rc(tmp_path, monkeypatch):
    for os_name, artifact in chain.RECEIPTS.items():
        (tmp_path / artifact).mkdir(parents=True)
        (tmp_path / artifact / "result.json").write_text(json.dumps(rc_receipt(os_name)))
    monkeypatch.setattr(chain, "snapshot", lambda *_: RC_SNAP)
    monkeypatch.setattr(chain, "older_open", lambda *_: None)
    rc_latest = reader({"releases/latest": {"tag_name": f"v{RC}"}})
    monkeypatch.setattr(chain, "get", lambda path, repo=chain.REPOSITORY: rc_latest(path))
    monkeypatch.setattr(chain, "publish_marker", lambda *_: pytest.fail("no marker while an rc is Latest"))
    monkeypatch.setattr(chain, "resume_marker", lambda *_: pytest.fail("no resume while an rc is Latest"))
    args = SimpleNamespace(
        receipts=tmp_path,
        dry_run=False,
        run_id="5",
        attempt="1",
        version=RC,
        wheel_sha256=WHEEL,
        profile_sha256=PROFILE,
    )
    with pytest.raises(chain.ChainError, match="Core Latest"):
        chain.cmd_verdict(args)


def test_the_snapshot_step_names_the_app_profile_an_rc_candidate_run_binds(monkeypatch, tmp_path):
    monkeypatch.setattr(chain, "snapshot", lambda *_: {"version": RC, "wheel_sha256": WHEEL, "profile_sha256": PROFILE})
    output = tmp_path / "step-output"
    monkeypatch.setenv(chain.RUN_OUTPUT, str(output))
    assert chain.main(["snapshot", "--version", RC, "--wait=-1"]) == 0
    lines = output.read_text().splitlines()
    assert f"profile_url=https://github.com/{chain.PLUGINS}/releases/download/app-v{RC}/standard.json" in lines
    assert f"wheel_sha256={WHEEL}" in lines


PLAIN = "0.9.100"
PLAIN_SNAP = {"version": PLAIN, "wheel_sha256": WHEEL, "profile_sha256": PROFILE}


def plain_reader(*, prerelease=True, main="diverged", marker=False, **more):
    """GitHub with v0.9.100 as the stamp of its release branch, public as a pre-release."""
    return reader(
        {
            f"releases/tags/v{PLAIN}": release(PLAIN, marker=marker, prerelease=prerelease),
            f"git/ref/tags/v{PLAIN}": {"ref": f"refs/tags/v{PLAIN}", "object": {"type": "commit", "sha": TIP}},
            f"compare/{TIP}...main": {"status": main},
            f"branches/release/v{PLAIN}": {"name": f"release/v{PLAIN}", "commit": {"sha": TIP}},
            **more,
        }
    )


def test_a_plain_number_is_a_candidate_by_its_branch_and_record_not_by_its_name():
    assert chain.is_candidate(plain_reader(), PLAIN) is True
    assert chain.is_candidate(plain_reader(prerelease=False), PLAIN) is False
    assert chain.is_candidate(reader({}), PLAIN) is False  # not public: nothing to treat as a candidate yet
    assert chain.is_candidate(reader({}), RC) is True
    with pytest.raises(chain.ChainError, match="flagged as a pre-release"):
        chain.is_candidate(plain_reader(main="ahead"), PLAIN)
    with pytest.raises(chain.ChainError, match=r"X\.Y\.ZrcN"):
        chain.is_candidate(reader({}), "0.9.99rc0")


def test_a_plain_candidate_is_bound_to_github_alone_and_must_not_be_on_pypi(monkeypatch):
    content = profile(PLAIN)
    app = {**app_release(PLAIN, content), "prerelease": True}
    monkeypatch.setattr(chain, "pypi_wheel_digest", lambda _: None)
    snap = chain.snapshot(plain_reader(), lambda _: app, PLAIN, lambda _: content)
    assert snap["wheel_sha256"] == WHEEL
    with pytest.raises(chain.ChainError, match="published without the pre-release flag"):
        chain.snapshot(plain_reader(), lambda _: {**app, "prerelease": False}, PLAIN, lambda _: content)
    monkeypatch.setattr(chain, "pypi_wheel_digest", lambda _: WHEEL)
    with pytest.raises(chain.ChainError, match="goes there by its promotion"):
        chain.published_core_wheel(plain_reader(), PLAIN)
    assert chain.published_core_wheel(plain_reader(prerelease=False), PLAIN) == WHEEL  # promoted: PyPI must have it


def test_a_plain_candidate_is_never_latest_and_its_receipt_is_a_candidates(monkeypatch):
    monkeypatch.setattr(chain, "run", lambda *_a, **_kw: pytest.fail("a candidate must never be marked Latest"))
    with pytest.raises(chain.ChainError, match="never Latest"):
        chain.promote(plain_reader(marker=True), PLAIN, PLAIN_SNAP)
    given = rc_receipt("Linux", version=PLAIN)
    assert chain.receipt_ok(given, PLAIN_SNAP, "5", "1", "Linux", candidate=True) is None
    assert "public path" in chain.receipt_ok(given, PLAIN_SNAP, "5", "1", "Linux")
    final = plain_reader(**{"releases/latest": {"tag_name": "v0.9.99"}})
    app = reader({"releases/latest": {"tag_name": "app-v0.9.99"}})
    chain.latest_stays_final(PLAIN, final, app)
    wrong = plain_reader(**{"releases/latest": {"tag_name": f"v{PLAIN}"}})
    with pytest.raises(chain.ChainError, match="Core Latest"):  # a plain name does not hide a candidate at Latest
        chain.latest_stays_final(PLAIN, wrong, app)


def compose_reader(status, conclusion=None, jobs=()):
    return reader(
        {"actions/runs/77": {"status": status, "conclusion": conclusion}, "actions/runs/77/jobs": {"jobs": list(jobs)}}
    )


def rc_published(monkeypatch):
    monkeypatch.setattr(chain, "pypi_wheel_digest", lambda _: WHEEL)
    return reader(
        {
            f"releases/tags/v{RC}": release(RC, marker=False, prerelease=True),
            f"git/ref/tags/v{RC}": {"ref": f"refs/tags/v{RC}", "object": {"type": "commit", "sha": TIP}},
        }
    )


def test_a_failed_compose_run_fails_the_snapshot_at_once_with_its_job_and_step(monkeypatch):
    jobs = [
        {"name": "select", "conclusion": "success", "steps": []},
        {
            "name": "compose",
            "conclusion": "failure",
            "steps": [{"name": "Build and verify the locally enrolled standard profile", "conclusion": "failure"}],
        },
    ]
    step = chain.watched_snapshot(
        rc_published(monkeypatch),
        lambda _: None,
        compose_reader("completed", "failure", jobs),
        RC,
        fetch=bytes,
        compose_run="77",
    )
    with pytest.raises(chain.ChainError) as caught:
        step()
    assert not isinstance(caught.value, chain.Wait)
    text = str(caught.value)
    assert "ended failure (compose: Build and verify the locally enrolled standard profile [no cause named])" in text
    assert f"https://github.com/{chain.PLUGINS}/actions/runs/77" in text
    assert f"app-v{RC} will not be published" in text


def test_the_snapshot_waits_while_its_compose_run_runs_and_says_so(monkeypatch):
    step = chain.watched_snapshot(
        rc_published(monkeypatch), lambda _: None, compose_reader("in_progress"), RC, fetch=bytes, compose_run="77"
    )
    with pytest.raises(chain.Wait, match=r"pre-release yet; compose run .*/actions/runs/77 is in_progress"):
        step()


def test_a_successful_compose_without_an_app_fails_after_the_grace(monkeypatch):
    now = [0.0]
    step = chain.watched_snapshot(
        rc_published(monkeypatch),
        lambda _: None,
        compose_reader("completed", "success"),
        RC,
        fetch=bytes,
        compose_run="77",
        clock=lambda: now[0],
    )
    with pytest.raises(chain.Wait):
        step()
    now[0] = chain.COMPOSE_GRACE + 1
    with pytest.raises(chain.ChainError, match="the compose published no app") as caught:
        step()
    assert not isinstance(caught.value, chain.Wait)


def test_without_a_compose_run_and_on_other_waits_the_snapshot_only_waits(monkeypatch):
    never = lambda _: pytest.fail("no compose run to read")  # noqa: E731
    step = chain.watched_snapshot(rc_published(monkeypatch), lambda _: None, never, RC, fetch=bytes, compose_run="")
    with pytest.raises(chain.Wait, match="pre-release yet"):
        step()
    monkeypatch.setattr(chain, "pypi_wheel_digest", lambda _: None)
    step = chain.watched_snapshot(rc_published(monkeypatch), lambda _: None, never, RC, fetch=bytes, compose_run="77")
    monkeypatch.setattr(chain, "pypi_wheel_digest", lambda _: None)
    with pytest.raises(chain.Wait, match="PyPI"):
        step()


def test_the_snapshot_command_refuses_a_failed_compose_without_the_full_wait(monkeypatch, capsys):
    monkeypatch.setattr(chain, "snapshot", lambda *_: (_ for _ in ()).throw(chain.Wait(f"app-v{RC} is not composed")))
    runs = compose_reader("completed", "cancelled")
    monkeypatch.setattr(chain, "get", lambda path, repo=chain.REPOSITORY: runs(path) if repo == chain.PLUGINS else None)
    monkeypatch.setattr(chain.time, "sleep", lambda _: pytest.fail("a failed compose must not be waited for"))
    assert chain.main(["snapshot", "--version", RC, "--compose-run", "77", "--wait", "3600"]) == 1
    assert "ended cancelled (no cause named)" in capsys.readouterr().out


def test_the_tail_hands_the_dispatched_compose_run_to_the_snapshot():
    workflow = (ROOT / ".github/workflows/release-tail.yml").read_text()
    publish = workflow[workflow.index("\n  publish:") : workflow.index("\n  acceptance:")]
    compose = publish[publish.index("id: compose") : publish.index("id: snapshot")]
    assert 'echo "run=$run" >> "$GITHUB_OUTPUT"' in compose
    assert "named no run" in compose
    snap = publish[publish.index("id: snapshot") :]
    assert "COMPOSE_RUN: ${{ steps.compose.outputs.run }}" in snap
    assert '--compose-run "$COMPOSE_RUN"' in snap


OLD_RUN, NEW_RUN = 50117372721, 50135476532  # v0.9.99rc1: rejected before Core 1318, accepted after it
OLD_MAIN, NEW_MAIN = "9fcb1fab" + "0" * 32, "7ee5c29d" + "0" * 32
PERSON, BOT, APP = ("someone", "User"), ("github-actions[bot]", "Bot"), ("release-app", "Bot")


def tail_dispatch(version, run_id, head, actor=PERSON, status="completed"):
    row = run_row(event="workflow_dispatch", status=status, run_id=run_id)
    row.update(
        path=".github/workflows/release-tail.yml",
        display_title=f"Release tail v{version}",
        head_sha=head,
        triggering_actor={"login": actor[0], "type": actor[1]},
    )
    return row


class Assets:
    """One release on GitHub: its assets with provider digests, the bytes behind each URL, its tail runs, Latest."""

    def __init__(self, version, *, old=None, prerelease=True, latest="v0.9.54", tail=(NEW_MAIN, PERSON)):
        head, actor = tail
        self.version, self.latest, self.calls, self.drop = version, latest, [], None
        self.rel = release(version, marker=False, prerelease=prerelease)
        self.bytes = {}
        self.runs = {NEW_RUN: tail_dispatch(version, NEW_RUN, head, actor, status="in_progress")}
        if old is not None:
            self.put(chain.MARKER, json.dumps(old).encode())
            self.runs[old["acceptance_run"]] = tail_dispatch(version, old["acceptance_run"], OLD_MAIN)

    def put(self, name, raw):
        self.rel["assets"] = [a for a in self.rel["assets"] if a["name"] != name]
        self.rel["assets"].append({"name": name, "digest": "sha256:" + hashlib.sha256(raw).hexdigest()})
        self.bytes[name] = raw

    def read(self, path, repo=chain.REPOSITORY):
        if path == f"releases/tags/v{self.version}":
            return self.rel
        if path == "releases/latest":
            return {"tag_name": self.latest if repo == chain.REPOSITORY else "app-v0.9.54"}
        if path.startswith("actions/runs/"):
            return self.runs.get(int(path.rsplit("/", 1)[1]))
        return of_main(path)

    def run(self, argv, **_):
        self.calls.append(argv)
        if argv[:3] == ["gh", "release", "edit"]:
            assert argv[3:5] == [f"v{self.version}", "--latest"], argv
            self.latest = argv[3]
            return ""
        assert argv[:4] == ["gh", "release", "upload", f"v{self.version}"], argv
        path = Path(argv[4])
        if any(a["name"] == path.name for a in self.rel["assets"]):
            assert path.name == chain.MARKER, "a kept verdict is never replaced"
            assert "--clobber" in argv, "an asset is never replaced silently"
        if path.name != self.drop:
            self.put(path.name, path.read_bytes())
        return ""

    def fetch(self, url):
        return self.bytes[url.rsplit("/", 1)[1]]


def rejected(version, run_id=OLD_RUN, wheel=WHEEL, profile=PROFILE):
    return chain.marker(version, str(run_id), good=False, snap={"wheel_sha256": wheel, "profile_sha256": profile})


def superseding(tmp_path, monkeypatch, gh, *, accepted=True, run_id=str(NEW_RUN)):
    version = gh.version
    for os_name, artifact in chain.RECEIPTS.items():
        (tmp_path / artifact).mkdir(parents=True, exist_ok=True)
        data = rc_receipt(os_name, version=version) if chain.is_rc(version) else receipt(os_name)
        data["ci"]["run_id"] = run_id
        if not accepted:
            data["verdict"] = "CANDIDATE_REJECTED" if chain.is_rc(version) else "REJECTED"
        (tmp_path / artifact / "result.json").write_text(json.dumps(data))
    monkeypatch.setattr(chain, "snapshot", lambda *_: {**SNAP, "version": version})
    monkeypatch.setattr(chain, "older_open", lambda *_: None)
    monkeypatch.setattr(chain, "get", gh.read)
    monkeypatch.setattr(chain, "run", gh.run)
    monkeypatch.setattr(chain, "fetch", gh.fetch)
    return SimpleNamespace(
        receipts=tmp_path,
        dry_run=False,
        run_id=run_id,
        attempt="1",
        version=version,
        wheel_sha256=WHEEL,
        profile_sha256=PROFILE,
    )


def kept_name(run_id=OLD_RUN):
    return f"acceptance-run-{run_id}.json"


def test_the_rc1_case_a_person_after_main_moved_supersedes_the_rejection_and_keeps_it(tmp_path, monkeypatch):
    gh = Assets(RC, old=rejected(RC))
    old_raw = gh.bytes[chain.MARKER]
    assert chain.cmd_verdict(superseding(tmp_path, monkeypatch, gh)) == 0
    assert gh.bytes[kept_name()] == old_raw, "the rejected verdict is kept byte for byte"
    assert [Path(c[4]).name for c in gh.calls] == [kept_name(), chain.MARKER], "history first, then the new marker"
    assert "--clobber" not in gh.calls[0]
    new = json.loads(gh.bytes[chain.MARKER])
    assert (new["accepted"], new["acceptance_run"], new["wheel_sha256"], new["profile_sha256"]) == (
        True,
        NEW_RUN,
        WHEEL,
        PROFILE,
    )
    assert new["supersedes"] == [
        {"acceptance_run": OLD_RUN, "asset": kept_name(), "sha256": hashlib.sha256(old_raw).hexdigest()}
    ]
    assert chain.marker_of(gh.rel)["accepted"] is True, "the updater and newest-accepted read the new marker"
    assert gh.latest == "v0.9.54", "a release candidate never goes Latest"


def test_a_second_supersede_appends_to_the_history_in_run_order(tmp_path, monkeypatch):
    gh = Assets(RC, old=rejected(RC, run_id=10))
    gh.put(kept_name(9), json.dumps(rejected(RC, run_id=9)).encode())
    first = gh.bytes[chain.MARKER]
    assert chain.cmd_verdict(superseding(tmp_path, monkeypatch, gh)) == 0
    assert [h["acceptance_run"] for h in json.loads(gh.bytes[chain.MARKER])["supersedes"]] == [9, 10]
    assert gh.bytes[kept_name(10)] == first


def test_a_stop_after_the_kept_copy_resumes_without_uploading_it_again(tmp_path, monkeypatch):
    gh = Assets(RC, old=rejected(RC))
    gh.put(kept_name(), gh.bytes[chain.MARKER])
    assert chain.cmd_verdict(superseding(tmp_path, monkeypatch, gh)) == 0
    assert [Path(c[4]).name for c in gh.calls] == [chain.MARKER]
    assert json.loads(gh.bytes[chain.MARKER])["accepted"] is True


def test_a_marker_lost_inside_the_replacement_is_rewritten_with_its_history(tmp_path, monkeypatch):
    gh = Assets(RC)
    gh.put(kept_name(), json.dumps(rejected(RC)).encode())
    assert chain.cmd_verdict(superseding(tmp_path, monkeypatch, gh)) == 0
    new = json.loads(gh.bytes[chain.MARKER])
    assert new["accepted"] is True
    assert [h["acceptance_run"] for h in new["supersedes"]] == [OLD_RUN]


def test_a_superseded_final_goes_latest(tmp_path, monkeypatch):
    gh = Assets("0.9.54", old=rejected("0.9.54"), prerelease=False, latest="v0.9.53")
    assert chain.cmd_verdict(superseding(tmp_path, monkeypatch, gh)) == 0
    assert json.loads(gh.bytes[chain.MARKER])["accepted"] is True
    assert gh.latest == "v0.9.54"


def test_a_release_candidate_is_superseded_while_a_newer_final_is_latest(tmp_path, monkeypatch):
    gh = Assets(RC, old=rejected(RC), latest="v0.9.56")
    assert chain.cmd_verdict(superseding(tmp_path, monkeypatch, gh)) == 0
    assert json.loads(gh.bytes[chain.MARKER])["accepted"] is True


MARKER_EDITS = {
    "schema": ("schema", 2),
    "project": ("project", "other"),
    "version": ("version", "0.9.55rc2"),
    "run id text": ("acceptance_run", "4"),
}


def damage_history(gh, change):
    if change == "forged history":
        gh.put(kept_name(), b"{}")
    elif change == "undigested history":
        gh.put(kept_name(), gh.bytes[chain.MARKER])
        gh.rel["assets"][-1]["digest"] = None
    elif change == "other kept copy":
        gh.put(kept_name(), json.dumps(rejected(RC), indent=1).encode())
    elif change == "too much history":
        for run_id in range(1, chain.MAX_SUPERSEDED + 1):
            gh.put(kept_name(run_id), json.dumps(rejected(RC, run_id=run_id)).encode())


def damage(gh, change):
    if change in MARKER_EDITS:
        key, value = MARKER_EDITS[change]
        gh.put(chain.MARKER, json.dumps({**json.loads(gh.bytes[chain.MARKER]), key: value}).encode())
    elif change == "not a dict":
        gh.put(chain.MARKER, b"[]")
    elif change == "digest":
        gh.bytes[chain.MARKER] = b"{}"
    elif change == "untrusted rejecting run":
        gh.runs[OLD_RUN]["run_attempt"] = 2
    elif change == "rerun attempt":
        gh.runs[NEW_RUN]["run_attempt"] = 2
    else:
        damage_history(gh, change)


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        ("not accepted", "fresh acceptance rejected"),
        ("other wheel", "another wheel or profile"),
        ("other profile", "another wheel or profile"),
        ("newer rejecting run", "not older"),
        ("same run", "not older"),
        ("run id text", "not older"),
        ("schema", "another release or schema"),
        ("project", "another release or schema"),
        ("version", "another release or schema"),
        ("not a dict", "is unreadable"),
        ("digest", "differs from its provider digest"),
        ("forged history", f"history {kept_name()} is not a rejection of v{RC} by run {OLD_RUN}"),
        ("undigested history", "has no unique provider digest"),
        ("too much history", "superseded verdicts, over"),
        ("other kept copy", f"history {kept_name()} differs from the rejected marker"),
        ("same main", "nothing changed since the rejection"),
        ("automatic dispatch", "not by a person"),
        ("app dispatch", "not by a person"),
        ("untrusted rejecting run", "no trusted first-attempt tail run"),
        ("rerun attempt", "no first-attempt tail run"),
    ],
)
def test_a_rejection_stays_unless_a_person_accepts_the_same_bytes_after_main_moved(
    tmp_path, monkeypatch, change, refusal
):
    run_id = {"newer rejecting run": NEW_RUN + 1, "same run": NEW_RUN}.get(change, OLD_RUN)
    old = rejected(
        RC,
        run_id=run_id,
        wheel="0" * 64 if change == "other wheel" else WHEEL,
        profile="9" * 64 if change == "other profile" else PROFILE,
    )
    gh = Assets(
        RC,
        old=old,
        tail=(
            OLD_MAIN if change == "same main" else NEW_MAIN,
            {"automatic dispatch": BOT, "app dispatch": APP}.get(change, PERSON),
        ),
    )
    damage(gh, change)
    before = json.loads(json.dumps(gh.rel))
    args = superseding(tmp_path, monkeypatch, gh, accepted=change != "not accepted")
    with pytest.raises(chain.ChainError, match=re.escape(refusal)):
        chain.cmd_verdict(args)
    assert gh.calls == [], "nothing is written"
    assert gh.rel == before


@pytest.mark.parametrize(
    ("lost", "refusal"),
    [(kept_name(), "is not visible with the rejected marker's digest"), (chain.MARKER, "marker on v")],
)
def test_an_upload_github_does_not_show_stops_the_supersede(tmp_path, monkeypatch, lost, refusal):
    gh = Assets(RC, old=rejected(RC))
    gh.drop = lost
    with pytest.raises(chain.ChainError, match=re.escape(refusal)):
        chain.cmd_verdict(superseding(tmp_path, monkeypatch, gh))


def test_a_rejected_final_behind_a_newer_latest_stays_rejected(tmp_path, monkeypatch):
    gh = Assets("0.9.54", old=rejected("0.9.54"), prerelease=False, latest="v0.9.55")
    with pytest.raises(chain.ChainError, match="newer final is Latest"):
        chain.cmd_verdict(superseding(tmp_path, monkeypatch, gh))
    assert gh.calls == []


def test_only_a_rejection_is_ever_superseded(monkeypatch):
    accepted = chain.marker(RC, str(OLD_RUN), good=True, snap=RC_SNAP)
    gh = Assets(RC, old=accepted)
    monkeypatch.setattr(chain, "run", gh.run)
    monkeypatch.setattr(chain, "fetch", gh.fetch)
    with pytest.raises(chain.ChainError, match="is not a rejection"):
        chain.supersede_marker(gh.read, RC, chain.marker(RC, str(NEW_RUN), good=True, snap=RC_SNAP), RC_SNAP)
    assert gh.calls == []


def test_a_builds_small_acceptance_counts_for_a_build_only(monkeypatch):
    def judged(version, **changes):
        marker = {"schema": 1, "project": "heinzel", "version": version, "accepted": True, "wheel_sha256": WHEEL}
        raw = json.dumps(marker | {"scope": "build"} | changes).encode()
        monkeypatch.setattr(chain, "fetch", lambda _: raw)
        found = release(version, prerelease=True)
        found["assets"][-1]["digest"] = f"sha256:{hashlib.sha256(raw).hexdigest()}"
        return chain.marker_of(found)

    assert judged("0.9.101.dev31")["accepted"] is True
    for version, changes in (
        ("0.9.101", {}),  # a candidate needs the app it was accepted with
        ("0.9.101", {"profile_sha256": PROFILE}),  # and a build's acceptance is none, whatever else it says
        ("0.9.99rc28", {}),
        ("0.9.101.dev31", {"scope": "release"}),
        ("0.9.101.dev31", {"wheel_sha256": "9" * 64}),
    ):
        with pytest.raises(chain.ChainError, match="another schema or is not bound"):
            judged(version, **changes)


def accepted_by(job, *, version="0.9.101", path="release-tail.yml", title="Release tail v0.9.101", **run):
    row = tail_origin(version, 4, path=f".github/workflows/{path}", display_title=title, **run)
    jobs = {"jobs": [{"name": job, "status": "completed", "conclusion": "success"}]} if job else {"jobs": []}
    read = reader({"actions/runs/4": row, "actions/runs/4/jobs": jobs})
    return chain.accepting_run(read, version, {"accepted": True, "acceptance_run": 4})


BUILD_RUN = {"version": "0.9.101.dev31", "path": "accept-build.yml", "title": "Accept build v0.9.101.dev31"}


def test_an_acceptance_counts_by_the_accepting_job_of_mains_own_run():
    assert accepted_by(chain.VERDICT_JOB) == 4
    assert accepted_by(chain.ACCEPT_BUILD_JOB, **BUILD_RUN, status="in_progress") == 4  # it names itself while it runs
    for given in (
        {"job": None},  # the tail ran, but never accepted
        {"job": chain.VERDICT_JOB, "head_sha": STRANGE},
        {"job": chain.VERDICT_JOB, "run_attempt": 2},
        {"job": chain.ACCEPT_BUILD_JOB, "path": "accept-build.yml", "title": "Accept build v0.9.101"},  # not a build
        {"job": chain.VERDICT_JOB, "version": "0.9.101.dev31"},  # a build has no tail
        {"job": chain.ACCEPT_BUILD_JOB, **BUILD_RUN, "head_sha": STRANGE},
    ):
        with pytest.raises(chain.ChainError, match=r"names no trusted run of main|did not accept"):
            accepted_by(**given)
    for marker in (
        {"accepted": False, "acceptance_run": 4},
        {"accepted": True},
        {"accepted": True, "acceptance_run": 5},
    ):
        with pytest.raises(chain.ChainError, match=r"NOT ACCEPTED|names no trusted run"):
            chain.accepting_run(reader({}), "0.9.101", marker)


def test_the_accepting_jobs_have_the_names_the_workflows_give_them():
    import yaml

    for name, job in (("release-tail.yml", chain.VERDICT_JOB), (chain.ACCEPT_BUILD, chain.ACCEPT_BUILD_JOB)):
        jobs = yaml.safe_load((ROOT / ".github/workflows" / name).read_text(encoding="utf-8"))["jobs"]
        assert [row["name"] for row in jobs.values()].count(job) == 1


def test_drafts_never_push_a_release_off_the_list():
    """GitHub lists all drafts first to a token with write rights: superseded candidates pile up there."""
    drafts = [release(f"0.9.99rc{number}", prerelease=True) | {"draft": True} for number in range(320, 0, -1)]
    listed = [*drafts, release("0.9.99rc321", prerelease=True), release("0.9.98", marker=False), release("0.9.97")]

    def read(path):
        page = int(path.partition("&page=")[2] or 1)
        return listed[(page - 1) * 100 : page * 100] if path.startswith("releases?per_page=100") else None

    assert chain.newest_final(read) == "0.9.98"
    assert chain.final_below(read, "0.9.98") == "0.9.97"
    assert chain.in_tail(read) == ["0.9.98"]
    with pytest.raises(chain.Wait, match=r"v0\.9\.98 is still in its tail"):
        chain.older_open(read, "0.9.99")


def test_a_list_without_end_is_an_error_and_not_an_empty_one(monkeypatch):
    monkeypatch.setattr(chain, "RELEASE_PAGES", 3)
    endless = [release("0.9.99rc1", prerelease=True) | {"draft": True}] * 100
    with pytest.raises(chain.ChainError, match="not read to their end in 3 pages"):
        chain.releases(lambda _: endless)
    monkeypatch.setattr(chain, "RELEASE_ROWS", 150)
    asked = []
    assert len(chain.releases(lambda path: asked.append(path) or [release("0.9.98")] * 100)) == 200
    assert asked == ["releases?per_page=100", "releases?per_page=100&page=2"]


def test_builds_never_push_a_release_off_the_list():
    """One build an hour for three days: dozens of releases above the last candidate and the last final."""
    many = [release(f"0.9.101.dev{number}", prerelease=True) for number in range(150, 0, -1)]
    listed = [*many, release("0.9.100", prerelease=True), release("0.9.99")]
    pages = {"releases?per_page=100": listed[:100], "releases?per_page=100&page=2": listed[100:]}
    assert [row["tag_name"] for row in chain.releases(pages.get)] == ["v0.9.100", "v0.9.99"]
    assert chain.newest_final(pages.get) == "0.9.99"
    with pytest.raises(chain.ChainError, match="cannot read the Core releases"):
        chain.releases({"releases?per_page=100": listed[:100]}.get)


@pytest.mark.parametrize(
    ("argv", "said", "tries"),
    [
        (["gh", "release", "download", "v1", "--clobber"], "stream error: stream ID 1; CANCEL", 2),
        (["gh", "release", "view", "v1"], "HTTP 502: Bad Gateway", 2),
        (["gh", "release", "view", "v1"], "release not found", 1),
        (["gh", "release", "upload", "v1", "a"], "HTTP 502: Bad Gateway", 1),
        (["gh", "api", "--method", "POST", "x"], "HTTP 502: Bad Gateway", 1),
    ],
)
def test_a_command_is_asked_again_only_when_it_reads_and_met_a_server_error(monkeypatch, argv, said, tries):
    answers = iter([subprocess.CompletedProcess(argv, 1, "", said), subprocess.CompletedProcess(argv, 0, "fine", "")])
    calls, pauses = [], []
    monkeypatch.setattr(chain.subprocess, "run", lambda given, **_: calls.append(given) or next(answers))
    monkeypatch.setattr(chain.time, "sleep", pauses.append)
    if tries == 1:
        with pytest.raises(chain.ChainError, match="failed"):
            chain.run(argv)
    else:
        assert chain.run(argv) == "fine"
    assert len(calls) == tries
    assert pauses == [5][: tries - 1]


def test_an_artifact_is_downloaded_again_after_a_server_error(monkeypatch):
    answers = iter(
        [subprocess.CompletedProcess([], 1, b"", b"HTTP 502"), subprocess.CompletedProcess([], 0, b"zip", b"")]
    )
    monkeypatch.setattr(chain.subprocess, "run", lambda *_, **__: next(answers))
    monkeypatch.setattr(chain.time, "sleep", lambda _seconds: None)
    assert chain.download_artifact(7) == b"zip"
