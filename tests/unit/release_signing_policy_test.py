"""The signing environments are admitted by policy, not by a click (ADR 0172)."""

import ast
import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from heinzel.testing import scaled

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
REPO = "helmut-hoffer-von-ankershoffen/heinzel"
SHA = "a" * 40
TAG_COMMIT = "b" * 40


@pytest.fixture
def policy(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import release_signing_policy

    return release_signing_policy


def _env(caller="release-tag.yml", **changes):
    env = {
        "GITHUB_REPOSITORY": REPO,
        "RUNNER_ENVIRONMENT": "github-hosted",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_REF_PROTECTED": "true",
        "GITHUB_EVENT_NAME": "push",
        "GITHUB_WORKFLOW_REF": f"{REPO}/.github/workflows/{caller}@refs/heads/main",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_SHA": SHA,
    }
    env.update(changes)
    return env


VM = {
    "RUNNER_ENVIRONMENT": "self-hosted",
    "RUNNER_NAME": "ghr-mini-pro-1-20261211-013917",
    "HEINZEL_VM_RUNNER": "ephemeral-jit",
}


@pytest.mark.parametrize(
    "name", ["ghr-mini-pro-1-20261211-013917", "ghr-mini-1-20261210-073201", "ghr-air-2-20261211-080733"]
)
def test_the_owners_ephemeral_vm_runners_are_admitted(policy, name):
    """Owner rules 2026-12-10/11: signing runs on the VM runners too (the Air included), every other rule unchanged."""
    assert policy.admit(_env(**{**VM, "RUNNER_NAME": name}), "publish", SHA) == SHA
    env = _env("release-ios.yml", GITHUB_EVENT_NAME="workflow_dispatch", **{**VM, "RUNNER_NAME": name})
    assert policy.admit(env, "testflight", TAG_COMMIT) == TAG_COMMIT


@pytest.mark.parametrize("attempt", ["1", "2", "3"])
def test_publish_on_protected_main_is_admitted(policy, attempt):
    assert policy.admit(_env(GITHUB_RUN_ATTEMPT=attempt), "publish", SHA) == SHA


def test_testflight_admits_the_tag_commit_from_release_ios_on_main(policy):
    env = _env("release-ios.yml", GITHUB_EVENT_NAME="workflow_dispatch")
    assert policy.admit(env, "testflight", TAG_COMMIT) == TAG_COMMIT


@pytest.mark.parametrize(
    ("surface", "changes", "reviewed", "reason"),
    [
        ("publish", {"GITHUB_REPOSITORY": "someone/fork"}, SHA, "core repository"),
        ("publish", {"RUNNER_ENVIRONMENT": "self-hosted"}, SHA, "GitHub-hosted"),
        ("publish", {**VM, "RUNNER_NAME": "my-laptop"}, SHA, "GitHub-hosted"),  # another self-hosted runner
        ("publish", {**VM, "RUNNER_NAME": "ghr-mini-pro-1-20261211-0100"}, SHA, "GitHub-hosted"),
        ("publish", {**VM, "RUNNER_NAME": "ghr-laptop-1-20261211-010000"}, SHA, "GitHub-hosted"),  # an unknown host
        ("publish", {**VM, "HEINZEL_VM_RUNNER": ""}, SHA, "GitHub-hosted"),  # no image marker
        ("publish", {**VM, "RUNNER_ENVIRONMENT": ""}, SHA, "GitHub-hosted"),
        ("publish", {**VM, "GITHUB_REPOSITORY": "someone/fork"}, SHA, "core repository"),
        ("publish", {**VM, "GITHUB_EVENT_NAME": "pull_request"}, SHA, "push or a dispatch"),
        ("publish", {**VM, "GITHUB_EVENT_NAME": "pull_request_target"}, SHA, "push or a dispatch"),
        ("publish", {**VM, "GITHUB_REF": "refs/heads/feature"}, SHA, "only from main"),
        ("publish", {**VM, "GITHUB_REF_PROTECTED": "false"}, SHA, "not protected"),
        ("publish", {"GITHUB_REF": "refs/heads/feature"}, SHA, "only from main"),
        ("publish", {"GITHUB_REF": "refs/tags/v1.2.3"}, SHA, "not a tag"),  # a tag ref under main's workflow
        ("publish", {"GITHUB_REF_PROTECTED": "false"}, SHA, "not protected"),
        ("publish", {"GITHUB_EVENT_NAME": "pull_request"}, SHA, "push or a dispatch"),
        ("publish", {"GITHUB_WORKFLOW_REF": f"{REPO}/.github/workflows/publish.yml@refs/heads/main"}, SHA, "called"),
        ("publish", {"GITHUB_WORKFLOW_REF": f"{REPO}/.github/workflows/release-tag.yml@refs/heads/x"}, SHA, "called"),
        ("publish", {"GITHUB_RUN_ATTEMPT": "4"}, SHA, "past the limit"),
        ("publish", {"GITHUB_RUN_ATTEMPT": ""}, SHA, "past the limit"),
        ("publish", {}, TAG_COMMIT, "differs"),
        ("publish", {}, "", "no exact commit"),
        ("testflight", {}, TAG_COMMIT, "release-ios.yml"),
        ("sideload", {}, SHA, "unknown signing surface"),
    ],
)
def test_anything_else_is_refused(policy, surface, changes, reviewed, reason):
    with pytest.raises(policy.PolicyError, match=reason):
        policy.admit(_env(**changes), surface, reviewed)


TAG = "v1.2.3"
PUBLISH = ".github/workflows/publish.yml"
PARENT = "c" * 40


def _tag_env(**changes):
    """The run GitHub starts for the push of release tag v1.2.3: Publish at that tag (ADR 0114)."""
    ref = f"refs/tags/{TAG}"
    run = {"GITHUB_REF": ref, "GITHUB_REF_TYPE": "tag", "GITHUB_WORKFLOW_REF": f"{REPO}/{PUBLISH}@{ref}"}
    return _env(**{**run, **changes})


class Conditions:
    """The release source rule and the base rule of a tag run, recorded."""

    def __init__(self, source_error=None, base_error=None):
        self.source_error, self.base_error = source_error, base_error
        self.calls = []

    def source(self, tag, sha):
        self.calls.append(("source", tag, sha))
        if self.source_error:
            raise self.source_error
        return PARENT

    def base(self, parent):
        self.calls.append(("base", parent))
        if self.base_error:
            raise self.base_error


@pytest.mark.parametrize("runner", [{}, VM])
@pytest.mark.parametrize("attempt", ["1", "3"])
def test_publish_on_the_push_of_a_protected_release_tag_is_admitted_with_both_rules(policy, runner, attempt):
    conditions = Conditions()
    env = _tag_env(GITHUB_RUN_ATTEMPT=attempt, **runner)
    assert policy.admit(env, "publish", SHA, source=conditions.source, base=conditions.base) == SHA
    assert conditions.calls == [("source", TAG, SHA), ("base", PARENT)]  # the base rule judges the stamp's parent


@pytest.mark.parametrize("candidate", ["v1.2.3rc1", "v0.9.100rc12"])
def test_publish_on_the_push_of_a_protected_candidate_tag_is_admitted_with_both_rules(policy, candidate):
    """A candidate cut on release/vX.Y.ZrcN (candidate.yml) signs at its own tag, under the same two rules."""
    conditions = Conditions()
    ref = f"refs/tags/{candidate}"
    env = _tag_env(GITHUB_REF=ref, GITHUB_WORKFLOW_REF=f"{REPO}/{PUBLISH}@{ref}")
    assert policy.admit(env, "publish", SHA, source=conditions.source, base=conditions.base) == SHA
    assert conditions.calls == [("source", candidate, SHA), ("base", PARENT)]


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"GITHUB_REF_PROTECTED": "false"}, "tag is not protected"),  # no ruleset yet: never signed
        ({"GITHUB_EVENT_NAME": "workflow_dispatch"}, "only on the push"),
        ({"GITHUB_WORKFLOW_REF": f"{REPO}/{PUBLISH}@refs/tags/v1.2.3"}, "at that tag"),  # the final's workflow
        ({"GITHUB_WORKFLOW_REF": f"{REPO}/{PUBLISH}@refs/heads/release/v1.2.3rc1"}, "at that tag"),
        ({"GITHUB_REF_TYPE": "branch"}, "not a tag"),
    ],
)
def test_a_candidate_tag_run_that_breaks_any_rule_is_refused_before_a_condition_is_read(policy, changes, reason):
    conditions = Conditions()
    ref = "refs/tags/v1.2.3rc1"
    env = {**_tag_env(GITHUB_REF=ref, GITHUB_WORKFLOW_REF=f"{REPO}/{PUBLISH}@{ref}"), **changes}
    with pytest.raises(policy.PolicyError, match=reason):
        policy.admit(env, "publish", SHA, source=conditions.source, base=conditions.base)
    with pytest.raises(policy.PolicyError, match="only from main"):  # TestFlight never runs at a tag
        policy.admit({**env, "GITHUB_REF_PROTECTED": "true"}, "testflight", SHA, source=conditions.source)
    assert conditions.calls == []


