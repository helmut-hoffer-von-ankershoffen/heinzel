"""The gates of a release: what may be cut, signed, tagged, published and promoted (scripts/)."""

import ast
import hashlib
import json
from dataclasses import replace
from functools import cache

import pytest

from tests._fail_closed import (
    ENDED,
    GONE,
    ROOT,
    UNFINISHED,
    Case,
    Gate,
    assert_fails_closed,
    give,
    ids,
    reading,
    script,
)
from tests.unit import (
    main_batch_test,
    merge_gate_test,
    release_apps_test,
    release_base_test,
    release_candidate_test,
    release_chain_test,
    release_control_test,
    release_cut_test,
    release_latest_test,
    release_retag_test,
    release_signing_policy_test,
)

pytestmark = pytest.mark.unit

apps, base, batch, candidate, chain, control, cut, latest, merging, notes, pypi, retag, signing, sonar, testflight = (
    map(
        script,
        (
            "release_apps",
            "release_base",
            "main_batch",
            "release_candidate",
            "release_chain",
            "release_control",
            "release_cut",
            "release_latest",
            "merge_gate",
            "release_notes",
            "pypi_release",
            "release_retag",
            "release_signing_policy",
            "sonar_gate",
            "release_testflight",
        ),
    )
)
TIP, BASE, HEAD, TREE = (letter * 40 for letter in "abcd")
WHEEL, PROFILE = release_chain_test.WHEEL, release_chain_test.PROFILE
OWNER = {"full_name": base.REPOSITORY}


# ------------------------------------------------------------------------------------------------ the base

JOBS = "actions/runs/7/attempts/1/jobs"


def passed_jobs():
    jobs = [{"id": 1, "name": "CI OK", "conclusion": "success"}, {"id": 2, "name": "Lint", "conclusion": "success"}]
    return Case({JOBS: {"total_count": 2, "jobs": jobs}})


def receipt_evidence():
    test = release_base_test
    return Case(receipt=test.receipt(), run=dict(test.RUN), pull=dict(test.PULL), tree=test.TREE)


def merged_evidence():
    test = release_base_test
    return Case(pulls=[test.PULL], runs=[test.RUN], jobs=test.JOBS, artifacts=[test.ARTIFACT])


def ask_receipt(evidence, _world):
    api = release_base_test.Api(**evidence)
    commit = base.Commit(release_base_test.MERGED, release_base_test.TREE)
    return base.has_receipt(api.read, api.download, commit, release_base_test.PINS, frozenset({release_base_test.BASE}))


BASES = [
    Gate(
        function=base.verdict,
        ask=lambda run, _: base.verdict([run]),
        good=lambda: base.Run(7, 1, "completed", "success", gate=True),
        parts=[("status",), ("conclusion",), ("gate",)],
        runs=[],
        also={f"a retry that ended {end}": (("conclusion",), end) for end in ("cancelled", "skipped", "failure")}
        | {"a run that is not over": (("status",), "in_progress")},
        refused=lambda answer: answer != "pass",
        fine={
            f"gate: {odd}": "typed: only `main_runs` builds a Run, and `gate_passed` decides this field"
            for odd in ("another type", "not a number", "minus one", "a truncated answer")
        },
    ),
    Gate(
        function=base.gate_passed,
        ask=lambda answers, _: base.gate_passed(reading(answers), {"id": 7}, 1),
        good=passed_jobs,
        parts=[(JOBS, "jobs", 0, "name"), (JOBS, "jobs", 0, "conclusion"), (JOBS, "jobs", 1, "conclusion")],
        sources=[(JOBS,)],
        also={"a cancelled job": ((JOBS, "jobs", 1, "conclusion"), "cancelled")},
        refusal=candidate.CandidateError,
    ),
    Gate(
        function=base.check_receipt,
        ask=lambda e, _: base.check_receipt(e["receipt"], e["run"], e["pull"], e["tree"]) or "passed",
        good=receipt_evidence,
        parts=[
            ("receipt",),
            *(("receipt", key) for key in release_base_test.receipt() if key != "sources"),  # `has_receipt` reads those
            ("tree",),
            ("pull", "head"),
            ("run", "id"),
        ],
        refusal=base.BaseError,
    ),
    Gate(
        function=base.has_receipt,
        ask=ask_receipt,
        good=merged_evidence,
        parts=[
            ("pulls",),
            ("runs",),
            ("jobs",),
            ("artifacts",),
            ("jobs", 0, "conclusion"),
            ("jobs", 1, "conclusion"),
            ("artifacts", 0, "expired"),
            ("artifacts", 0, "created_at"),
        ],
        also={
            "a cancelled run": (("runs", 0, "conclusion"), "cancelled"),
            "a run that is not over": (("runs", 0, "status"), "in_progress"),
            "a newer run that failed": (
                ("runs",),
                [release_base_test.RUN, release_base_test.RUN | {"id": 12, "conclusion": "failure"}],
            ),
        },
        refusal=(base.BaseError, base.ToolError),
    ),
]


# ------------------------------------------------------------------------------------------------ the candidate


def candidate_evidence():
    return release_candidate_test.evidence()


def ask_candidate(evidence, _world):
    test = release_candidate_test
    return candidate.validate(evidence, candidate.ExpectedCandidate(test.RUN, test.PR, test.HEAD, test.TREE), test.PINS)


def served():
    test = release_candidate_test
    value = test.evidence()
    artifacts = [test._artifact(10, candidate.ARTIFACT, "2026-01-01T00:05:00Z")]
    get, download, pins = test._serve(value, artifacts)
    return Case(answers=Case(get.__self__), archive=download(10), pins=pins)


def ask_verified(evidence, _world):
    test = release_candidate_test
    return candidate.verify(
        reading(evidence["answers"]),
        lambda _: give(evidence["archive"]),
        candidate.ExpectedCandidate(test.RUN, test.PR, test.HEAD, test.TREE),
        evidence["pins"],
    )


