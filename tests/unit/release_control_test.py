"""The release hold gate, the release/<stage> status ledger and the stage table (ADR 0172)."""

import json
import os
import shlex
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
COMMIT = "c" * 40
ENV = {"GITHUB_REPOSITORY": "helmut-hoffer-von-ankershoffen/heinzel", "GITHUB_RUN_ID": "123"}


@pytest.fixture
def control(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import release_control

    return release_control


@pytest.fixture
def status(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import release_status

    return release_status


@pytest.mark.parametrize(
    ("hold", "stage", "expected"),
    [
        ("", "tag", False),
        ("all", "tag", True),
        ("sign-swift, ios", "ios", True),
        ("sign-swift ios", "tag", False),
        ("verdict", "verdict", True),
    ],
)
def test_the_gate_holds_exactly_the_named_stages(control, hold, stage, expected):
    assert control.held(stage, hold) is expected


@pytest.mark.parametrize(("hold", "stage"), [("tagx", "tag"), ("", "deploy")])
def test_a_misspelt_hold_or_stage_fails_closed(control, hold, stage):
    with pytest.raises(control.ControlError, match="unknown"):
        control.held(stage, hold)


def test_main_gate_exits_held(control, monkeypatch, capsys):
    monkeypatch.setenv("RELEASE_HOLD", "all")
    assert control.main(["gate", "github"]) == control.HELD
    assert "held" in capsys.readouterr().err
    monkeypatch.setenv("RELEASE_HOLD", "")
    assert control.main(["gate", "github"]) == 0


def test_status_posts_the_stage_context_with_the_notary_id(control, monkeypatch, tmp_path):
    record = tmp_path / "notary.json"
    record.write_text(json.dumps({"id": "5bc7e4c9-80a3-4fb6-bdf6-9c1250bcc053", "status": "In Progress"}))
    calls = []
    text = "v0.9.59" + control.notary_text(str(record))
    control.post_status("sign-swift", "pending", COMMIT, text, env=ENV, run=lambda argv: calls.append(argv) or "")
    (argv,) = calls
    assert argv[:5] == ["gh", "api", "--method", "POST", f"repos/{ENV['GITHUB_REPOSITORY']}/statuses/{COMMIT}"]
    fields = dict(field.split("=", 1) for field in argv[6::2])
    assert fields["context"] == "release/sign-swift"
    assert fields["state"] == "pending"
    assert fields["description"] == "v0.9.59 notary 5bc7e4c9-80a3-4fb6-bdf6-9c1250bcc053 In Progress"
    assert fields["target_url"] == f"https://github.com/{ENV['GITHUB_REPOSITORY']}/actions/runs/123"


@pytest.mark.parametrize(
    ("stage", "state", "commit", "message"),
    [("tag", "done", COMMIT, "unknown"), ("nope", "success", COMMIT, "unknown"), ("tag", "success", "abc", "full SHA")],
)
def test_status_refuses_unknown_input(control, stage, state, commit, message):
    with pytest.raises(control.ControlError, match=message):
        control.post_status(stage, state, commit, "x", env=ENV, run=lambda argv: "")


def test_a_failed_post_is_an_error(control):
    with pytest.raises(control.ControlError, match=r"posting release/tag failed\. It said: no"):
        control.post_status("tag", "success", COMMIT, "x", env=ENV, run=lambda argv: "It said: no")


@pytest.fixture
def acceptance(control, monkeypatch, tmp_path):
    """The step "Record release/acceptance" with a `gh` that fails with the given words, one after the other."""
    calls, pauses, gh = tmp_path / "calls", [], tmp_path / "bin" / "gh"
    gh.parent.mkdir()
    monkeypatch.setenv("PATH", str(gh.parent), prepend=os.pathsep)
    clock = SimpleNamespace(sleep=pauses.append, monotonic=lambda: 0.0)
    monkeypatch.setattr(control.candidate_module(), "time", clock)
    monkeypatch.setattr(control.candidate_module(), "lost", [])
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)

    def record(*failures):
        cases = "".join(f"{n}) echo {shlex.quote(words)} >&2; exit 1;;\n" for n, words in enumerate(failures, 1))
        gh.write_text(f'#!/bin/sh\necho "$*" >> {calls}\ncase $(($(wc -l < {calls}))) in\n{cases}esac\n')
        gh.chmod(0o755)
        text = "acceptance in run 123: success"
        code = control.main(["status", "acceptance", "success", "--commit", COMMIT, "--description", text])
        return code, calls.read_text().splitlines(), pauses

    return record


def test_a_status_that_github_did_not_take_is_posted_again(acceptance, capsys):
    """RC42 on 23 December: accepted, and one failed post made it look like a failure."""
    code, posts, pauses = acceptance("gh: Server Error (HTTP 502)")
    assert (code, pauses) == (0, [5])
    assert len(posts) == 2
    assert posts[0] == posts[1]
    assert f"statuses/{COMMIT} -f state=success -f context=release/acceptance" in posts[0]
    said = capsys.readouterr()
    assert said.out == "ok   release/acceptance success\n"
    assert "asked again in 5 s. It said: gh: Server Error (HTTP 502)" in said.err


def test_a_status_that_is_never_taken_ends_with_what_github_said(acceptance, capsys):
    code, posts, pauses = acceptance(*[f"gh: Bad Gateway, try {number} (HTTP 502)" for number in range(1, 6)])
    assert (code, len(posts), pauses) == (1, 4, [5, 20, 60])
    said = capsys.readouterr().err
    assert "error: posting release/acceptance failed. It said: gh: Bad Gateway, try 4 (HTTP 502)" in said


@pytest.mark.parametrize(
    "words", ["gh: Resource not accessible by integration (HTTP 403)", "gh: No commit found for SHA (HTTP 422)"]
)
def test_a_status_that_github_refuses_is_posted_once(acceptance, capsys, words):
    code, posts, pauses = acceptance(words)
    assert (code, len(posts), pauses) == (1, 1, [])
    assert f"posting release/acceptance failed. It said: {words}" in capsys.readouterr().err


def test_without_gh_the_post_is_an_error_too(control, monkeypatch):
    monkeypatch.setenv("PATH", "/nowhere")
    with pytest.raises(control.ControlError, match=r"failed\. release evidence tool is not installed"):
        control.post_status("tag", "success", COMMIT, "x", env=ENV)


def test_missing_or_broken_record_adds_nothing(control, tmp_path):
    broken = tmp_path / "broken.json"
    broken.write_text("{")
    assert control.notary_text(str(tmp_path / "missing.json")) == ""
    assert control.notary_text(str(broken)) == ""


def test_the_table_takes_the_newest_status_per_stage_and_the_primary_facts(status):
    answers = {
        "git/ref/tags/v0.9.59": {"object": {"sha": "f" * 40, "type": "tag"}},
        f"git/tags/{'f' * 40}": {"object": {"sha": COMMIT}},
        f"commits/{COMMIT}/statuses?per_page=100": [
            {"context": "release/sign-swift", "state": "success", "description": "notary x Accepted"},
            {"context": "release/sign-swift", "state": "pending", "description": "notary x In Progress"},
            {"context": "release/tag", "state": "success", "description": "v0.9.59 create"},
            {"context": "ci/other", "state": "failure"},
        ],
        "releases/tags/v0.9.59": {"draft": False, "assets": [{"name": "artifact-manifest.json"}]},
        "releases/latest": {"tag_name": "v0.9.58"},
    }
    rows = status.gather("0.9.59", answers.get, lambda version: True)
    table = {row.stage: row.state for row in rows}
    assert [row.stage for row in rows][:3] == ["fact:tag", "tag", "sign-swift"]
    assert table["sign-swift"] == "success"
    assert "ci/other" not in table
    assert table["fact:github-release"] == "yes"
    assert table["fact:acceptance-marker"] == "no"
    assert table["fact:latest"] == "no (v0.9.58)"
    assert table["fact:pypi"] == "yes"
    assert "sign-swift" in status.render(rows)


def test_a_forged_status_never_stands_in_for_a_fact(status):
    """A success status for the GitHub stage does not make an unpublished release published."""
    answers = {
        "git/ref/tags/v0.9.59": {"object": {"sha": COMMIT, "type": "commit"}},
        f"commits/{COMMIT}/statuses?per_page=100": [{"context": "release/github", "state": "success"}],
        "releases/tags/v0.9.59": None,
        "releases/latest": {},
    }
    table = {row.stage: row.state for row in status.gather("0.9.59", answers.get, lambda version: False)}
    assert table["github"] == "success"
    assert table["fact:github-release"] == "no"


@pytest.mark.parametrize("version", ["0.9.59", "0.9.59rc1", "0.9.59rc12"])
def test_no_tag_is_one_row(status, version):
    assert [row.stage for row in status.gather(version, lambda path: None, lambda version: False)] == ["fact:tag"]


@pytest.mark.parametrize("version", ["0.9.59rc0", "0.9.59RC1", "0.9.59rc01", "0.9.59rc", "0.9rc1", "0.9.59.dev1"])
def test_the_table_refuses_a_malformed_version(status, version):
    with pytest.raises(ValueError, match=r"X\.Y\.Z or X\.Y\.ZrcN"):
        status.gather(version, lambda path: pytest.fail("read"), lambda version: False)


def test_a_release_candidate_is_controlled_like_a_final(control):
    assert control.plan("hold", "tail", "0.9.59rc1", control.Facts(), current_hold="", text="")


OPS = "owner-login, other-operator"


@pytest.mark.parametrize(
    ("action", "actor", "reason", "bead", "message"),
    [
        ("hold", "stranger", "x", "", "not a release operator"),
        ("hold", "owner-login", "", "", "needs a reason"),
        ("waive", "owner-login", "flaky", "", "needs the bead"),
        ("abort", "owner-login", "", "omr0c", "needs a reason"),
        ("replace-tag", "owner-login", "fix", "Not A Bead", "needs the bead"),
        ("deploy", "owner-login", "x", "omr0c", "unknown action"),
    ],
)
def test_only_an_operator_acts_and_records_why(control, action, actor, reason, bead, message):  # noqa: PLR0913, PLR0917
    with pytest.raises(control.ControlError, match=message):
        control.authorize(action, actor, OPS, reason, bead)


def test_anyone_may_read_the_status_and_operators_may_act(control):
    control.authorize("status", "stranger", "", "", "")
    control.authorize("waive", "other-operator", OPS, "Apple outage", "omr0c")


@pytest.mark.parametrize(
    ("current", "action", "stage", "expected"),
    [
        ("", "hold", "ios", "ios"),
        ("ios", "hold", "tail", "ios,tail"),
        ("ios", "hold", "", "all"),
        ("ios,tail", "resume", "ios", "tail"),
        ("ios,tail", "resume", "", ""),
        ("ios", "abort", "", "all"),
    ],
)
def test_hold_and_resume_edit_release_hold(control, current, action, stage, expected):
    assert control.new_hold(current, action, stage) == expected


FAILED_TAG_RUN = {"id": 9, "status": "completed", "conclusion": "failure", "run_attempt": 1}


def _plan(control, action, stage="", facts=None, hold=""):
    facts = facts or control.Facts(tag_commit=COMMIT, release_tag_run=FAILED_TAG_RUN)
    return control.plan(action, stage, "0.9.59", facts, current_hold=hold, text="by owner")


def test_retry_reruns_the_failed_release_tag_run_or_dispatches_the_stage(control):
    assert _plan(control, "retry", "sign-electron") == [("rerun", 9)]
    assert _plan(control, "retry", "acceptance") == [("dispatch", "release-tail.yml", {"version": "0.9.59"})]
    assert _plan(control, "retry", "ios") == [("dispatch", "release-ios.yml", {"version": "0.9.59"})]


@pytest.mark.parametrize(
    "run",
    [
        {"id": 9, "status": "completed", "conclusion": "failure", "run_attempt": 3},
        {"id": 9, "status": "in_progress", "conclusion": None, "run_attempt": 1},
        {"id": 9, "status": "completed", "conclusion": "success", "run_attempt": 1},
        None,
    ],
)
def test_retry_never_spends_the_last_attempt_or_reruns_a_good_run(control, run):
    with pytest.raises(control.ControlError):
        _plan(control, "retry", "tag", control.Facts(tag_commit=COMMIT, release_tag_run=run))


def test_resume_clears_the_stage_and_retries_it(control):
    assert _plan(control, "resume", "tail", hold="tail,ios") == [
        ("set-hold", "ios"),
        ("status", "hold", "pending", COMMIT, "ios"),  # the live copy a waiting gate reads
        ("dispatch", "release-tail.yml", {"version": "0.9.59"}),
    ]


def test_abort_holds_everything_and_records_it(control):
    assert _plan(control, "abort") == [
        ("set-hold", "all"),
        ("status", "hold", "pending", COMMIT, "all"),
        ("status", "control", "failure", COMMIT, "by owner"),
    ]


@pytest.mark.parametrize("stage", ["sign-swift", "github", "acceptance", "verdict", "tag"])
def test_signing_digests_and_acceptance_are_never_waived(control, stage):
    with pytest.raises(control.ControlError, match="never waived"):
        _plan(control, "waive", stage)


def test_ios_and_a_third_candidate_attempt_are_waivable(control):
    assert _plan(control, "waive", "ios") == [("status", "ios", "success", COMMIT, "by owner")]
    second = {"id": 5, "run_attempt": 2, "conclusion": "failure", "head_sha": "d" * 40}
    facts = control.Facts(candidate_run=second)
    assert _plan(control, "waive", "rerun", facts) == [
        ("rerun", 5),
        ("status", "rerun", "pending", "d" * 40, "by owner"),
    ]
    with pytest.raises(control.ControlError, match="second candidate attempt"):
        _plan(control, "waive", "rerun", control.Facts(candidate_run=second | {"run_attempt": 1}))


def test_replace_tag_dispatches_release_tag_only_on_a_recovery_release_commit(control):
    tip = control.Facts(main_tip="e" * 40, main_message="chore(release): v0.9.59 (#1020)\n")
    assert _plan(control, "replace-tag", facts=tip) == [("dispatch", "release-tag.yml", {"sha": "e" * 40})]
    with pytest.raises(control.ControlError, match="no release commit"):
        _plan(control, "replace-tag", facts=control.Facts(main_tip="e" * 40, main_message="fix: other"))


@pytest.mark.parametrize(
    ("version", "stage"),
    [("0.9", ""), ("0.9.59", "deploy"), *((v, "") for v in ("0.9.59rc0", "0.9.59RC1", "0.9.59rc01", "0.9rc1"))],
)
def test_plan_refuses_bad_input(control, version, stage):
    with pytest.raises(control.ControlError):
        control.plan("retry", stage, version, control.Facts(), current_hold="", text="")


def test_execute_uses_release_token_only_for_the_variable(control, monkeypatch):
    calls = []
    monkeypatch.setattr(control, "gh", lambda args, token="": calls.append((list(args), token)) or "")
    env = {**ENV, "RELEASE_TOKEN": "fixture-release-token"}
    ops = [("set-hold", "all"), ("dispatch", "release-tail.yml", {"version": "0.9.59"}), ("rerun", 9)]
    lines = control.execute(ops, version="0.9.59", env=env)
    assert calls[0] == (
        ["variable", "set", "RELEASE_HOLD", "-R", ENV["GITHUB_REPOSITORY"], "--body", "all"],
        "fixture-release-token",
    )
    assert calls[1][1] == ""
    assert calls[1][0][:2] == ["workflow", "run"]
    assert calls[2] == (
        ["api", "--method", "POST", f"repos/{ENV['GITHUB_REPOSITORY']}/actions/runs/9/rerun-failed-jobs"],
        "",
    )
    assert len(lines) == 3


def test_setting_the_hold_without_its_token_fails(control, monkeypatch):
    monkeypatch.setattr(control, "gh", lambda args, token="": "")
    with pytest.raises(control.ControlError, match="RELEASE_TOKEN"):
        control.execute([("set-hold", "all")], version="0.9.59", env=ENV)


RELEASE = "e" * 40
VERSION = "0.9.59"


def _github(tag=False, runs=(), held=(), tail_runs=(), tip=RELEASE):
    """GitHub reads for read_facts: a merged release commit on main, with or without its tag."""
    answers = {
        "commits?sha=main&per_page=50": [
            {"sha": "1" * 40, "commit": {"message": "fix: later"}},
            {"sha": RELEASE, "commit": {"message": f"chore(release): v{VERSION} (#1010)\n"}},
        ],
        "commits/main": {"sha": tip, "commit": {"message": f"chore(release): v{VERSION} (#1010)"}},
        f"actions/workflows/release-tag.yml/runs?head_sha={RELEASE}&per_page=20": {"workflow_runs": list(runs)},
        f"actions/workflows/ci.yml/runs?branch=release/v{VERSION}&per_page=20": {"workflow_runs": []},
        f"commits/{RELEASE}/statuses?per_page=100": [
            {"context": f"release/{stage}", "state": "pending", "description": "held by RELEASE_HOLD (all)"}
            for stage in held
        ],
        "actions/workflows/release-tail.yml/runs?per_page=30": {"workflow_runs": list(tail_runs)},
        "actions/workflows/release-ios.yml/runs?per_page=30": {"workflow_runs": []},
    }
    if tag:
        answers[f"git/ref/tags/v{VERSION}"] = {"object": {"sha": RELEASE, "type": "commit"}}
    return answers.get


def test_a_held_tag_stage_is_found_without_its_tag_and_resumed(control):
    """Hold tag, the release PR merges, the tag job stops at its gate, resume publishes (consult 2, 3.1)."""
    held_run = {"id": 31, "status": "completed", "conclusion": "failure", "run_attempt": 1, "head_sha": RELEASE}
    facts = control.read_facts(VERSION, _github(runs=[held_run], held=["tag"]))
    assert facts.tag_commit == ""
    assert facts.release_commit == RELEASE
    assert facts.release_tag_run["id"] == 31
    assert facts.held == ("tag",)
    ops = control.plan("resume", "", VERSION, facts, current_hold="tag", text="by owner")
    assert ops == [("set-hold", ""), ("status", "hold", "success", RELEASE, "clear"), ("rerun", 31)]


def test_a_held_tag_without_any_run_is_dispatched_on_the_release_commit(control):
    facts = control.read_facts(VERSION, _github())
    assert control.plan("retry", "tag", VERSION, facts, current_hold="", text="") == [
        ("dispatch", "release-tag.yml", {"sha": RELEASE})
    ]
    moved = control.read_facts(VERSION, _github(tip="2" * 40))
    with pytest.raises(control.ControlError, match="main moved on"):
        control.plan("retry", "tag", VERSION, moved, current_hold="", text="")


def test_abort_cancels_the_running_runs_of_the_version_and_holds_all(control):
    running = {"id": 40, "status": "in_progress", "head_sha": RELEASE}
    tails = [
        {"id": 41, "status": "in_progress", "display_title": f"Release tail v{VERSION}"},
        {"id": 42, "status": "in_progress", "display_title": "Release tail v0.9.58"},
        {"id": 43, "status": "completed", "display_title": f"Release tail v{VERSION}"},
    ]
    facts = control.read_facts(VERSION, _github(tag=True, runs=[running], tail_runs=tails))
    assert facts.active_runs == (40, 41)
    ops = control.plan("abort", "", VERSION, facts, current_hold="", text="abort by owner")
    assert ops == [
        ("set-hold", "all"),
        ("status", "hold", "pending", RELEASE, "all"),
        ("cancel", 40),
        ("cancel", 41),
        ("status", "control", "failure", RELEASE, "abort by owner"),
    ]


def test_execute_cancels_a_run(control, monkeypatch):
    calls = []
    monkeypatch.setattr(control, "gh", lambda args, token="": calls.append(list(args)) or "")
    control.execute([("cancel", 41)], version=VERSION, env=ENV)
    assert calls == [["api", "--method", "POST", f"repos/{ENV['GITHUB_REPOSITORY']}/actions/runs/41/cancel"]]


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def test_an_unheld_gate_passes_and_posts_nothing(control):
    posts = []
    assert control.gate("verdict", env={"RELEASE_HOLD": "ios"}, post=posts.append) == 0
    assert posts == []


def test_a_held_gate_posts_held_and_stops_without_a_wait(control):
    posts = []
    assert control.gate("acceptance", env={"RELEASE_HOLD": "acceptance"}, post=posts.append) == control.HELD
    assert posts == ["held by RELEASE_HOLD (acceptance); resume in Release control"]


@pytest.mark.parametrize("source", ["variable", "mirror"])
def test_the_verdict_gate_waits_for_the_hold_to_clear_keeping_its_run(control, source):
    """A hold at the verdict must not fail the tail: its acceptance receipts are this run's first attempt."""
    clock, reads = Clock(), []

    def api(path):
        reads.append(clock.now)
        cleared = clock.now >= 180
        if path == "actions/variables/RELEASE_HOLD":
            return {"value": "" if cleared else "verdict"} if source == "variable" else None
        state = "success" if cleared else "pending"
        return [{"context": "release/hold", "state": state, "description": "clear" if cleared else "verdict"}]

    code = control.gate(
        "verdict", env={"RELEASE_HOLD": "verdict"}, commit=RELEASE, wait=19800, api=api, clock=clock, sleep=clock.sleep
    )
    assert code == 0
    assert clock.now == 180


def test_a_wait_past_its_budget_holds(control):
    clock = Clock()
    code = control.gate(
        "github",
        env={"RELEASE_HOLD": "all"},
        commit=RELEASE,
        wait=300,
        api=lambda path: {"value": "all"},
        clock=clock,
        sleep=clock.sleep,
    )
    assert code == control.HELD
    assert clock.now == 300


def test_the_live_hold_falls_back_to_the_value_the_job_started_with(control):
    assert control.live_hold(RELEASE, {"RELEASE_HOLD": "ios"}, lambda path: None) == "ios"


def test_the_audit_record_keeps_every_status_and_the_control_runs(status):
    answers = {
        f"commits/{COMMIT}/statuses?per_page=100": [
            {
                "context": "release/sign-swift",
                "state": "success",
                "description": "notary x Accepted",
                "creator": {"login": "github-actions[bot]"},
            },
            {"context": "release/sign-swift", "state": "pending", "description": "notary x In Progress"},
            {"context": "ci/other", "state": "failure"},
        ],
        "actions/workflows/release-control.yml/runs?per_page=100": {
            "workflow_runs": [
                {
                    "id": 7,
                    "display_title": "Release control v0.9.59: hold tag",
                    "conclusion": "success",
                    "actor": {"login": "owner-login"},
                },
                {"id": 8, "display_title": "Release control v0.9.58: status ", "conclusion": "success"},
            ]
        },
    }
    rows = [status.Row("fact:tag", "yes", COMMIT), status.Row("tag", "success")]
    record = status.audit_record("0.9.59", answers.get, rows)
    assert record["commit"] == COMMIT
    assert [item["state"] for item in record["statuses"]] == ["success", "pending"]
    assert record["statuses"][0]["creator"] == "github-actions[bot]"
    assert [run["id"] for run in record["control_runs"]] == [7]
    assert record["control_runs"][0]["actor"] == "owner-login"
    assert record["table"][1] == {"stage": "tag", "state": "success", "detail": "", "url": ""}


WHEEL_URL = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/download/v0.9.59/heinzel-0.9.59-py3-none-any.whl"


def test_core_released_tells_plugins_the_exact_accepted_wheel(control):
    sent, posts = [], []
    line = control.notify_plugins(
        "0.9.59",
        WHEEL_URL,
        "a" * 64,
        env={"RELEASE_TOKEN": "fixture-token"},
        send=lambda body, token: sent.append((body, token)),
        post=lambda state, text: posts.append((state, text)),
    )
    assert sent == [
        (
            {
                "event_type": "core-released",
                "client_payload": {
                    "version": "0.9.59",
                    "tag": "v0.9.59",
                    "wheel_url": WHEEL_URL,
                    "wheel_sha256": "a" * 64,
                },
            },
            "fixture-token",
        )
    ]
    assert posts == [("success", line)]


@pytest.mark.parametrize(
    ("env", "send", "reason"),
    [
        ({}, None, "RELEASE_TOKEN is missing"),
        ({"RELEASE_TOKEN": "t"}, "broken", "dispatch failed"),
    ],
)
def test_a_failed_announcement_is_posted_never_raised(control, env, send, reason):
    def broken(body, token):
        error = "dispatch failed: HTTP 403"
        raise control.ControlError(error)

    posts = []
    line = control.notify_plugins(
        "0.9.59",
        WHEEL_URL,
        "a" * 64,
        env=env,
        send=broken if send else lambda body, token: pytest.fail("sent without a token"),
        post=lambda state, text: posts.append((state, text)),
    )
    assert reason in line
    assert posts == [("failure", line)]


@pytest.mark.parametrize(
    ("version", "url", "digest"),
    [
        ("0.9", WHEEL_URL, "a" * 64),
        ("0.9.59", WHEEL_URL.replace("heinzel/releases", "other/releases"), "a" * 64),
        ("0.9.59", WHEEL_URL.replace("v0.9.59/", "v0.9.58/"), "a" * 64),
        ("0.9.59", WHEEL_URL, "short"),
        # A candidate never becomes the plugins' Core floor: uv would resolve it for stable installs.
        ("0.9.59rc1", WHEEL_URL.replace("v0.9.59/", "v0.9.59rc1/"), "a" * 64),
    ],
)
def test_only_the_releases_own_wheel_is_announced(control, version, url, digest):
    posts = []
    line = control.notify_plugins(
        version,
        url,
        digest,
        env={"RELEASE_TOKEN": "t"},
        send=lambda body, token: pytest.fail("sent"),
        post=lambda *a: posts.append(a),
    )
    assert "not told" in line
    assert posts[0][0] == "failure"