@pytest.mark.parametrize(
    ("surface", "changes", "reviewed", "reason"),
    [
        ("publish", {"GITHUB_REF_PROTECTED": "false"}, SHA, "tag is not protected"),
        ("publish", {"GITHUB_REF_PROTECTED": ""}, SHA, "tag is not protected"),
        ("publish", {"GITHUB_REF_TYPE": "branch"}, SHA, "not a tag"),
        ("publish", {"GITHUB_REF_TYPE": ""}, SHA, "not a tag"),
        ("publish", {"GITHUB_EVENT_NAME": "workflow_dispatch"}, SHA, "only on the push"),  # nobody dispatches a tag
        ("publish", {"GITHUB_EVENT_NAME": "pull_request_target"}, SHA, "only on the push"),
        ("publish", {"GITHUB_EVENT_NAME": "workflow_run"}, SHA, "only on the push"),
        ("publish", {"GITHUB_REPOSITORY": "someone/fork"}, SHA, "core repository"),
        ("publish", {"RUNNER_ENVIRONMENT": "self-hosted"}, SHA, "GitHub-hosted"),
        ("publish", {"GITHUB_RUN_ATTEMPT": "4"}, SHA, "past the limit"),
        ("publish", {}, TAG_COMMIT, "differs"),
        ("publish", {"GITHUB_SHA": "short"}, "short", "no exact commit"),
        # the workflow of the run: only Publish, only at this very tag
        (
            "publish",
            {"GITHUB_WORKFLOW_REF": f"{REPO}/.github/workflows/publish.yml@refs/heads/main"},
            SHA,
            "at that tag",
        ),
        (
            "publish",
            {"GITHUB_WORKFLOW_REF": f"{REPO}/.github/workflows/publish.yml@refs/tags/v1.2.4"},
            SHA,
            "at that tag",
        ),
        ("publish", {"GITHUB_WORKFLOW_REF": f"{REPO}/.github/workflows/pypi.yml@refs/tags/v1.2.3"}, SHA, "at that tag"),
        (
            "publish",
            {"GITHUB_WORKFLOW_REF": f"{REPO}/.github/workflows/release-tag.yml@refs/tags/v1.2.3"},
            SHA,
            "at that tag",
        ),
        (
            "publish",
            {"GITHUB_WORKFLOW_REF": "someone/fork/.github/workflows/publish.yml@refs/tags/v1.2.3"},
            SHA,
            "at that tag",
        ),
        # TestFlight has no tag run
        ("testflight", {}, SHA, "only from main"),
        (
            "testflight",
            {"GITHUB_WORKFLOW_REF": f"{REPO}/.github/workflows/release-ios.yml@refs/tags/v1.2.3"},
            SHA,
            "only from main",
        ),
    ],
)
def test_a_tag_run_that_breaks_any_rule_is_refused_before_a_condition_is_read(
    policy, surface, changes, reviewed, reason
):
    conditions = Conditions()
    env = _tag_env(**changes)
    with pytest.raises(policy.PolicyError, match=reason):
        policy.admit(env, surface, reviewed, source=conditions.source, base=conditions.base)
    assert conditions.calls == []