RUN = f"actions/runs/{release_candidate_test.RUN}"
CANDIDATE_JOB_PAGES = [path for path in served()["answers"] if path.startswith(f"{RUN}/attempts/1/jobs?")]
CANDIDATE_JOBS = CANDIDATE_JOB_PAGES[0]
CANDIDATES = [
    Gate(
        function=candidate.validate,
        ask=ask_candidate,
        good=candidate_evidence,
        parts=[
            ("jobs",),
            ("run", "run_attempt"),
            ("run", "repository"),
            ("run", "head_repository"),
            ("run", "path"),
            ("run", "event"),
            ("run", "created_at"),
            ("jobs", 0, "conclusion"),
            ("jobs", 0, "status"),
            ("jobs", 0, "head_sha"),
            ("jobs", 0, "run_attempt"),
            ("pr", "state"),
            ("pr", "draft"),
            ("pr", "head"),
            ("head", "sha"),
            ("source", "sha"),
            ("source", "parents"),
            *(("proof", key) for key in ("schema", "run_id", "run_attempt", "head", "tree", "version", "sources")),
        ],
        runs=[("run",)],
        refusal=candidate.CandidateError,
    ),
    Gate(
        function=candidate.verify,
        ask=ask_verified,
        good=served,
        parts=[("pins",), ("archive",)],
        sources=[
            ("answers", RUN),
            *(("answers", page) for page in CANDIDATE_JOB_PAGES),
            ("answers", f"{RUN}/artifacts?per_page=100"),
            ("answers", f"pulls/{release_candidate_test.PR}"),
            ("answers", f"commits/{release_candidate_test.HEAD}"),
            ("answers", f"commits/{release_candidate_test.MERGE}"),
            ("archive",),
        ],
        runs=[("answers", RUN)],
        refusal=candidate.CandidateError,
    ),
]


# ------------------------------------------------------------------------------------------------ the chain

CI_RUNS = f"actions/workflows/ci.yml/runs?head_sha={TIP}&per_page=100"
COMPARE = f"compare/{release_chain_test.BASE}...{release_chain_test.HEAD}"
RELEASE_HEAD = f"commits/{release_chain_test.HEAD}"
MERGED = "9" * 40


def pr_content():
    test = release_chain_test
    return Case({RELEASE_HEAD: {"parents": [{"sha": test.BASE}]}, COMPARE: test.content()})


TAG = "git/ref/tags/v0.9.54"
MAIN = {
    TAG: {"ref": "refs/tags/v0.9.54", "object": {"type": "commit", "sha": BASE}},
    "git/ref/heads/main": {"ref": "refs/heads/main", "object": {"type": "commit", "sha": TIP}},
    "branches/main": {"name": "main", "protected": True},
    f"commits/{BASE}": {"parents": []},
    f"compare/{BASE}...{TIP}": {"status": "ahead"},
    f"compare/{HEAD}...{TIP}": {"status": "ahead"},
    f"compare/{BASE}...{HEAD}": {"status": "ahead"},
}
"""main: first the released commit BASE, then HEAD, whose code ran, then TIP."""


def tail_origin():
    origin = release_chain_test.run_row(event="workflow_dispatch", run_id=5)
    origin.update(path=".github/workflows/release-tail.yml", display_title="Release tail v0.9.54", head_sha=HEAD)
    return Case({"actions/runs/5": origin, **MAIN})


def merge_evidence():
    message = "chore(release): v0.9.54 (#9)\n\nHeinzel-Release-Tail: 1729"
    landed = {"parents": [{"sha": BASE}], "commit": {"tree": {"sha": TREE}, "message": message}}
    return Case(merged={"merged": True, "merge_commit_sha": MERGED}, answers=Case({f"commits/{MERGED}": landed}))


def accepted_releases():
    marker = chain.marker("0.9.54", "5", good=True, snap=release_chain_test.SNAP)
    raw = json.dumps(marker).encode()
    row = release_chain_test.release("0.9.54")
    row["assets"][-1]["digest"] = "sha256:" + hashlib.sha256(raw).hexdigest()
    return Case(answers=Case({"releases": [row], **tail_origin()}), marker=raw, snap=release_chain_test.SNAP)


def ask_newest(evidence, world):
    world.patch.setattr(chain, "fetch", lambda *_: give(evidence["marker"]))
    return chain.newest_accepted(reading(evidence["answers"]))


def ask_resumed(evidence, world):
    world.patch.setattr(chain, "fetch", lambda *_: give(evidence["marker"]))
    rows = {"releases/tags/v0.9.54": evidence["answers"]["releases"][0], **tail_origin()}
    chain.resume_marker(reading(rows), "0.9.54", evidence["snap"])
    return "passed"


def ask_judged(evidence, world):
    for os_name, artifact in chain.RECEIPTS.items():
        if evidence[os_name] is not GONE:
            (world.tmp / artifact).mkdir(parents=True)
            text = (
                evidence[os_name] if isinstance(evidence[os_name], str) else json.dumps(evidence[os_name], default=str)
            )
            (world.tmp / artifact / "result.json").write_text(text)
    return chain.judge(world.tmp, release_chain_test.SNAP, "5", "1")[0]


def profile_evidence():
    content = release_chain_test.profile("0.9.54")
    return Case(content=content, app=release_chain_test.app_release("0.9.54", content), wheel=WHEEL)


def rules_and_checks():
    test = release_chain_test
    return Case(
        {
            "rules/branches/main": test.RULES,
            f"{RELEASE_HEAD}/check-runs": {"check_runs": [test.check("CI OK")]},
            f"{RELEASE_HEAD}/status": {"statuses": [{"context": "SonarCloud", "state": "success"}]},
        }
    )


def main_evidence():
    return Case({**release_chain_test.routes(), f"commits/{TIP}/pulls": []})


CANDIDATE_RUNS = f"actions/workflows/ci.yml/runs?head_sha={release_candidate_test.HEAD}&per_page=100"


