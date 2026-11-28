"""The signing environments are admitted by policy, not by a click (ADR 0172)."""

from pathlib import Path

import pytest
import yaml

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
        ("publish", {"GITHUB_REF": "refs/heads/feature"}, SHA, "only from main"),
        ("publish", {"GITHUB_REF": "refs/tags/v1.2.3"}, SHA, "only from main"),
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
