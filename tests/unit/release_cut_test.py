"""The release-branch cut of a candidate (ADR 0114): base, version, stamp, Publish's check, and the push switch."""

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from heinzel.testing import scaled

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("release_cut", ROOT / "scripts/release_cut.py")
assert SPEC
assert SPEC.loader
cut = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = cut
SPEC.loader.exec_module(cut)
WORKFLOW = ROOT / ".github/workflows/candidate.yml"
FLOOR = cut.script("pypi_release").FLOOR
SECTION = (
    "\n## [{v}](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/tag/v{v}) - 2026-12-20 12:00 UTC\n"
    "\n\n### ✨ Features\n\n- **release:** Cut a candidate on its branch ([abc1234](https://example.invalid/c))\n"
)


# ------------------------------------------------------------------------------------------------ the version
@pytest.mark.parametrize(
    ("tags", "current", "expected"),
    [
        ([], "0.0.0", "0.0.1rc1"),
        (["v0.9.98", "v0.9.99rc15", "v0.9.99rc16"], "0.9.99rc16", "0.9.99rc17"),
        (["v0.9.98", "v0.9.99rc9", "v0.9.99rc10"], "0.9.99rc9", "0.9.99rc11"),  # numeric, never by text
        (["v0.9.98", "v0.9.99rc3", "v0.9.99"], "0.9.99", "0.9.100rc1"),  # a final ends its candidates
        (["v0.9.98", "edge-v0.9.99.dev4", "v0.9.99rc1-probe", "v0.9.99rc1"], "0.9.99rc1", "0.9.99rc2"),
    ],
)
def test_the_next_candidate_counts_from_the_release_tags(tags, current, expected):
    assert cut.next_version(tags, current) == expected


def test_a_base_at_or_past_the_next_candidate_is_refused():
    with pytest.raises(cut.CutError, match="not above it"):
        cut.next_version(["v0.9.98", "v0.9.99rc2"], "0.9.99rc3")
    with pytest.raises(cut.CutError, match="not above it"):
        cut.next_version(["v0.9.98", "v0.9.99rc2"], "0.9.99")


# ------------------------------------------------------------------------------------------------ a Core-shaped repo
RELEASE_FILES = (
    *cut.STAMPED,
    cut.CHANGELOG,
    "copier.yml",
    "src/heinzel/heads/_release_source.py",
    "scripts/pypi_release.py",
)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """main with Core's real release files at 0.9.99rc16 and one reviewed change after the floor."""
    git_path = shutil.which("git")
    assert git_path

    def git(*args):
        return subprocess.run(
            [git_path, *args], cwd=tmp_path, check=True, capture_output=True, text=True, timeout=scaled(15)
        ).stdout.strip()

    git("init", "--initial-branch=main")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    git("config", "tag.gpgSign", "false")
    git("config", "commit.gpgSign", "false")
    rule = cut.script("release_source")
    for name in RELEASE_FILES:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        data = (ROOT / name).read_bytes()
        now = rule.project_version((ROOT / "pyproject.toml").read_bytes())
        if name in cut.STAMPED and now != "0.9.99rc16":  # pin the fixture's version, whatever main says today
            data = data.replace(f'"{now}"'.encode(), b'"0.9.99rc16"')
        (tmp_path / name).write_bytes(data)
    git("add", ".")
    git("commit", "-m", "chore(release): v0.9.99rc16 (#1401)")
    git("tag", "-a", "v0.9.99rc16", "-m", "v0.9.99rc16")
    floor = git("rev-parse", "HEAD")
    monkeypatch.setattr(cut.script("pypi_release"), "FLOOR", floor)
    checker = tmp_path / "scripts/pypi_release.py"  # Publish's own copy at the tag names this main's floor too
    checker.write_text(checker.read_text(encoding="utf-8").replace(FLOOR, floor))
    (tmp_path / "feature.py").write_text("code = 1\n")
    git("add", ".")
    git("commit", "-m", "feat(web): a reviewed change (#1402)")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    return tmp_path, git


def stamp_and_tag(root, git, version="0.9.99rc17", generated=None):
    base = git("rev-parse", "HEAD")
    text = cut.section(generated or SECTION.format(v=version), version, f"Release candidate {version}.")
    written = cut.stamp(root, version, text)
    git("commit", "--all", "-m", f"chore(release): v{version}")
    git("tag", "-a", f"v{version}", "-m", f"v{version}")
    git("update-ref", f"refs/remotes/origin/release/v{version}", "HEAD")
    return base, written