def release_pr_evidence():
    """Everything GitHub says about a release PR whose CI passed, and its source artifact."""
    test = release_candidate_test
    found = served()
    run = found["answers"][RUN]
    listed = {"total_count": 1, "workflow_runs": [run]}
    content = {
        "total_commits": 1,
        "commits": [{"sha": test.HEAD, "commit": {"message": "chore(release): v0.9.18"}}],
        "files": [{"filename": name, "status": "modified"} for name in ("pyproject.toml", "uv.lock")],
    }
    head = f"commits/{test.HEAD}"
    more = {
        CANDIDATE_RUNS: listed,
        f"{CANDIDATE_RUNS}&page=1": listed,
        f"compare/{test.BASE}...{test.HEAD}": content,
        head: {**found["answers"][head], "parents": [{"sha": test.BASE}]},
    }
    blobs = {
        name.replace(test.MERGE, test.HEAD): blob for name, blob in found["answers"].items() if "contents/" in name
    }
    return Case(answers=Case({**found["answers"], **more, **blobs}), archive=found["archive"])


def ask_release_pr(evidence, world):
    world.patch.setattr(chain, "download_artifact", lambda *_: give(evidence["archive"]))
    read = reading(evidence["answers"])
    listing = evidence["answers"][CANDIDATE_RUNS]
    same = {f"{CANDIDATE_RUNS}&page=1": listing}  # both readers of the list see the same answer
    return chain.verify_candidate(
        lambda path: give(same[path]) if path in same else read(path), release_candidate_test.PR, "0.9.18"
    )


def each_run_as(**change):
    """The candidate's run with other facts, in the list as well as on its own."""
    evidence = release_pr_evidence()
    run = {**evidence["answers"][RUN], **change}
    listed = {"total_count": 1, "workflow_runs": [run]}
    return Case(answers=Case({**evidence["answers"], RUN: run, CANDIDATE_RUNS: listed}), archive=evidence["archive"])


