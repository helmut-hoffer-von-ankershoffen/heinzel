"""Exercise the protected publish admission steps with isolated Git objects and synthetic event metadata."""

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from heinzel.testing import process_hang
from tests._git import TEMPLATE

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
REPO = "helmut-hoffer-von-ankershoffen/heinzel"
TAG = "v1.2.3"
MAIN = "refs/heads/main"
TAG_REF = f"refs/tags/{TAG}"


POLICY = 'python3 -I scripts/release_signing_policy.py publish --reviewed "$GITHUB_SHA" >&2'
RC = "v1.2.3rc1"


def _admit(tmp_path, case, tag=TAG, channels="edge"):
    """Run Publish's source guard and the admission on a fixture repository; the policy is a recording stub."""
    event, ref, workflow, defect = case
    jobs = yaml.safe_load((ROOT / ".github/workflows/publish.yml").read_text())["jobs"]
    promote = jobs["promote"]["steps"]
    guard = next(
        step["run"] for step in promote if step.get("name") == "Bind the exact official core source before tooling"
    )
    step = next(step for step in promote if step.get("id") == "signing-source")
    assert step["run"] == "make desktop-swift-admit-release"
    admission = (ROOT / "apple/scripts/admit-macos-release").read_text()
    assert 'scripts/release_latest.py "$TAG" "$GITHUB_SHA" --signing' in admission
    assert admission.count(POLICY) == 1
    admission = admission.splitlines()[:-1]  # The authenticated candidate verifier has its own API fixtures.
    admission = "\n".join(admission)
    # The signing policy reads GitHub for the base rule; its own tests cover it. Here it records and may refuse.
    stub = 'echo "$GITHUB_SHA" >> "$HOME/policy"; test "$POLICY_ANSWER" = admit'
    admission = admission.replace(POLICY, stub)
    env = {
        "HOME": str(tmp_path),
        "PATH": os.environ["PATH"],
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        **TEMPLATE,
        "GITHUB_REF": ref,
        "GITHUB_REF_TYPE": "branch" if defect == "branch-type" else ref.split("/")[1].removesuffix("s"),
        "GITHUB_EVENT_NAME": event,
        "GITHUB_REF_PROTECTED": "false" if defect == "unprotected" else "true",
        "GITHUB_WORKFLOW_REF": f"{REPO}/.github/workflows/{workflow}.yml@{ref}",
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "POLICY_ANSWER": "refuse" if defect == "policy" else "admit",
        "TAG": tag,
        "RELEASE_CHANNELS": channels,
    }

    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", *args],
            cwd=tmp_path,
            env=env,
            text=True,
            timeout=process_hang(),
        ).strip()

    git("init", "-q")
    git("commit", "--allow-empty", "-qm", "initial")
    base = git("rev-parse", "HEAD")
    version = tag[1:]
    if defect == "version":
        version = "1.2.4"
    (tmp_path / "pyproject.toml").write_text(f'[project]\nname="heinzel"\nversion="{version}"\n')
    (tmp_path / "scripts").mkdir()
    for name in ("pypi_release", "release_stage"):
        shutil.copyfile(ROOT / f"scripts/{name}.py", tmp_path / f"scripts/{name}.py")
    if channels == "beta":  # GitHub has no release of the tag; the reader is the only thing replaced
        (tmp_path / "scripts/release_chain.py").write_text("def get(path):\n    return None\n")
    git("add", ".")
    git("commit", "-qm", "ordinary change" if defect == "title" else f"chore(release): {tag}")
    head = git("rev-parse", "HEAD")
    git("update-ref", "refs/remotes/origin/main", base if defect == "off-main" else head)
    if defect == "lightweight":
        git("tag", tag)
    else:
        git("tag", "-am", tag, tag)
    env["GITHUB_SHA"] = base if defect == "sha" else head
    # The test interpreter supplies the same stdlib-only entry point without provisioning another Python.
    admission = admission.replace(
        "uv run --no-project --frozen --no-build --python 3.15 python", shlex.quote(sys.executable)
    )
    run = subprocess.run(
        ["bash", "-eu", "-o", "pipefail", "-c", guard + "\n" + admission],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=process_hang(),
    )
    output = (tmp_path / "output").read_text() if (tmp_path / "output").exists() else ""
    calls = (tmp_path / "policy").read_text().split() if (tmp_path / "policy").exists() else []
    return run, head, output, calls