def test_a_stamp_on_the_base_passes_the_publish_release_source_check(repo):
    root, git = repo
    base, written = stamp_and_tag(root, git)
    assert written == [*cut.STAMPED, cut.CHANGELOG]
    assert cut.verify(root, "v0.9.99rc17", base) == git("rev-parse", "HEAD")
    assert git("diff", "--name-only", base, "HEAD").split() == sorted(written)  # copier.yml keeps the last final
    changelog = (root / cut.CHANGELOG).read_text(encoding="utf-8")
    assert changelog.index("## [0.9.99rc17]") < changelog.index("## [0.9.99rc16]")
    assert "\n\nRelease candidate 0.9.99rc17.\n\n### ✨ Features\n" in changelog
    done = subprocess.run(
        [sys.executable, "-I", "scripts/pypi_release.py", "checkout", "v0.9.99rc17"],  # as Publish runs it, in the tag
        cwd=root,
        capture_output=True,
        text=True,
        timeout=scaled(30),
        check=False,
    )
    assert done.returncode == 0, done.stderr  # Publish's own command, from the tagged tree, admits the stamp
    assert done.stdout.strip() == f"commit={git('rev-parse', 'HEAD')}"


def test_a_stamp_that_changes_code_is_refused(repo):
    root, git = repo
    base = git("rev-parse", "HEAD")
    cut.stamp(root, "0.9.99rc17", cut.section(SECTION.format(v="0.9.99rc17"), "0.9.99rc17", "Candidate."))
    (root / "feature.py").write_text("code = 2\n")
    git("commit", "--all", "-m", "chore(release): v0.9.99rc17")
    git("tag", "-a", "v0.9.99rc17", "-m", "v0.9.99rc17")
    git("update-ref", "refs/remotes/origin/release/v0.9.99rc17", "HEAD")
    with pytest.raises(cut.CutError, match=r"feature\.py, which is not a release file"):
        cut.verify(root, "v0.9.99rc17", base)


def test_a_stamp_on_another_base_is_refused(repo):
    root, git = repo
    stamp_and_tag(root, git)
    with pytest.raises(cut.CutError, match="not 000000000"):
        cut.verify(root, "v0.9.99rc17", "0" * 40)


def test_a_stamp_without_its_release_branch_is_refused(repo):
    root, git = repo
    base, _ = stamp_and_tag(root, git)
    git("update-ref", "-d", "refs/remotes/origin/release/v0.9.99rc17")
    with pytest.raises(cut.CutError, match="does not point at the tagged commit"):
        cut.verify(root, "v0.9.99rc17", base)


def test_the_stamp_needs_a_clean_base(repo):
    root, _ = repo
    (root / "feature.py").write_text("code = 3\n")
    with pytest.raises(cut.CutError, match="not clean"):
        cut.stamp(root, "0.9.99rc17", cut.section(SECTION.format(v="0.9.99rc17"), "0.9.99rc17", "Candidate."))


@pytest.mark.parametrize(
    ("generated", "intro", "match"),
    [
        (SECTION.format(v="0.9.99rc18"), "Candidate.", "did not write one section"),
        (SECTION.format(v="0.9.99rc17") + "\n## [0.9.98](x) - y\n", "Candidate.", "did not write one section"),
        (SECTION.format(v="0.9.99rc17"), "two\nlines", "one plain line"),
        (SECTION.format(v="0.9.99rc17"), "## a heading", "one plain line"),
        (SECTION.format(v="0.9.99rc17"), " ", "one plain line"),
    ],
)
def test_the_changelog_section_is_one_section_of_this_version(generated, intro, match):
    with pytest.raises(cut.CutError, match=match):
        cut.section(generated, "0.9.99rc17", intro)


def test_a_control_character_in_the_section_is_refused_by_the_rule(repo):
    root, _ = repo
    text = cut.section(SECTION.format(v="0.9.99rc17").replace("Cut a", "Cut\u202ea"), "0.9.99rc17", "Candidate.")
    with pytest.raises(cut.CutError, match="plain text"):
        cut.stamp(root, "0.9.99rc17", text)