CHAIN = [
    Gate(
        function=chain.verify_candidate,
        ask=ask_release_pr,
        good=release_pr_evidence,
        parts=[
            ("answers", CANDIDATE_JOBS, "jobs", 0, "conclusion"),
            ("answers", CANDIDATE_JOBS, "jobs", 0, "head_sha"),
            ("answers", f"pulls/{release_candidate_test.PR}", "state"),
            ("answers", f"pulls/{release_candidate_test.PR}", "head"),
            ("answers", f"pulls/{release_candidate_test.PR}", "title"),
        ],
        sources=[
            ("answers", CANDIDATE_RUNS),
            ("answers", RUN),
            *(("answers", page) for page in CANDIDATE_JOB_PAGES),
            ("answers", f"pulls/{release_candidate_test.PR}"),
            ("answers", f"commits/{release_candidate_test.HEAD}"),
            ("archive",),
        ],
        also={
            **{f"the whole run ended {end}": ((), each_run_as(conclusion=end)) for end in ENDED},
            **{f"the whole run is {state}": ((), each_run_as(status=state, conclusion=None)) for state in UNFINISHED},
            "a fourth attempt": ((), each_run_as(run_attempt=4)),
            "a run of another commit": ((), each_run_as(head_sha="9" * 40)),
            "a second run of the same head": (
                ("answers", CANDIDATE_RUNS),
                {"total_count": 2, "workflow_runs": [release_candidate_test.evidence()["run"]] * 2},
            ),
            "a job that was cancelled": (("answers", CANDIDATE_JOBS, "jobs", 0, "conclusion"), "cancelled"),
        },
        refusal=(chain.ChainError, chain.Wait),
    ),
    Gate(  # the same gate: while CI runs the release waits, it does not stop
        function=chain.verify_candidate,
        ask=ask_release_pr,
        good=release_pr_evidence,
        also={f"the whole run is {state}": ((), each_run_as(status=state, conclusion=None)) for state in UNFINISHED},
        refusal=chain.Wait,
    ),
    Gate(
        function=chain.main_gate,
        ask=lambda answers, _: chain.main_gate(reading(answers), TIP),
        good=main_evidence,
        parts=[
            (CI_RUNS, "workflow_runs"),
            (CI_RUNS, "total_count"),
            ("actions/runs/7/attempts/1/jobs", "jobs", 0, "conclusion"),
            ("actions/runs/9/attempts/1/jobs", "jobs", 0, "conclusion"),
        ],
        sources=[(CI_RUNS,), ("actions/runs/7/attempts/1/jobs",), ("actions/runs/9/attempts/1/jobs",)],
        runs=[(CI_RUNS, "workflow_runs", 0), (CI_RUNS, "workflow_runs", 1)],
        refusal=(chain.ChainError, chain.Wait),
    ),
    Gate(
        function=chain.verify_main_jobs,
        ask=lambda answers, _: chain.verify_main_jobs(reading(answers), TIP, 7, "ubuntu-24.04") or "passed",
        good=main_evidence,
        parts=[
            (JOBS, "jobs", 0, key)
            for key in ("name", "status", "conclusion", "head_sha", "run_id", "run_attempt", "runner_id", "steps")
        ]
        + [(JOBS, "jobs", 0, "steps", 0, "conclusion")],
        sources=[(JOBS,)],
        refusal=chain.ChainError,
    ),
    Gate(
        function=chain.verify_pr_content,
        ask=lambda answers, _: (
            chain.verify_pr_content(reading(answers), release_chain_test.pr(9, "release/v0.9.54"), "0.9.54") or "passed"
        ),
        good=pr_content,
        parts=[
            (COMPARE, "total_commits"),
            (COMPARE, "commits"),
            (COMPARE, "files"),
            (COMPARE, "commits", 0, "sha"),
            (COMPARE, "commits", 0, "commit"),
            (COMPARE, "files", 0, "status"),
            (COMPARE, "files", 0, "filename"),
            (RELEASE_HEAD, "parents"),
        ],
        sources=[(COMPARE,), (RELEASE_HEAD,)],
        refusal=chain.ChainError,
    ),
    Gate(
        function=chain.verified_merge,
        ask=lambda e, _: chain.verified_merge(
            reading(e["answers"]), 9, e["merged"], BASE, TREE, chain_run="1729", require_tail=True
        ),
        good=merge_evidence,
        parts=[
            ("merged",),
            ("merged", "merged"),
            ("merged", "merge_commit_sha"),
            ("answers", f"commits/{MERGED}", "parents"),
            ("answers", f"commits/{MERGED}", "commit"),
            ("answers", f"commits/{MERGED}", "commit", "message"),
            ("answers", f"commits/{MERGED}", "commit", "tree"),
        ],
        sources=[("answers", f"commits/{MERGED}")],
        refusal=chain.ChainError,
    ),
    Gate(
        function=chain.trusted_tail_run,
        ask=lambda answers, _: chain.trusted_tail_run(reading(answers), "0.9.54", 5),
        good=tail_origin,
        parts=[
            ("actions/runs/5", key)
            for key in ("path", "event", "head_branch", "status", "display_title", "run_attempt", "head_repository")
        ]
        + [(TAG, "ref"), (TAG, "object", "sha"), ("branches/main", "protected")]
        + [(path, "status") for path in MAIN if path.startswith("compare/")],
        sources=[("actions/runs/5",), (TAG,), ("branches/main",)],
        also={
            "code that is not in main": ((f"compare/{HEAD}...{TIP}", "status"), "diverged"),
            "code older than the release": ((f"compare/{BASE}...{HEAD}", "status"), "behind"),
            "a tag that is called main": (("git/ref/heads/main", "ref"), "refs/tags/main"),
        },
    ),
    Gate(
        function=chain.newest_accepted,
        ask=ask_newest,
        good=accepted_releases,
        parts=[
            ("answers", "releases", 0, "draft"),
            ("answers", "releases", 0, "prerelease"),
            ("answers", "releases", 0, "assets"),
        ],
        sources=[("answers", "releases"), ("answers", "actions/runs/5"), ("marker",)],
        refusal=chain.ChainError,
    ),
    Gate(
        function=chain.resume_marker,
        ask=ask_resumed,
        good=accepted_releases,
        parts=[("snap", "wheel_sha256"), ("snap", "profile_sha256")],
        sources=[("marker",)],
        refusal=chain.ChainError,
    ),
    Gate(
        function=chain.judge,
        ask=ask_judged,
        good=lambda: Case({name: release_chain_test.receipt(name) for name in chain.RECEIPTS}),
        parts=[
            *((name,) for name in chain.RECEIPTS),
            *(
                ("Linux", key)
                for key in ("schema", "verdict", "public_path_proof", "expectation_supplied", "sharding", "ci")
            ),
            ("Linux", "published"),
            ("Linux", "ci", "run_id"),
            ("Linux", "ci", "run_attempt"),
            ("Linux", "published", "core_wheel_sha256"),
            ("Linux", "published", "profile_sha256"),
        ],
        refusal=chain.ChainError,
    ),
    Gate(
        function=chain.validate_profile,
        ask=lambda e, _: chain.validate_profile(e["content"], "0.9.54", e["wheel"], e["app"]),
        good=profile_evidence,
        parts=[("wheel",), ("app", "assets"), ("app", "assets", 0, "digest"), ("app", "assets", 1, "digest")],
        refusal=chain.ChainError,
        also={"another file": (("content",), b"{}")},
    ),
    Gate(
        function=chain.required_checks,
        ask=lambda answers, _: chain.required_checks(reading(answers)),
        good=rules_and_checks,
        parts=[
            ("rules/branches/main", 1, "parameters"),
            ("rules/branches/main", 1, "parameters", "required_status_checks"),
        ],
        sources=[("rules/branches/main",)],
        refusal=chain.ChainError,
    ),
    Gate(
        function=chain.checks_pass,
        ask=lambda answers, _: (
            chain.checks_pass(reading(answers), release_chain_test.HEAD, ["CI OK", "SonarCloud"]) or "passed"
        ),
        good=rules_and_checks,
        parts=[
            (f"{RELEASE_HEAD}/check-runs", "check_runs"),
            (f"{RELEASE_HEAD}/check-runs", "check_runs", 0, "conclusion"),
            (f"{RELEASE_HEAD}/check-runs", "check_runs", 0, "status"),
            (f"{RELEASE_HEAD}/status", "statuses"),
            (f"{RELEASE_HEAD}/status", "statuses", 0, "state"),
        ],
        sources=[(f"{RELEASE_HEAD}/check-runs",), (f"{RELEASE_HEAD}/status",)],
        also={"a cancelled check": ((f"{RELEASE_HEAD}/check-runs", "check_runs", 0, "conclusion"), "cancelled")},
        refusal=(chain.ChainError, chain.Wait),
    ),
    Gate(
        function=chain.tail_required,
        ask=lambda answers, _: chain.tail_required(reading(answers), HEAD),
        good=lambda: Case(
            {
                f"commits/{HEAD}/status": {
                    "sha": HEAD,
                    "total_count": 1,
                    "statuses": [{"context": chain.DEFER_LATEST_STATUS, "state": "success"}],
                }
            }
        ),
        parts=[(f"commits/{HEAD}/status", key) for key in ("sha", "total_count", "statuses")],
        sources=[(f"commits/{HEAD}/status",)],
        refusal=chain.ChainError,
        refused=lambda _answer: False,  # "no tail is required" of an answer nobody could read is the harm
        also={},
    ),
    Gate(
        function=chain.rc_release_pr_refusal,
        ask=lambda e, _: chain.rc_release_pr_refusal("0.9.99rc3", e["channels"], reading(e["answers"])),
        good=lambda: Case(channels="", answers=Case(rulesets=[])),
        sources=[("answers", "rulesets")],
        also={"the switch is on": (("channels",), "rc")},
        refused=bool,
    ),
]


# ------------------------------------------------------------------------------------------------ hold, cut, signing


def hold_evidence():
    status = {"context": "release/hold", "state": "success", "description": "cleared"}
    return Case({"actions/variables/RELEASE_HOLD": None, f"commits/{HEAD}/statuses": [status]})


def ask_hold(answers, _world):
    clock = iter(range(0, 10_000, 30))
    read = reading(answers)

    def api(path):
        try:
            return read(path)
        except Exception:  # noqa: BLE001 - as `gate_command` does: what `gh` can't read is None
            return None

    return control.gate(
        "tag",
        env={"RELEASE_HOLD": "all"},
        commit=HEAD,
        wait=60,
        api=api,
        clock=lambda: next(clock),
        sleep=lambda _: None,
    )


STATUSES = f"commits/{HEAD}/statuses"


def owner_settings():
    read = release_cut_test.settings()
    return Case(read.__self__)