@pytest.mark.parametrize(
    ("event", "ref", "workflow", "defect"),
    [
        ("push", MAIN, "release-tag", ""),
        ("workflow_dispatch", MAIN, "release-tag", ""),
        ("push", TAG_REF, "publish", "direct-tag"),
        ("push", MAIN, "publish", "caller"),
        ("pull_request", MAIN, "release-tag", "event"),
        ("workflow_dispatch", TAG_REF, "publish", "event"),
        ("push", "refs/tags/v1.2.4", "publish", "tag"),
        ("push", MAIN, "release-tag", "unprotected"),
        ("push", MAIN, "release-tag", "sha"),
        ("push", MAIN, "release-tag", "off-main"),
        ("push", MAIN, "release-tag", "lightweight"),
        ("push", MAIN, "release-tag", "title"),
        ("push", MAIN, "release-tag", "version"),
    ],
)
def test_signing_admission_requires_the_official_event_and_reviewed_tag(tmp_path, event, ref, workflow, defect):
    run, head, output, calls = _admit(tmp_path, (event, ref, workflow, defect))
    assert calls == []  # a final never reads the tag path's policy here: it is admitted from main
    if defect:
        assert run.returncode != 0
        assert not output
    else:
        assert run.returncode == 0, run.stderr
        assert output.strip() == f"commit={head}"


RC_REF = f"refs/tags/{RC}"


def test_a_candidate_tag_run_is_admitted_by_the_source_check_and_the_signing_policy(tmp_path):
    """A cut candidate runs Publish at its protected tag: no release PR, no candidate run, nothing promoted."""
    run, head, output, calls = _admit(tmp_path, ("push", RC_REF, "publish", ""), tag=RC)
    assert run.returncode == 0, run.stderr
    assert output == f"commit={head}\nstage=candidate\n"  # no candidate_run: Publish builds both apps from the tag
    assert calls == [head]


@pytest.mark.parametrize(
    ("event", "ref", "workflow", "defect"),
    [
        ("push", RC_REF, "publish", "policy"),  # the base rule or the source rule of the stamp refuses
        ("push", RC_REF, "publish", "unprotected"),  # no tag ruleset yet: the owner's settings gate this path
        ("push", RC_REF, "publish", "branch-type"),
        ("push", RC_REF, "publish", "lightweight"),
        ("push", RC_REF, "publish", "title"),
        ("push", RC_REF, "publish", "version"),
        ("push", RC_REF, "publish", "sha"),
        ("workflow_dispatch", RC_REF, "publish", "event"),
        ("push", RC_REF, "release-tag", "caller"),
        ("push", "refs/tags/v1.2.3rc2", "publish", "tag"),
    ],
)
def test_a_candidate_tag_run_that_breaks_any_rule_is_refused(tmp_path, event, ref, workflow, defect):
    run, _, output, _ = _admit(tmp_path, (event, ref, workflow, defect), tag=RC)
    assert run.returncode != 0
    assert not output


def test_a_plain_tag_on_main_is_never_signed_at_its_own_tag_also_with_plain_numbers_switched_on(tmp_path):
    """The one new way in is the stamp of a release branch; a final cut on main stays with Release tag."""
    for channels in ("", "edge", "beta"):
        folder = tmp_path / (channels or "none")
        folder.mkdir()
        run, _, output, calls = _admit(folder, ("push", TAG_REF, "publish", ""), channels=channels)
        assert run.returncode != 0
        assert "signed from main, never at its own tag" in run.stderr
        assert not output
        assert calls == []