@pytest.mark.parametrize(
    "ref",
    [
        "refs/tags/v1.2.3rc0",  # a candidate counts from 1
        "refs/tags/v1.2.3rc01",
        "refs/tags/v1.2.3rc",
        "refs/tags/v1.2.3-rc1",
        "refs/tags/v1.2.3rc1-probe",
        "refs/tags/v0.0.0rc0-ruleset-probe",  # the settings note's probe tag never signs
        "refs/heads/release/v1.2.3rc1",
        "refs/tags/v1.2",
        "refs/tags/v01.2.3",
        "refs/tags/v1.2.3-hotfix",
        "refs/tags/v1.2.3/x",
        "refs/tags/v1.2.3\n",
        "refs/tags/nightly-v1.2.3",
        "refs/tags/1.2.3",
        "refs/heads/v1.2.3",
        "refs/heads/release/v1.2.3",  # the release branch itself never signs
        "refs/heads/refs/tags/v1.2.3",
        "refs/pull/7/merge",
        "refs/remotes/origin/main",
        "refs/heads/main2",
        "main",
        "v1.2.3",
        "",
    ],
)
@pytest.mark.parametrize("surface", ["publish", "testflight"])
def test_every_other_ref_shape_is_refused(policy, ref, surface):
    """Even with every other fact of a genuine run for that ref, and both conditions willing."""
    conditions = Conditions()
    for caller in ("publish.yml", "release-tag.yml", "release-ios.yml"):
        env = _tag_env(GITHUB_REF=ref, GITHUB_WORKFLOW_REF=f"{REPO}/.github/workflows/{caller}@{ref}")
        for ref_type in ("tag", "branch"):
            with pytest.raises(policy.PolicyError, match="only from main"):
                policy.admit(
                    {**env, "GITHUB_REF_TYPE": ref_type}, surface, SHA, source=conditions.source, base=conditions.base
                )
    assert conditions.calls == []


def test_a_tag_run_needs_the_release_source_rule_and_then_the_base_rule(policy):
    refused = Conditions(source_error=policy.PolicyError("not a release-branch stamp"))
    env = _tag_env()
    with pytest.raises(policy.PolicyError, match="not a release-branch stamp"):
        policy.admit(env, "publish", SHA, source=refused.source, base=refused.base)
    assert refused.calls == [("source", TAG, SHA)]  # no base is judged for a source that failed
    red = Conditions(base_error=policy.PolicyError("main is red"))
    with pytest.raises(policy.PolicyError, match="main is red"):
        policy.admit(env, "publish", SHA, source=red.source, base=red.base)