ENVIRONMENT = "environments/{}/deployment-branch-policies?per_page=100"
SIGNING = ENVIRONMENT.format("macos-developer-id")
EFFECTIVE = f"rules/branches/release%2F{release_cut_test.TAG}"
RULESETS = "rulesets?includes_parents=false&per_page=100"


def signing_env():
    return dict(release_signing_policy_test._env())


def tag_env():
    return Case(env=dict(release_signing_policy_test._tag_env()), source="c" * 40, base=None)


CUTS = [
    Gate(
        function=control.gate,
        ask=ask_hold,
        good=hold_evidence,
        parts=[(STATUSES, 0, "state"), (STATUSES, 0, "context")],
        sources=[(STATUSES,)],
        also={
            "a hold without a description": ((STATUSES,), [{"context": "release/hold", "state": "pending"}]),
            "a hold with an empty description": (
                (STATUSES,),
                [{"context": "release/hold", "state": "pending", "description": ""}],
            ),
            "the variable still holds": (("actions/variables/RELEASE_HOLD",), {"value": "tag"}),
        },
        refusal=control.ControlError,
        refused=lambda code: code == control.HELD,
    ),
    Gate(
        function=control.authorize,
        ask=lambda e, _: (
            control.authorize(e["action"], e["actor"], e["operators"], e["reason"], e["bead"]) or "allowed"
        ),
        good=lambda: Case(
            action="waive",
            actor="owner-login",
            operators=release_control_test.OPS,
            reason="the runner died",
            bead="heinzel-management-od1te",
        ),
        parts=[("action",), ("actor",), ("operators",), ("reason",), ("bead",)],
        refusal=control.ControlError,
        fine={"reason: a truncated answer": "a reason is any text"},
    ),
    Gate(
        function=cut.ready,
        ask=lambda e, _: cut.ready(reading(e), release_cut_test.TAG, "rc", ROOT),
        good=owner_settings,
        parts=[
            ("rulesets/1", "enforcement"),
            ("rulesets/1", "target"),
            ("rulesets/3", "enforcement"),
            ("rulesets/3", "conditions"),
            ("rulesets/3", "conditions", "ref_name", "include"),
            ("rulesets/3", "conditions", "ref_name", "exclude"),
            ("rulesets/3", "rules"),
            ("rulesets/3", "bypass_actors"),
            ("rulesets/5", "bypass_actors"),
            (ENVIRONMENT.format("release"), "branch_policies"),
            (SIGNING, "branch_policies"),
        ],
        sources=[(RULESETS,), ("rulesets/3",), (EFFECTIVE,), (ENVIRONMENT.format("release"),), (SIGNING,)],
        refusal=cut.CutError,
        refused=bool,
        fine={
            "rulesets/1.enforcement": "GitHub lists it as active and names its rules among the branch's effective ones",
            "rulesets/3.bypass_actors: missing": "the job token can't see it; the owner checks it (settings note, B4)",
            "rulesets/5.bypass_actors: missing": "the same",
            "rulesets/3.conditions.ref_name.exclude: missing": "GitHub leaves out an empty one",
        },
    ),
    Gate(
        function=cut.admitted,
        ask=lambda e, _: cut.environment_gaps(reading(e), {("refs/tags/v*rc*", "creation")}),
        good=owner_settings,
        parts=[(SIGNING, "branch_policies")],
        sources=[(ENVIRONMENT.format("release"),), (SIGNING,)],
        refused=bool,
    ),
    Gate(
        function=cut.pypi_gap,
        ask=lambda e, _: cut.pypi_gap(lambda: give(e["index"])),
        good=lambda: Case(index=release_cut_test.pypi(2469, 100)),
        parts=[("index", "releases"), ("index", "releases", "0.0.0", 0, "size")],
        sources=[("index",)],
        refused=bool,
    ),
    Gate(
        function=signing.trusted_runner,
        ask=lambda env, _: signing.trusted_runner(env),
        good=lambda: {**signing_env(), **release_signing_policy_test.VM},
        parts=[(key,) for key in release_signing_policy_test.VM],
    ),
    Gate(
        function=signing.admit,
        ask=lambda e, _: signing.admit(
            e["env"],
            "publish",
            release_signing_policy_test.SHA,
            source=lambda *_: give(e["source"]),
            base=lambda _: give(e["base"]),
        ),
        good=tag_env,
        parts=[("env", key) for key in release_signing_policy_test._tag_env()],
        refusal=signing.PolicyError,
        also={
            "the source rule refuses": (("source",), signing.PolicyError("no")),
            "the base rule refuses": (("base",), signing.PolicyError("no")),
            "a fourth attempt": (("env", "GITHUB_RUN_ATTEMPT"), "4"),
        },
    ),
]


# ------------------------------------------------------------------------------------------------ PyPI


def producer():
    run = {
        "id": 123,
        "run_attempt": 1,
        "repository": {"full_name": pypi.REPOSITORY},
        "head_sha": TIP,
        "path": ".github/workflows/release-tag.yml",
        "head_branch": "main",
        "event": "push",
        "status": "completed",
        "conclusion": "success",
    }
    made = {"run_id": 123, "attempt": 1, "source_ref": "refs/heads/main", "workflow": run["path"]}
    return Case(
        manifest={"commit": TIP, "version": "1.2.3", "producer": made},
        run=run,
        branch={"name": "main", "protected": True},
    )


INVOCATION = f"https://github.com/{pypi.REPOSITORY}/actions/runs/123/attempts/1"
SUBJECT = "heinzel-1.2.3-py3-none-any.whl"


def proofs():
    workflow = ".github/workflows/release-tag.yml"
    certificate = {
        "runInvocationURI": INVOCATION,
        "buildConfigURI": f"https://github.com/{pypi.REPOSITORY}/{workflow}@refs/heads/main",
        "buildConfigDigest": TIP,
        "runnerEnvironment": "github-hosted",
    }
    built = {
        "externalParameters": {
            "workflow": {
                "repository": f"https://github.com/{pypi.REPOSITORY}",
                "path": workflow,
                "ref": "refs/heads/main",
            }
        },
        "internalParameters": {"github": {"runner_environment": "github-hosted"}},
    }
    statement = {
        "predicateType": "https://slsa.dev/provenance/v1",
        "subject": [{"name": SUBJECT, "digest": {"sha256": WHEEL}}],
        "predicate": {"buildDefinition": built, "runDetails": {"metadata": {"invocationId": INVOCATION}}},
    }
    result = {
        "signature": {"certificate": certificate},
        "verifiedTimestamps": ["verified"],
        "statement": statement,
    }
    return Case(proofs=[{"verificationResult": result}], manifest=producer()["manifest"])