def test_core_caller_passes_only_named_signing_inputs():
    caller = yaml.safe_load((ROOT / ".github/workflows/release-tag.yml").read_text())["jobs"]["publish"]
    assert caller["secrets"] == {
        name: "${{ secrets." + name + " }}"
        for name in (
            "CONFIDENTIAL_TERMS",
            "HEINZEL_MAC_CERTIFICATE_B64",
            "HEINZEL_MAC_CERTIFICATE_PASSWORD",
            "HEINZEL_MAC_NOTARY_KEY_B64",
            "HEINZEL_MAC_APP_PROFILE_B64",
            "HEINZEL_MAC_WIDGET_PROFILE_B64",
        )
    }


def _publish_jobs():
    return yaml.safe_load((ROOT / ".github/workflows/publish.yml").read_text())["jobs"]


CANDIDATE_TAG_PUSH = (
    "github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v') && needs.promote.outputs.stage == 'candidate'"
)


def test_a_candidates_tag_run_skips_only_the_release_pr_binding_and_stays_a_pre_release():
    steps = _publish_jobs()["publish"]["steps"]
    latest = next(step for step in steps if step.get("id") == "latest")
    assert f"!({CANDIDATE_TAG_PUSH})" in latest["if"]
    assert "scripts/release_latest.py" in latest["run"]  # every other run still binds its release PR
    release = next(step for step in steps if step.get("name") == "Create the GitHub release")["run"]
    assert "candidate:* | *rc*) latest=(--prerelease --latest=false) ;;" in release  # on create and on publish
    assert _publish_jobs()["promote"]["outputs"]["stage"] == "${{ steps.signing-source.outputs.stage }}"
    assert release.count('"${latest[@]}"') == 2


def _tail_guard(tmp_path, tag, stage):
    guard = next(
        step["run"] for step in _publish_jobs()["tail"]["steps"] if step.get("name") == "Only a candidate's own tag run"
    )
    tmp_path.mkdir()
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "GIT_CONFIG_GLOBAL": os.devnull, "TAG": tag} | TEMPLATE
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=env, check=True, timeout=process_hang())
    subprocess.run(
        ["git", "-c", "user.name=F", "-c", "user.email=f@example.invalid", "commit", "--allow-empty", "-qm", "x"],
        cwd=tmp_path,
        env=env,
        check=True,
        timeout=process_hang(),
    )
    sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=tmp_path, env=env, text=True, timeout=process_hang()
    ).strip()
    env |= {"GITHUB_SHA": sha, "GITHUB_REF": f"refs/tags/{tag}", "STAGE": stage}
    return subprocess.run(["bash", "-eu", "-c", guard], cwd=tmp_path, env=env, check=False, timeout=process_hang())


def test_only_a_candidates_own_tag_run_starts_its_tail_from_publish(tmp_path):
    job = _publish_jobs()["tail"]
    assert job["needs"] == ["promote", "publish"]
    assert CANDIDATE_TAG_PUSH in job["if"]
    assert "needs.publish.result == 'success'" in job["if"]
    assert job["permissions"] == {"contents": "read", "actions": "write", "statuses": "write"}
    runs = "\n".join(step.get("run", "") for step in job["steps"])
    assert 'gh workflow run release-tail.yml -R "$GITHUB_REPOSITORY" --ref main -f version="${TAG#v}"' in runs
    assert "secrets." not in str(job)
    assert _tail_guard(tmp_path / "rc", "v1.2.3rc1", "candidate").returncode == 0
    assert _tail_guard(tmp_path / "plain", "v1.2.3", "candidate").returncode == 0
    for tag, stage in (("v1.2.3", ""), ("v1.2.4", "release"), ("v1.2.3rc1", "")):  # a final keeps Release tag's tail
        assert _tail_guard(tmp_path / f"{tag}-{stage}", tag, stage).returncode != 0, tag
    names = [step.get("name") for step in job["steps"]]  # the shape of the tag is the source check's, which runs first
    assert names.index("Bind the exact official core source before tooling") < names.index(
        "Only a candidate's own tag run"
    )