def test_main_runs_never_read_the_tag_conditions(policy):
    """Today's releases: the policy on main is what it was, and touches neither the checkout nor GitHub."""
    conditions = Conditions()
    assert policy.admit(_env(), "publish", SHA, source=conditions.source, base=conditions.base) == SHA
    env = _env("release-ios.yml", GITHUB_EVENT_NAME="workflow_dispatch")
    assert policy.admit(env, "testflight", TAG_COMMIT, source=conditions.source, base=conditions.base) == TAG_COMMIT
    assert conditions.calls == []


def test_the_tag_shape_is_the_one_of_the_release_source_check(policy):
    """The full shape of the source check, finals and candidates: a cut candidate signs at its own tag (Core C3)."""
    tag = policy.script("pypi_release").TAG.pattern
    source = tag.replace("(?:rc(", "(?:rc").replace("*))?", "*)?").replace("(", "(?:").replace("(?:?:", "(?:")
    source = source.replace("[0-9]", r"\d")
    assert policy.TAG_REF.pattern == f"refs/tags/({source})"
    assert policy.TAG_REF.fullmatch("refs/tags/v1.2.3rc1")[1] == "v1.2.3rc1"
    assert policy.TAG_REF.fullmatch("refs/tags/v1.2.3")[1] == "v1.2.3"
    assert policy.TAG_REF.flags & re.ASCII  # so that \d is 0 to 9 only, as [0-9] in the source check
    assert not policy.TAG_REF.fullmatch("refs/tags/v1.2.\u0663")  # an Arabic-Indic digit is no version number


# ---------------------------------------------------------------- the default conditions: the checkout and GitHub


def _git(root, *args):
    return subprocess.run(
        ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        timeout=scaled(15),
    ).stdout.strip()


PROJECT = '[project]\nname = "heinzel"\nversion = "{}"\n'