def published_files():
    files = {SUBJECT: b"wheel", "heinzel-1.2.3.tar.gz": b"sdist"}
    manifest = {"files": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}}
    files["artifact-manifest.json"] = json.dumps(manifest).encode()
    assets = [
        {
            "name": name,
            "id": number,
            "digest": f"sha256:{hashlib.sha256(data).hexdigest()}",
            "browser_download_url": f"https://github.com/{pypi.REPOSITORY}/releases/download/v1.2.3/{name}",
        }
        for number, (name, data) in enumerate(files.items(), 1)
    ]
    return Case(files=files, release={"assets": assets}, manifest=manifest)


def ask_assets(evidence, world):
    for name, data in evidence["files"].items():
        (world.tmp / name).write_bytes(data)
    pypi.verify_assets(evidence["release"], world.tmp, "v1.2.3", evidence["manifest"])
    return "passed"


def genuine_release():
    return {
        "tag_name": "v1.2.3",
        "draft": False,
        "prerelease": False,
        "published_at": "2026-12-20T08:00:00Z",
        "html_url": f"https://github.com/{pypi.REPOSITORY}/releases/tag/v1.2.3",
    }


def ask_source(release, world):
    """A release from main."""
    world.patch.setattr(pypi, "verify_checkout", lambda *_: TIP)
    world.patch.setattr(pypi, "verify_source_rule", lambda *_: False)
    return pypi.verify_source(world.tmp, "v1.2.3", release)


def ask_promoted_source(evidence, world):
    """A release whose tag is the head of its release branch: a promotion made it one."""
    world.patch.setattr(pypi, "verify_checkout", lambda *_: TIP)
    world.patch.setattr(pypi, "verify_source_rule", lambda *_: give(evidence["rule"]))
    world.patch.setattr(pypi, "verify_promotion", lambda *_: give(evidence["promotion"]))
    return pypi.verify_source(world.tmp, "v1.2.3", evidence["release"])


def ask_remote_tag(answer, world):
    world.patch.setattr(pypi, "_git", lambda *_: give(answer))
    pypi.verify_remote_tag(world.tmp, "v1.2.3", TIP)
    return "passed"


RESULT = ("proofs", 0, "verificationResult")
PYPI = [
    Gate(
        function=pypi.verify_producer,
        ask=lambda e, _: pypi.verify_producer(e["manifest"], "v1.2.3", TIP, e["run"], e["branch"]) or "passed",
        good=producer,
        parts=[
            ("run",),
            ("branch",),
            ("manifest",),
            ("branch", "protected"),
            *(("manifest", "producer", key) for key in ("run_id", "attempt", "source_ref", "workflow")),
            ("manifest", "producer"),
            *(("run", key) for key in ("run_attempt", "repository", "path", "head_branch", "event")),
        ],
        runs=[("run",)],
        refusal=pypi.ReleaseError,
    ),
    Gate(
        function=pypi.verify_provenance,
        ask=lambda e, _: pypi.verify_provenance(e["proofs"], e["manifest"], SUBJECT, WHEEL) or "passed",
        good=proofs,
        parts=[
            ("proofs",),
            ("proofs", 0),
            RESULT,
            (*RESULT, "signature"),
            (*RESULT, "signature", "certificate"),
            (*RESULT, "verifiedTimestamps"),
            (*RESULT, "statement"),
            (*RESULT, "statement", "subject"),
            (*RESULT, "statement", "subject", 0, "digest"),
            (*RESULT, "statement", "predicate"),
        ],
        refusal=pypi.ReleaseError,
    ),
    Gate(
        function=pypi.verify_assets,
        ask=ask_assets,
        good=published_files,
        parts=[
            ("release",),
            ("release", "assets"),
            *(("release", "assets", 0, key) for key in ("id", "digest", "browser_download_url")),
            ("manifest", "files"),
            ("manifest", "files", SUBJECT),
        ],
        refusal=pypi.ReleaseError,
    ),
    Gate(
        function=pypi.verify_source,
        ask=ask_source,
        good=genuine_release,
        parts=[(), *((key,) for key in genuine_release())],
        refusal=pypi.ReleaseError,
        fine={
            f"published_at: {odd}": "GitHub answers a time, or null for what is not published"
            for odd in ("an empty text", "a truncated answer")
        },
    ),
    Gate(
        function=pypi.verify_source,
        ask=ask_promoted_source,
        good=lambda: Case(rule=True, promotion=7, release=genuine_release() | {"assets": [{"name": "promotion.json"}]}),
        parts=[*(("release", key) for key in ("tag_name", "draft", "prerelease", "html_url")), ("release", "assets")],
        also={
            "still a candidate": (("release", "prerelease"), True),
            "no record of a promotion": (("release", "assets"), []),
            "no run wrote the record": (("promotion",), pypi.ReleaseError("no")),
            "the source rule refuses": (("rule",), pypi.ReleaseError("no")),
        },
        refusal=pypi.ReleaseError,
    ),
    Gate(
        function=pypi.verify_remote_tag,
        ask=ask_remote_tag,
        good=lambda: f"{TIP}\trefs/tags/v1.2.3\n",
        also={
            "a moved tag": ((), f"{HEAD}\trefs/tags/v1.2.3\n"),
            "no tag": ((), ""),
            "git refuses": ((), pypi.ReleaseError("git")),
            "a cut line": ((), f"{TIP}\n"),
        },
        refusal=pypi.ReleaseError,
    ),
]


# ------------------------------------------------------------------------------------------------ Latest, batches


def lineage():
    return Case(release_latest_test.lineage())


CHAIN_RUN = "actions/runs/1729/attempts/1"
MERGE_PULLS = f"commits/{release_latest_test.MERGE}/pulls?per_page=100"