def test_nothing_is_cut_when_the_newest_release_holds_the_base(repo):
    root, git = repo
    tags = ["v0.9.99rc16"]
    head = git("rev-parse", "HEAD")
    assert cut.plan(root, head, tags) == {
        "base": head,
        "current": "0.9.99rc16",
        "version": "0.9.99rc17",
        "tag": "v0.9.99rc17",
        "branch": "release/v0.9.99rc17",
    }
    assert cut.plan(root, git("rev-parse", "HEAD^"), tags) is None  # the rc16 commit on main itself
    stamp_and_tag(root, git)  # rc17 on its branch: its base is the stamp's parent, not the stamp
    assert cut.newest_base(root, [*tags, "v0.9.99rc17"]) == head
    assert cut.plan(root, head, [*tags, "v0.9.99rc17"]) is None


# ------------------------------------------------------------------------------------------------ waiting for a base
def test_the_base_is_read_again_while_it_waits_up_to_the_ceiling():
    rules = cut.script("release_base")
    now = [0.0]
    answers = iter([rules.Wait("no base yet"), "base"])
    heads = []

    def decide(head):
        heads.append(head)
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def sleep(seconds):
        now[0] += seconds

    assert cut.decide_base(decide, lambda: f"head{len(heads)}", 120, clock=lambda: now[0], sleep=sleep) == "base"
    assert heads == ["head0", "head1"]  # main's head is read again on every try
    answers = iter([rules.Wait("still none")])
    with pytest.raises(rules.Wait, match="still none"):  # a ceiling of 0 tries once and gives the wait back
        cut.decide_base(decide, lambda: "h", 0, clock=lambda: now[0], sleep=sleep)


# ------------------------------------------------------------------------------------------------ the push switch
def settings(*, rulesets=True, tag_policy=True):
    data = {
        "rulesets?includes_parents=false&per_page=100": [
            {"id": 1, "enforcement": "active"},
            {"id": 2, "enforcement": "active"},
            {"id": 3, "enforcement": "active"},
            {"id": 4, "enforcement": "active"},
            {"id": 5, "enforcement": "disabled"},
        ],
        "rulesets/1": {
            "conditions": {"ref_name": {"include": ["refs/heads/release/*"]}},
            "rules": [{"type": "creation"}],
        },
        "rulesets/2": {
            "conditions": {"ref_name": {"include": ["refs/heads/release/*", "refs/heads/release/**/*"]}},
            "rules": [{"type": "update"}, {"type": "deletion"}, {"type": "non_fast_forward"}],
        },
        "rulesets/3": {"conditions": {"ref_name": {"include": ["refs/tags/v*"]}}, "rules": [{"type": "creation"}]},
        "rulesets/4": {
            "conditions": {"ref_name": {"include": ["refs/tags/v*"]}},
            "rules": [{"type": "update"}, {"type": "deletion"}] if rulesets else [{"type": "update"}],
        },
        "environments/macos-developer-id/deployment-branch-policies?per_page=100": {
            "branch_policies": [
                {"name": "main", "type": "branch"},
                *([{"name": "v*", "type": "tag"}] if tag_policy else []),
            ]
        },
    }
    return data.__getitem__


def admit_rc_tags(monkeypatch):
    policy = cut.script("release_signing_policy")
    monkeypatch.setattr(policy, "TAG_REF", __import__("re").compile(r"refs/tags/(v\d+\.\d+\.\d+(?:rc\d+)?)"))


def test_the_cut_pushes_only_when_every_owner_setting_is_read_back(monkeypatch):
    admit_rc_tags(monkeypatch)
    assert cut.ready(settings(), "v0.9.99rc17", "edge") == []
    assert cut.ready(settings(), "v0.9.99rc17", "stable, edge") == []


def test_todays_signing_policy_keeps_the_cut_a_dry_run():
    """Until Publish signs at an rc tag (Core PR C3), a candidate tag would start a Publish that refuses it."""
    assert cut.ready(settings(), "v0.9.99rc17", "edge") == [
        "this checkout's signing policy does not sign refs/tags/v0.9.99rc17 in Publish"
    ]