@pytest.fixture
def stamp(tmp_path, policy, monkeypatch):
    """A checkout at tag v1.2.3: one stamp commit on release/v1.2.3 whose parent is main's head."""
    _git(tmp_path, "init", "-q", "--initial-branch=main")
    (tmp_path / "pyproject.toml").write_text(PROJECT.format("1.2.2"))
    (tmp_path / "code.py").write_text("code = 1\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "feat: reviewed code (#11)")
    _git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    parent = _git(tmp_path, "rev-parse", "HEAD")
    monkeypatch.setattr(policy.script("pypi_release"), "FLOOR", parent)  # this main's oldest admissible base
    (tmp_path / "pyproject.toml").write_text(PROJECT.format("1.2.3"))
    _git(tmp_path, "commit", "-qam", f"chore(release): {TAG}")
    _git(tmp_path, "tag", "-am", TAG, TAG)
    _git(tmp_path, "update-ref", f"refs/remotes/origin/release/{TAG}", "HEAD")
    _git(tmp_path, "switch", "-q", "--detach", TAG)
    return tmp_path, parent, _git(tmp_path, "rev-parse", "HEAD")


def test_the_release_source_condition_returns_the_stamps_parent(policy, stamp):
    root, parent, head = stamp
    assert policy.release_source(TAG, head, root) == parent


def test_the_release_source_condition_refuses_another_commit_a_release_on_main_and_a_changed_stamp(policy, stamp):
    root, parent, head = stamp
    with pytest.raises(policy.PolicyError, match="differs from this run's commit"):
        policy.release_source(TAG, parent, root)
    _git(root, "update-ref", "refs/remotes/origin/main", head)  # the release commit is on main: Release tag signs it
    with pytest.raises(policy.PolicyError, match="only a release-branch stamp"):
        policy.release_source(TAG, head, root)
    _git(root, "update-ref", "refs/remotes/origin/main", parent)
    _git(root, "update-ref", "-d", f"refs/remotes/origin/release/{TAG}")
    with pytest.raises(policy.PolicyError, match="does not point at the tagged commit"):
        policy.release_source(TAG, head, root)
    _git(root, "update-ref", f"refs/remotes/origin/release/{TAG}", head)
    _git(root, "tag", "-d", TAG)
    _git(root, "tag", TAG)  # a lightweight tag never names a stamp
    with pytest.raises(policy.PolicyError, match="annotated"):
        policy.release_source(TAG, head, root)


def test_a_stamp_that_changes_code_is_refused(policy, stamp):
    root, parent, _ = stamp
    _git(root, "tag", "-d", TAG)
    _git(root, "switch", "-q", "--detach", parent)
    (root / "pyproject.toml").write_text(PROJECT.format("1.2.3"))
    (root / "code.py").write_text("code = 2\n")
    _git(root, "commit", "-qam", f"chore(release): {TAG}")
    _git(root, "tag", "-am", TAG, TAG)
    _git(root, "update-ref", f"refs/remotes/origin/release/{TAG}", "HEAD")
    head = _git(root, "rev-parse", "HEAD")
    with pytest.raises(policy.PolicyError, match="not a release file"):
        policy.release_source(TAG, head, root)


class Main:
    """A fake main of first-parent commits 1..n with their CI runs, as GitHub's API answers."""

    def __init__(self, rules, n, push=(), macos=(), red=()):
        self.rules, self.shas = rules, [f"{i:040x}" for i in range(1, n + 1)]
        self.push, self.macos, self.red = set(push), set(macos), set(red)  # red: a macOS lane that failed its retry
        self.head, self.moved = self.shas[-1], None
        self.extra = {}  # further runs by commit

    def rows(self, index):
        sha, rows = self.shas[index - 1], []
        common = {
            "head_sha": sha,
            "head_branch": "main",
            "path": self.rules.WORKFLOW,
            "head_repository": {"full_name": REPO},
            "status": "completed",
        }
        if index in self.push:
            run = {"id": index * 10, "event": "push", "display_title": "CI", "run_attempt": 1, "conclusion": "success"}
            rows.append(common | run)
        if index in self.macos | self.red:
            red = index in self.red
            run = {"id": index * 10 + 1, "event": "workflow_dispatch", "run_attempt": 2 if red else 1}
            run |= {"display_title": f"{self.rules.MACOS_TITLE}{sha}", "conclusion": "failure" if red else "success"}
            rows.append(common | run)
        rows += [common | run for run in self.extra.get(index, ())]
        return rows

    def read(self, path):
        if path == "branches/main":
            head, self.head = self.head, self.moved or self.head
            return {"commit": {"sha": head}}
        for index, sha in enumerate(self.shas, 1):
            if path == f"commits/{sha}":
                parents = [{"sha": self.shas[index - 2]}] if index > 1 else []
                return {"sha": sha, "commit": {"tree": {"sha": f"{index + 1000:040x}"}}, "parents": parents}
            if path.startswith(f"actions/workflows/ci.yml/runs?head_sha={sha}"):
                rows = self.rows(index)
                return {"total_count": len(rows), "workflow_runs": rows}
        if "/attempts/" in path:
            return {"total_count": 1, "jobs": [{"id": 1, "name": "CI OK", "conclusion": "success"}]}
        if path.endswith("/pulls"):
            return []  # no merged pull request is found: no commit has a receipt
        if path.startswith("contents/"):
            return {"message": "Not Found"}
        raise AssertionError(path)


@pytest.fixture
def rules(policy):
    return policy.script("release_base")


def _check(policy, rules, main, index):
    policy.check_base(rules, main.read, lambda _: b"", main.shas[index - 1])


def test_the_base_condition_admits_a_parent_with_its_own_passed_runs_while_main_moves_on(policy, rules):
    _check(policy, rules, Main(rules, 4, push={2}, macos={2}), 2)  # commits 3 and 4 merged since the cut
    _check(policy, rules, Main(rules, 2, push={2}, macos={2}), 2)  # the parent is main's head


def test_the_base_condition_refuses_an_untested_parent(policy, rules):
    no_run = Main(rules, 3, push={1}, macos={1})  # 2 has no run and no receipt
    with pytest.raises(policy.PolicyError, match="is not tested"):
        _check(policy, rules, no_run, 2)
    later_pass = Main(rules, 3, push={3}, macos={3})  # a pass on a descendant tests another tree
    with pytest.raises(policy.PolicyError, match="is not tested"):
        _check(policy, rules, later_pass, 2)


def test_the_base_condition_refuses_a_parent_main_is_known_red_at(policy, rules):
    covering = Main(rules, 3, push={2}, red={3})  # the lane on the first descendant covers it
    with pytest.raises(rules.BaseError, match="main is red"):
        _check(policy, rules, covering, 2)
    ancestor = Main(rules, 3, push={2}, red={1})  # red on an ancestor, never passed since
    with pytest.raises(rules.BaseError, match="main is red"):
        _check(policy, rules, ancestor, 2)


def test_a_wait_a_red_main_and_a_tool_error_of_the_base_rule_all_refuse(policy, rules, monkeypatch):
    monkeypatch.setattr(rules, "candidate_module", lambda: type("Reader", (), {"command": None}))
    monkeypatch.setattr(policy, "script", lambda _: rules)
    for error in (rules.Wait("retry due"), rules.BaseError("main is red"), rules.ToolError("cut off"), KeyError("x")):

        def refuse(*_, error=error):
            raise error

        monkeypatch.setattr(policy, "check_base", refuse)
        time = Time()
        monkeypatch.setattr(policy, "time", SimpleNamespace(monotonic=time.clock, sleep=time.sleep))
        with pytest.raises(policy.PolicyError, match="does not admit ccccccccc"):
            policy.tested_base(PARENT)
        assert bool(time.now) is isinstance(error, rules.Wait)  # only an undecided base takes time
    monkeypatch.setattr(policy, "check_base", lambda *_: None)
    policy.tested_base(PARENT)


class Time:
    """A clock that only sleeping moves; each sleep calls `then` with the seconds gone by."""

    def __init__(self, then=lambda _: None):
        self.now, self.then = 0.0, then

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        self.then(self.now)


@pytest.fixture
def flaky(rules, monkeypatch):
    """rc31: the base is tested by its pull request's receipt; then main's own push run fails its first attempt."""
    monkeypatch.setattr(rules, "blob_digests", lambda *_: {})
    monkeypatch.setattr(rules, "has_receipt", lambda *_: True)
    main = Main(rules, 3, push={1}, macos={2})
    failed = {"id": 25, "event": "push", "display_title": "CI", "run_attempt": 1, "conclusion": "failure"}
    main.extra = {2: [failed]}
    return main, failed


def _wait(policy, rules, main, time):
    policy.decided_base(rules, lambda: _check(policy, rules, main, 2), clock=time.clock, sleep=time.sleep)


def test_signing_waits_for_the_retry_of_a_failed_first_attempt(policy, rules, flaky):
    main, failed = flaky

    def github(now):
        failed.update({120: {"run_attempt": 2, "status": "in_progress", "conclusion": None}}.get(now, {}))
        failed.update({600: {"status": "completed", "conclusion": "success"}}.get(now, {}))

    time = Time(github)
    _wait(policy, rules, main, time)
    assert time.now == 600


def test_signing_waits_for_a_newer_green_run_on_the_base(policy, rules, flaky):
    main, _ = flaky
    newer = {"id": 26, "event": "push", "display_title": "CI", "run_attempt": 1, "conclusion": "success"}
    time = Time(lambda now: main.extra[2].append(newer) if now == 300 else None)
    _wait(policy, rules, main, time)
    assert time.now == 300


def test_signing_refuses_a_main_that_is_really_red_at_once_or_when_the_retry_fails(policy, rules, flaky):
    main, failed = flaky
    time = Time(lambda now: failed.update(run_attempt=2) if now == 180 else None)
    with pytest.raises(rules.BaseError, match="main is red"):
        _wait(policy, rules, main, time)
    assert time.now == 180
    known = Time()
    with pytest.raises(rules.BaseError, match="main is red"):
        _wait(policy, rules, main, known)
    assert known.now == 0


def test_signing_refuses_when_nothing_decides_in_time_and_a_green_descendant_is_no_retry(policy, rules, flaky):
    main, _ = flaky
    main.push.add(3)  # another tree passed: that does not decide the base's own failure
    time = Time()
    with pytest.raises(rules.Wait, match="waiting for its retry"):
        _wait(policy, rules, main, time)
    assert time.now == policy.BASE_WAIT


@pytest.mark.parametrize("conclusion", ["cancelled", "skipped", "stale"])
def test_signing_refuses_when_the_retry_ends_without_a_result(policy, rules, flaky, conclusion):
    main, failed = flaky
    main.push.add(3)
    time = Time(lambda now: failed.update(run_attempt=2, conclusion=conclusion) if now == 120 else None)
    with pytest.raises(rules.BaseError, match="main is red"):
        _wait(policy, rules, main, time)
    assert time.now == 120


@pytest.mark.parametrize("passes", [False, True])
def test_signing_does_not_forget_a_red_run_that_is_deleted(policy, rules, flaky, monkeypatch, passes):
    """Through `tested_base`, as the job runs it: only a pass on the base itself ends the wait well."""
    main, _ = flaky
    main.push.add(3)
    newer = {"id": 26, "event": "push", "display_title": "CI", "run_attempt": 1, "conclusion": "success"}

    def github(now):
        if now == 120:
            main.extra[2].clear()
        if now == 300 and passes:
            main.extra[2].append(newer)

    def command(argv):
        return json.dumps(main.read(argv[-1].partition(f"repos/{REPO}/")[2]))

    time = Time(github)
    monkeypatch.setattr(policy, "time", SimpleNamespace(monotonic=time.clock, sleep=time.sleep))
    reader = rules.candidate_module()
    monkeypatch.setattr(reader, "command", command)
    monkeypatch.setattr(rules, "candidate_module", lambda: reader)
    if passes:
        policy.tested_base(main.shas[1])
        assert time.now == 300
    else:
        with pytest.raises(policy.PolicyError, match="waiting for its retry"):
            policy.tested_base(main.shas[1])
        assert time.now == policy.BASE_WAIT


def test_a_main_that_moved_is_read_again(policy, rules):
    main = Main(rules, 3, push={2}, macos={2})
    main.moved = "e" * 40
    time = Time(lambda _: setattr(main, "head", main.shas[-1]) or setattr(main, "moved", None))
    _wait(policy, rules, main, time)
    assert time.now == policy.BASE_POLL


def test_every_signing_job_has_the_wait_on_top_of_its_notarization(policy):
    jobs = yaml.safe_load((ROOT / ".github/workflows/publish.yml").read_text(encoding="utf-8"))["jobs"]
    signing = [job for job in jobs.values() if "release_signing_policy.py publish" in str(job)]
    assert len(signing) == 4
    for job in signing:
        budgets = [int(found) for found in re.findall(r"_NOTARY_BUDGET': '(\d+)'", str(job))]
        assert budgets
        assert job["timeout-minutes"] * 60 >= max(budgets) + policy.BASE_WAIT + 10 * 60


def test_the_base_condition_refuses_a_parent_outside_main_and_a_main_that_moved(policy, rules):
    main = Main(rules, 3, push={2}, macos={2})
    with pytest.raises(policy.PolicyError, match="not among main's last"):
        policy.check_base(rules, main.read, lambda _: b"", "f" * 40)
    moving = Main(rules, 3, push={2}, macos={2})
    moving.moved = "e" * 40
    with pytest.raises(policy.PolicyError, match="main moved"):
        _check(policy, rules, moving, 2)


def test_the_base_condition_fails_closed_when_github_cannot_be_read(policy, monkeypatch):
    monkeypatch.setenv("PATH", "")  # no gh: the evidence cannot be read
    with pytest.raises(policy.PolicyError, match="does not admit ccccccccc"):
        policy.tested_base(PARENT)


def test_the_cli_refuses_a_tag_run_whose_checkout_is_not_the_tag(policy, monkeypatch, capsys):
    for key, value in _tag_env().items():
        monkeypatch.setenv(key, value)
    assert policy.main(["publish", "--reviewed", SHA]) == 1  # this checkout is no release tag v1.2.3
    assert "error: signing policy:" in capsys.readouterr().err


# The signing jobs run the policy with the runner's own python3 before any tooling: macOS ships Python 3.9.
RUNNER_PYTHON = (3, 9)
TAG_PATH_SCRIPTS = ("release_signing_policy", "pypi_release", "release_base", "release_candidate")


@pytest.mark.parametrize("name", TAG_PATH_SCRIPTS)
def test_every_script_of_the_tag_path_loads_on_the_runners_oldest_python(name):
    tree = ast.parse((ROOT / "scripts" / f"{name}.py").read_text(encoding="utf-8"), feature_version=RUNNER_PYTHON)
    for node in tree.body:  # Python 3.9 has no tomllib: no import of it at load time, outside a try
        names = [alias.name for alias in node.names] if isinstance(node, (ast.Import, ast.ImportFrom)) else []
        assert "tomllib" not in [*names, getattr(node, "module", None)], name
    for node in ast.walk(tree):  # dataclass(slots=..., kw_only=...) is Python 3.10
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "dataclass":
            assert not {keyword.arg for keyword in node.keywords} & {"slots", "kw_only"}, (name, node.lineno)


OLD_PYTHON_PROBE = """
import json, os, sys
sys.path.insert(0, sys.argv[1])
import release_signing_policy as policy
rules = policy.script("release_base")
shas = ["%040x" % index for index in (1, 2)]
def read(path):
    if path == "branches/main":
        return {"commit": {"sha": shas[1]}}
    for index, sha in enumerate(shas):
        if path == "commits/" + sha:
            parents = [{"sha": parent} for parent in shas[:index]]
            return {"sha": sha, "commit": {"tree": {"sha": "%040x" % (index + 9)}}, "parents": parents}
        if path.startswith("actions/workflows/ci.yml/runs?head_sha=" + sha):
            run = {"head_sha": sha, "head_branch": "main", "path": rules.WORKFLOW, "status": "completed",
                   "head_repository": {"full_name": policy.REPOSITORY}, "run_attempt": 1, "conclusion": "success"}
            rows = [dict(run, id=1, event="push", display_title="CI"),
                    dict(run, id=2, event="workflow_dispatch", display_title=rules.MACOS_TITLE + sha)] if index else []
            return {"total_count": len(rows), "workflow_runs": rows}
    if "/attempts/" in path:
        return {"total_count": 1, "jobs": [{"id": 1, "name": "CI OK", "conclusion": "success"}]}
    if path.endswith("/pulls"):
        return []
    return {"message": "Not Found"}
policy.check_base(rules, read, lambda _: b"", shas[1])
try:
    policy.check_base(rules, read, lambda _: b"", shas[0])
except policy.PolicyError as error:
    print("untested:", error)
os.environ["PATH"] = ""
try:
    policy.tested_base("c" * 40)
except policy.PolicyError as error:
    print("unreadable:", error)
moment = rules.candidate_module().moment
print("utc:", moment("2026-12-14T01:02:03Z") == moment("2026-12-14T01:02:03+00:00"))
print("python", sys.version_info[:2])
"""


def _old_python():
    """A python3 older than 3.11 on this machine (macOS: /usr/bin/python3), or None."""
    for candidate in ("/usr/bin/python3", "python3.9", "python3.10"):
        path = shutil.which(candidate)
        if path:
            probe = subprocess.run(
                [path, "-I", "-c", "import sys; print(sys.version_info < (3, 11))"],
                check=False,
                capture_output=True,
                text=True,
                timeout=scaled(30),
            )
            if probe.stdout.strip() == "True":
                return path
    return None


def test_the_base_condition_runs_under_an_old_runner_python():
    python = _old_python()
    if python is None:
        pytest.skip("no python3 older than 3.11 here; the static test above covers the load")
    run = subprocess.run(
        [python, "-I", "-c", OLD_PYTHON_PROBE, str(ROOT / "scripts")],
        check=False,
        capture_output=True,
        text=True,
        timeout=scaled(60),
    )
    assert run.returncode == 0, run.stderr
    assert "untested: the tree of the base" in run.stdout
    assert "unreadable: the base rule does not admit ccccccccc" in run.stdout
    assert "utc: True" in run.stdout  # GitHub's "Z" timestamps, which the receipt reader compares


def test_a_checkout_that_cannot_be_read_refuses_instead_of_crashing(policy, tmp_path):
    with pytest.raises(policy.PolicyError):
        policy.release_source(TAG, SHA, tmp_path)  # no git repository at all


def test_attempt_limit_matches_the_candidate_publisher(policy):
    import release_candidate

    assert policy.MAX_ATTEMPTS == getattr(release_candidate, "MAX_ATTEMPTS", 3) == 3


def test_main_reports_refusal(policy, monkeypatch, capsys):
    for key, value in _env(GITHUB_REF="refs/heads/feature").items():
        monkeypatch.setenv(key, value)
    assert policy.main(["publish", "--reviewed", SHA]) == 1
    assert "only from main" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("workflow", "job", "surface"),
    [
        ("publish.yml", "swift-developer-id", "publish"),
        ("publish.yml", "electron-developer-id", "publish"),
        ("publish.yml", "swift-notary-resume", "publish"),
        ("publish.yml", "electron-notary-resume", "publish"),
        ("release-ios.yml", "testflight", "testflight"),
    ],
)
def test_every_job_in_a_signing_environment_checks_the_policy_before_its_secrets(workflow, job, surface):
    steps = yaml.safe_load((ROOT / ".github/workflows" / workflow).read_text())["jobs"][job]["steps"]
    runs = [str(step.get("run", "")) for step in steps]
    first_policy = next(index for index, text in enumerate(runs) if f"release_signing_policy.py {surface}" in text)
    first_secret = next(index for index, step in enumerate(steps) if "secrets." in str(step.get("env", "")))
    assert first_policy < first_secret


def _runner_guard(script: str) -> str:
    """The runner guard of an Apple signing wrapper: the VM name pattern and its two `[[ ... ]] || exit 1` checks."""
    text = (ROOT / "apple/scripts" / script).read_text(encoding="utf-8")
    start = text.index("vm_runner=")
    return text[start : text.index("\n", text.index("RUNNER_NAME", start)) + 1]


HOSTED = {"GITHUB_ACTIONS": "true", "RUNNER_TEMP": "runner-temp", "RUNNER_ENVIRONMENT": "github-hosted"}


@pytest.mark.parametrize("script", ["package-macos-release", "testflight-release"])
@pytest.mark.parametrize(
    ("env", "admitted"),
    [
        (HOSTED, True),
        ({**HOSTED, **VM}, True),
        ({**HOSTED, "RUNNER_ENVIRONMENT": "self-hosted"}, False),
        ({**HOSTED, **VM, "RUNNER_NAME": "my-laptop"}, False),
        ({**HOSTED, **VM, "RUNNER_NAME": "ghr-air-1-20261211-080439"}, True),  # owner rule 12-11: the Air too
        ({**HOSTED, **VM, "RUNNER_NAME": "ghr-laptop-1-20261211-080439"}, False),
        ({**HOSTED, **VM, "HEINZEL_VM_RUNNER": ""}, False),
        ({**HOSTED, "RUNNER_TEMP": ""}, False),
        ({**HOSTED, "GITHUB_ACTIONS": ""}, False),
    ],
)
def test_the_signing_wrappers_admit_the_same_runners_as_the_policy(script, env, admitted, policy):
    guard = _runner_guard(script)
    # /bin/bash: macOS ships 3.2, where set -e ignores a failed [[ ]]; the guard must refuse there too
    result = subprocess.run(["/bin/bash", "-c", f"set -eu\n{guard}"], env=env, check=False, timeout=scaled(30))
    assert (result.returncode == 0) is admitted
    if env["GITHUB_ACTIONS"] and env["RUNNER_TEMP"]:  # the runner part agrees with the Python policy
        assert policy.trusted_runner(env) is admitted