JUDGED = ("quality", "projectStatus", "status")


def ask_sonar(evidence, _world):
    """`Gate.judge` over one answer per question."""

    def read(url, _headers=None):
        return give(evidence["quality" if "project_status" in url else "ratings"])

    return merging.Gate("owner/thing", "7", HEAD, "token", read=read).judge("project")


def sonar_answers():
    measures = [{"metric": metric, "value": "1.0"} for metric in merging.RATINGS]
    return Case(quality={"projectStatus": {"status": "OK"}}, ratings={"component": {"measures": measures}})


def ask_coverage(evidence, _world):
    def read(url, _headers=None):
        return give(evidence["checks" if "check-runs" in url else "artifacts"])

    now = iter(range(0, 100_000_000, 10_000))
    gate = merging.Gate("owner/thing", "7", HEAD, "token", read=read, sleep=lambda _: None, clock=lambda: next(now))
    gate.read_bytes = lambda *_: merge_gate_test.World().zip("")
    return gate.run_coverage("Coverage", 70.0)


def coverage_answers():
    job = {
        "name": "Coverage",
        "status": "completed",
        "conclusion": "success",
        "started_at": "2026-12-22T10:00:00Z",
        "details_url": "https://github.com/owner/thing/actions/runs/7/job/1",
    }
    return Case(checks={"check_runs": [job]}, artifacts={"artifacts": [{"archive_download_url": "https://api/zip"}]})


def ask_quality_gate(answer, world):
    world.patch.setattr(sonar.Sonar, "once", lambda *_a, **_k: give(answer)["projectStatus"])
    return sonar.Sonar("token").gate("analysis")


def ask_retag(facts, _world):
    return retag.decide(release_retag_test.TAG, release_retag_test.NEW, retag.Facts(**facts)).action


def failed_tag():
    test = release_retag_test
    return Case(tag_object=test.OBJECT, tag_commit=test.OLD, runs=[test._failed()], descends=True, release=None)


def ask_apps(evidence, world):
    get, download = release_apps_test.fake(world.tmp)
    get = (lambda _path: give(evidence["commit"])) if evidence["commit"] is not None else get

    def fetch(run_id, name, folder):
        give(evidence["download"])
        download(run_id, name, folder)
        for file in folder.glob(evidence["cut"]):
            file.write_text('{"schema": 1')

    apps._verified("v1.2.3", 7, world.tmp, release_apps_test.TREE, (get, fetch))
    return "passed"


MERGE_COMMIT = f"commits/{release_latest_test.MERGE}"
OTHERS = [
    Gate(
        function=latest.commit_identity,
        ask=lambda answers, _: latest.commit_identity(
            answers[MERGE_COMMIT], release_latest_test.MERGE, release_latest_test.TREE
        ),
        good=lineage,
        parts=[
            (MERGE_COMMIT,),
            *((MERGE_COMMIT, key) for key in ("sha", "parents", "commit")),
            (MERGE_COMMIT, "commit", "tree"),
        ],
        refusal=latest.ChainError,
    ),
    Gate(
        function=batch.admit,
        ask=lambda rows, _: batch.admit(main_batch_test.FIRST, reading(rows), seconds=0)["full"],
        good=lambda: Case(main_batch_test.batch_rows()),
        parts=[
            (f"commits/{main_batch_test.FIRST}/statuses?per_page=100", 0, "state"),
            (f"commits/{main_batch_test.FIRST}/statuses?per_page=100", 0, "creator"),
            (f"commits/{main_batch_test.FIRST}/statuses?per_page=100", 0, "target_url"),
            ("actions/runs/99", "run_attempt"),
            ("actions/runs/99", "event"),
            ("actions/runs/99", "head_sha"),
            ("actions/runs/99", "status"),
            ("pulls/12", "merged"),
            ("pulls/12", "merge_commit_sha"),
        ],
        sources=[
            (f"commits/{main_batch_test.FIRST}/statuses?per_page=100",),
            ("actions/runs/99",),
            ("pulls/12",),
            (f"compare/{main_batch_test.BASE}...{main_batch_test.FINAL}",),
            ("actions/runs/99/attempts/1/jobs?per_page=100",),
        ],
        also={
            "the aggregate's marker was cancelled": (
                ("actions/runs/99/attempts/1/jobs?per_page=100", "jobs", 0, "conclusion"),
                "cancelled",
            )
        },
        refused=lambda full: full is not False,
    ),
    Gate(
        function=merging.Gate.judge,
        ask=ask_sonar,
        good=sonar_answers,
        parts=[
            JUDGED,
            JUDGED[:2],
            ("ratings", "component", "measures"),
            ("ratings", "component", "measures", 0, "value"),
        ],
        sources=[("quality",), ("ratings",)],
        refused=bool,
    ),
    Gate(
        function=merging.Gate.run_coverage,
        ask=ask_coverage,
        good=coverage_answers,
        parts=[
            ("checks", "check_runs"),
            ("checks", "check_runs", 0, "conclusion"),
            ("checks", "check_runs", 0, "status"),
        ],
        sources=[("checks",), ("artifacts",)],
        also={
            "a newer run waits for a runner": (
                ("checks", "check_runs"),
                [*coverage_answers()["checks"]["check_runs"], {"name": "Coverage", "status": "queued"}],
            ),
            "a cancelled run": (("checks", "check_runs", 0, "conclusion"), "cancelled"),
        },
        refusal=merging.UnavailableError,
        refused=bool,
    ),
    Gate(
        function=sonar.Sonar.gate,
        ask=ask_quality_gate,
        good=lambda: {"projectStatus": {"status": "OK"}},
        parts=[("projectStatus",), ("projectStatus", "status")],
        sources=[()],
        refusal=(sonar.GateError, sonar.ToolError),
    ),
    Gate(
        function=retag.decide,
        ask=ask_retag,
        good=failed_tag,
        parts=[("runs",), ("runs", 0, "status"), ("runs", 0, "conclusion"), ("descends",)],
        runs=[],
        also={
            "a newer run succeeded": (
                ("runs",),
                [release_retag_test._failed(), release_retag_test._failed(78, "success")],
            ),
            "a cancelled run": (("runs", 0, "conclusion"), "cancelled"),
            "a draft release": (("release",), {"draft": True}),
            "a release without facts": (("release",), {}),
        },
        refused=lambda action: action == "refuse",
        fine={
            f"descends: {odd}": "typed: `gather` answers with a bool"
            for odd in ("another type", "not a number", "minus one", "a truncated answer")
        },
    ),
    Gate(
        function=apps._verified,
        ask=ask_apps,
        good=lambda: Case(commit=None, download=None, cut="nothing"),
        sources=[],
        also={
            "a commit without a tree": (("commit",), {}),
            "a tree of nothing": (("commit",), {"tree": {"sha": None}}),
            "the download fails": (("download",), apps.NotPromotedError("no artifact")),
            "a truncated manifest": (("cut",), "*.json"),
        },
        refusal=apps.NotPromotedError,
    ),
    Gate(
        function=latest.official_chain,
        ask=lambda answers, _: latest.official_chain(reading(answers), 1729) or "passed",
        good=lineage,
        parts=[
            (CHAIN_RUN, key)
            for key in ("id", "run_attempt", "path", "head_branch", "event", "repository", "head_repository")
        ],
        sources=[(CHAIN_RUN,)],
        refusal=latest.ChainError,
    ),
    Gate(
        function=latest.merged_release_head,
        ask=lambda answers, _: latest.merged_release_head(
            release_latest_test.TAG, release_latest_test.MERGE, reading(answers)
        ),
        good=lineage,
        parts=[("pulls/9", key) for key in ("title", "state", "merged", "merge_commit_sha", "head", "base", "number")],
        sources=[(MERGE_PULLS,), ("pulls/9",)],
        refusal=latest.ChainError,
    ),
]