@pytest.mark.parametrize(
    ("read", "channels", "missing"),
    [
        (settings(), "", "repository variable RELEASE_CHANNELS does not name edge"),
        (settings(), "stable", "repository variable RELEASE_CHANNELS does not name edge"),
        (settings(rulesets=False), "edge", "no active ruleset gives refs/tags/v* the rules deletion"),
        (settings(tag_policy=False), "edge", "environment macos-developer-id does not admit tag v*"),
    ],
)
def test_a_missing_setting_keeps_the_cut_a_dry_run(monkeypatch, read, channels, missing):
    admit_rc_tags(monkeypatch)
    assert cut.ready(read, "v0.9.99rc17", channels) == [missing]


def test_settings_that_cannot_be_read_keep_the_cut_a_dry_run(monkeypatch):
    admit_rc_tags(monkeypatch)

    def broken(path):
        raise subprocess.CalledProcessError(1, ["gh", "api", path])

    assert cut.ready(broken, "v0.9.99rc17", "edge") == [
        "the rulesets cannot be read (CalledProcessError)",
        "environment macos-developer-id cannot be read (CalledProcessError)",
    ]


def test_the_command_line_stamps_release_candidates_only(tmp_path, capsys):
    (tmp_path / "s.md").write_text(SECTION.format(v="0.9.99"))
    with pytest.raises(SystemExit) as exit_info:
        cut.main(["stamp", "--version", "0.9.99", "--section", str(tmp_path / "s.md"), "--intro", "x"])
    assert exit_info.value.code == 2
    assert "finals keep the release pull request" in capsys.readouterr().err


def test_the_command_line_takes_full_shas_only(capsys):
    with pytest.raises(SystemExit):
        cut.main(["plan", "--contains", "abc"])
    assert "full 40-character SHA" in capsys.readouterr().err


def test_the_command_line_reports_a_refusal_and_a_tool_error(repo, capsys, monkeypatch):
    root, git = repo
    assert cut.main(["--root", str(root), "verify", "--tag", "v0.9.99rc17", "--base", git("rev-parse", "HEAD")]) == 1
    assert "refused:" in capsys.readouterr().err
    monkeypatch.setattr(cut, "github", lambda: (lambda path: (_ for _ in ()).throw(OSError("offline")), None))
    assert cut.main(["ready", "--tag", "v0.9.99rc17", "--channels", "edge"]) == 0
    assert json.loads(capsys.readouterr().out)["push"] is False


# ------------------------------------------------------------------------------------------------ the workflow
def jobs():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]


def test_only_the_push_job_holds_the_deploy_key_and_only_after_ready():
    found = jobs()
    assert {name for name, job in found.items() if "environment" in job} == {"push"}
    assert found["push"]["environment"] == "release"
    assert found["push"]["if"] == "needs.cut.outputs.push == 'true'"
    assert found["push"]["runs-on"] == "ubuntu-24.04"  # GitHub-hosted: the key never reaches a self-hosted runner
    assert found["cut"]["outputs"]["push"] == "${{ steps.ready.outputs.push }}"
    text = WORKFLOW.read_text(encoding="utf-8")
    assert text.count("secrets.RELEASE_DEPLOY_KEY") == 1
    assert "secrets." not in yaml.safe_dump(found["cut"])
    assert all(job["permissions"]["contents"] == "read" for job in found.values())  # no job token writes a ref


def test_the_cut_runs_only_on_main_by_dispatch_and_never_cancels_a_running_cut():
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert set(data[True]) == {"workflow_dispatch"}  # yaml reads `on` as True
    assert set(data[True]["workflow_dispatch"]["inputs"]) == {"commit"}  # the input `sm release rc` sends
    assert data["concurrency"] == {"group": "release-cut", "cancel-in-progress": False}
    assert data["jobs"]["cut"]["if"].startswith("github.ref == 'refs/heads/main'")


def test_the_push_checks_the_stamp_again_and_creates_each_ref_in_one_push():
    run = jobs()["push"]["steps"][-1]["run"]
    checks = [run.index(step) for step in ("release_cut.py --root", "pypi_release.py checkout", "git push")]
    assert checks == sorted(checks)
    pushes = [line.strip() for line in run.splitlines() if line.strip().startswith("git push")]
    assert pushes == [
        'git push --quiet "$remote" "$STAMP:refs/heads/release/$TAG" # created at the stamp: one creation, no update',
        'git push --quiet "$remote" "refs/tags/$TAG" # starts Publish on the tag',
    ]
    assert "StrictHostKeyChecking=yes" in run
    assert "--force" not in run