RED = "a script of a release job: a crash ends it red, and each handler that would catch one refuses (`SWALLOWING`)"
SWALLOWING = {
    "dev_build.py:main": "exit 1: nothing is built or deleted after it",
    "focused_gate.py:coverage_notes": "a note is left out; the measurement itself is judged elsewhere",
    "focused_gate.py:main": "says that nothing was judged and raises again",
    "main_batch.py:admit": "the whole suite runs",
    "main_batch.py:decode": "no batch: the whole suite runs",
    "main_batch.py:intent_remaining": "no time is left to wait: the whole suite runs",
    "merge_gate.py:whole_total": "raises UnavailableError: no verdict, red",
    "pypi_release.py:_console_scripts": "raises ReleaseError",
    "pypi_release.py:verify_promotion": "raises ReleaseError: nothing is uploaded",
    "release_base.py:has_receipt": "no receipt",
    "release_base.py:main": "exit 70: no base",
    "release_candidate.py:focused_base": "raises CandidateError",
    "release_candidate.py:focused_release": "the full inventory is asked for",
    "release_candidate.py:merged_release": "the macOS lane runs in full",
    "release_chain.py:main_gate": "raises ChainError: no candidate stands in for the lane",
    "release_chain.py:rc_release_pr_refusal": "refuses the release PR",
    "release_control.py:gate_command": "the note is not posted; the gate stays held",
    "release_control.py:main": "exit 1",
    "release_control.py:notify_plugins": "a status is not posted, and the line says so",
    "release_control.py:post": "the same note, inside `gate_command`",
    "release_cut.py:environment_gaps": "counts as missing: the cut stays a dry run",
    "release_cut.py:main": "exit 70",
    "release_cut.py:pypi_gap": "counts as missing",
    "release_cut.py:ready": "counts as missing",
    "release_cut.py:ruleset_gaps": "counts as missing",
    "release_feed.py:main": "exit 1: no channel file is written",
    "release_feed.py:named": "this release is left out of the channel file, and the line says so",
    "release_latest.py:main": "exit 1",
    "release_page.py:main": "exit 1: a change was refused, or the page could not be read",
    "release_promote.py:judge": "counts as a missing proof",
    "release_performance.py:main": "exit 1: not measured",
    "release_promote.py:main": "exit 1",
    "release_promote.py:standing": "no promotion was made: every proof is judged again",
    "release_rerun.py:main": "exit 1: no rerun",
    "release_retag.py:main": "exit 1",
    "release_signing_policy.py:release_source": "raises PolicyError: nothing is signed",
    "release_signing_policy.py:tested_base": "raises PolicyError: nothing is signed",
    "release_testflight.py:main": "exit 1",
    "sonar_ratings.py:main": "exit 2: no verdict, red",
}
"""Where a release script catches the crash of an oddly shaped answer, and what follows: never a pass."""
GATES = [replace(gate, crash=RED) for gate in (*BASES, *CANDIDATES, *CHAIN, *CUTS, *PYPI, *OTHERS)]


@pytest.fixture(scope="module", autouse=True)
def one_candidate_module():
    """The scripts load `release_candidate.py` anew for each call; hundreds of cases would compile it each time."""
    with pytest.MonkeyPatch.context() as patch:
        for one in {id(module): module for module in (chain, release_chain_test.chain)}.values():
            patch.setattr(one, "load_candidate_module", cache(one.load_candidate_module))
        patch.setattr(base, "candidate_module", cache(base.candidate_module))
        yield


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_release_gate_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)


def test_no_release_script_swallows_a_crash_unnoticed():
    """A new handler for these errors could turn a crash into a pass: say here what follows it."""
    wide = {"Exception", "BaseException", "TypeError", "AttributeError", "KeyError", "LookupError", "UNREADABLE"}
    found = set()
    for path in sorted((ROOT / "scripts").glob("*.py")):
        if not path.name.startswith(
            ("release_", "pypi_", "main_batch", "merge_gate", "sonar_", "focused_gate", "dev_build")
        ):
            continue
        for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(function, ast.FunctionDef):
                continue
            for one in ast.walk(function):
                if isinstance(one, ast.ExceptHandler):
                    caught = (
                        {name.id for name in ast.walk(one.type) if isinstance(name, ast.Name)} if one.type else wide
                    )
                    if caught & wide:
                        found.add(f"{path.name}:{function.name}")
    assert found == set(SWALLOWING), "say in SWALLOWING what follows the crash; it must never be a pass"
