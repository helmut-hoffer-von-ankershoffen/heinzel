"""The release verifier binds actual Git tags, main ancestry and published release identity."""

import importlib.util
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from heinzel.testing import process_hang

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("pypi_release", ROOT / "scripts/pypi_release.py")
assert SPEC is not None
assert SPEC.loader is not None
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


@pytest.fixture
def candidate(tmp_path):
    git = shutil.which("git")
    assert git is not None

    def run(*arguments):
        return subprocess.run(
            [git, *arguments], cwd=tmp_path, check=True, capture_output=True, text=True, timeout=process_hang()
        ).stdout.strip()

    run("init", "--initial-branch=main")
    run("config", "user.name", "Fixture")
    run("config", "user.email", "fixture@example.invalid")
    (tmp_path / "pyproject.toml").write_text('[project]\nname="heinzel"\nversion="1.2.3"\n')
    run("add", "pyproject.toml")
    run("commit", "-m", "chore(release): v1.2.3 (#10)")
    run("tag", "-a", "v1.2.3", "-m", "v1.2.3")
    run("update-ref", "refs/remotes/origin/main", "HEAD")
    published = {
        "tag_name": "v1.2.3",
        "draft": False,
        "prerelease": False,
        "published_at": "2026-10-25T12:00:00Z",
        "html_url": f"https://github.com/{release.REPOSITORY}/releases/tag/v1.2.3",
    }
    return tmp_path, run, published


def test_exact_annotated_tag_on_main_binds_to_the_published_release(candidate):
    root, git, published = candidate
    assert release.verify_source(root, "v1.2.3", published) == git("rev-parse", "HEAD")


def test_same_named_branch_cannot_substitute_for_the_actual_tag(candidate):
    root, git, published = candidate
    git("switch", "-c", "v1.2.3")
    (root / "unreviewed.txt").write_text("different tree")
    git("add", "unreviewed.txt")
    git("commit", "-m", "feat: unrelated branch")
    with pytest.raises(release.ReleaseError, match="not the exact peeled"):
        release.verify_source(root, "v1.2.3", published)


def test_release_tag_outside_main_is_refused(candidate):
    root, git, published = candidate
    git("switch", "-c", "unmerged-release")
    (root / "pyproject.toml").write_text('[project]\nname="heinzel"\nversion="1.2.4"\n')
    git("add", "pyproject.toml")
    git("commit", "-m", "chore(release): v1.2.4")
    git("tag", "-a", "v1.2.4", "-m", "v1.2.4")
    with pytest.raises(release.ReleaseError, match="ancestry"):
        release.verify_source(root, "v1.2.4", {**published, "tag_name": "v1.2.4"})


@pytest.mark.parametrize(
    "change",
    [
        {"draft": True},
        {"prerelease": True},
        {"tag_name": "v1.2.4"},
        {"published_at": None},
        {"html_url": "https://example.invalid/release"},
    ],
)
def test_unpublished_or_different_release_metadata_is_refused(candidate, change):
    root, _, published = candidate
    with pytest.raises(release.ReleaseError, match="genuine GitHub release"):
        release.verify_source(root, "v1.2.3", {**published, **change})


@pytest.fixture
def release_candidate(candidate):
    """`v1.2.4rc1` on main: a release candidate cut like any release."""
    root, git, published = candidate
    (root / "pyproject.toml").write_text('[project]\nname="heinzel"\nversion="1.2.4rc1"\n')
    git("commit", "-am", "chore(release): v1.2.4rc1 (#11)")
    git("tag", "-a", "v1.2.4rc1", "-m", "v1.2.4rc1")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    url = published["html_url"].replace("v1.2.3", "v1.2.4rc1")
    return root, git, {**published, "tag_name": "v1.2.4rc1", "prerelease": True, "html_url": url}


def test_a_release_candidate_binds_only_to_a_published_pre_release(release_candidate):
    root, git, published = release_candidate
    assert release.verify_source(root, "v1.2.4rc1", published) == git("rev-parse", "HEAD")
    with pytest.raises(release.ReleaseError, match="a release candidate must be one"):
        release.verify_source(root, "v1.2.4rc1", {**published, "prerelease": False})
    with pytest.raises(release.ReleaseError, match="genuine GitHub release"):
        release.verify_source(root, "v1.2.4rc1", {**published, "prerelease": None})


def test_a_final_release_is_still_refused_as_a_pre_release(candidate):
    root, _, published = candidate
    with pytest.raises(release.ReleaseError, match="a final release must not be a pre-release"):
        release.verify_source(root, "v1.2.3", {**published, "prerelease": True})


def test_another_release_candidate_tag_on_the_same_commit_is_refused(release_candidate):
    root, git, published = release_candidate
    git("tag", "-a", "v1.2.4rc2", "-m", "v1.2.4rc2")
    with pytest.raises(release.ReleaseError):
        release.verify_source(root, "v1.2.4rc2", {**published, "tag_name": "v1.2.4rc2"})


def test_project_identity_must_match_the_tag(candidate):
    root, _, published = candidate
    (root / "pyproject.toml").write_text('[project]\nname="heinzel-other"\nversion="1.2.3"\n')
    with pytest.raises(release.ReleaseError, match="project name/version"):
        release.verify_source(root, "v1.2.3", published)


PROJECT = '[project]\nname = "heinzel"\nversion = "{}"\n'


@pytest.fixture
def stamped(candidate, monkeypatch):
    """A release-branch stamp (ADR 0114): `release/v1.2.4` holds one commit on main that only sets the version."""
    root, git, published = candidate
    monkeypatch.setattr(release, "FLOOR", git("rev-parse", "HEAD"))  # this main's commit that knows the rule
    (root / "pyproject.toml").write_text(PROJECT.format("1.2.3"))
    (root / "src.py").write_text("code = 1\n")
    git("add", ".")
    git("commit", "-m", "feat: reviewed code (#11)")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("switch", "-c", "release/v1.2.4")
    (root / "pyproject.toml").write_text(PROJECT.format("1.2.4"))
    git("commit", "-am", "chore(release): v1.2.4")
    git("tag", "-a", "v1.2.4", "-m", "v1.2.4")
    git("update-ref", "refs/remotes/origin/release/v1.2.4", "HEAD")
    git("switch", "--detach", "v1.2.4")
    git("branch", "-D", "release/v1.2.4")
    return root, git, {**published, "tag_name": "v1.2.4", "html_url": published["html_url"].replace("1.2.3", "1.2.4")}


def _restamp(root, git, branch, content, message="chore(release): v1.2.4"):
    """Move tag v1.2.4 to a new commit on main's head and point `branch` (a remote-tracking ref) at it."""
    git("tag", "-d", "v1.2.4")
    git("switch", "--detach", "origin/main")
    content(root)
    git("add", "-A")
    git("commit", "--allow-empty", "-m", message)
    git("tag", "-a", "v1.2.4", "-m", "v1.2.4")
    if branch:
        git("update-ref", f"refs/remotes/{branch}", "HEAD")


def test_a_stamp_on_its_release_branch_passes_the_release_source_rule(stamped, monkeypatch):
    root, git, published = stamped
    with pytest.raises(release.ReleaseError, match="without a promotion"):  # a stamp's flag cleared by hand
        release.verify_source(root, "v1.2.4", published)
    published["assets"] = [{"name": "promotion.json"}]
    monkeypatch.setattr(release, "verify_promotion", lambda *_: 7)  # its own unit tests cover the run behind it
    assert release.verify_source(root, "v1.2.4", published) == git("rev-parse", "HEAD")


def test_a_tag_on_main_never_needs_a_release_branch(candidate):
    root, git, _ = candidate
    assert release.verify_source_rule(root, "v1.2.3", git("rev-parse", "HEAD")) == ""  # no base beside main itself


def test_the_release_source_rule_names_the_stamps_parent_as_the_base(stamped):
    root, git, _ = stamped
    assert release.verify_source_rule(root, "v1.2.4", git("rev-parse", "HEAD")) == git("rev-parse", "origin/main")


def test_a_stamp_on_a_base_older_than_the_floor_is_refused(stamped, monkeypatch):
    """Old code never gets a new version number: the base descends from the commit that taught clients the rule."""
    root, git, published = stamped
    git("switch", "--detach", "origin/main")
    git("commit", "--allow-empty", "-m", "feat: the floor (#12)")
    monkeypatch.setattr(release, "FLOOR", git("rev-parse", "HEAD"))
    git("update-ref", "refs/remotes/origin/main", "HEAD")  # the stamp's base is on main, one commit before the floor
    git("switch", "--detach", "v1.2.4")
    with pytest.raises(release.ReleaseError, match="the stamp's base is older than"):
        release.verify_source(root, "v1.2.4", published)
    monkeypatch.setattr(release, "FLOOR", "f" * 40)  # a floor this checkout does not hold refuses too
    with pytest.raises(release.ReleaseError, match="the stamp's base is older than"):
        release.verify_source(root, "v1.2.4", published)


def test_the_floor_is_one_exact_commit():
    assert release.COMMIT.fullmatch(release.FLOOR)


def test_a_longer_ref_name_never_stands_in_for_the_tag(candidate):
    root, git, published = candidate
    head = git("rev-parse", "HEAD")
    git("tag", "-d", "v1.2.3")
    git("update-ref", "refs/tags/refs/tags/v1.2.3", head)
    with pytest.raises(release.ReleaseError, match="not the exact peeled"):
        release.verify_source(root, "v1.2.3", published)


def test_a_lightweight_tag_never_names_a_stamp(stamped):
    root, git, published = stamped
    git("tag", "-d", "v1.2.4")
    git("tag", "v1.2.4")
    with pytest.raises(release.ReleaseError, match="only an annotated tag names a stamp"):
        release.verify_source(root, "v1.2.4", published)


def test_the_checkout_command_judges_another_checkout_with_this_scripts_rule(stamped, capsys, monkeypatch):
    """Release iOS runs main's script on the release checkout: the rule is never taken from the judged tree."""
    root, git, _ = stamped
    monkeypatch.chdir(root.parent)  # the release checkout lies in the job's working directory
    assert not (root / "src").exists()
    assert release.main(["checkout", "v1.2.4", str(root)]) == 0
    assert capsys.readouterr().out == f"commit={git('rev-parse', 'HEAD')}\n"
    with pytest.raises(release.ReleaseError, match="not the exact peeled"):
        release.main(["checkout", "v1.2.3", str(root)])


def test_release_ios_refuses_a_stamp_and_takes_a_release_commit_on_main(stamped, capsys, monkeypatch):
    """The Release iOS source step, as its workflow runs it: no base rule there, so no release-branch stamp."""
    steps = yaml.safe_load((ROOT / ".github/workflows/release-ios.yml").read_text())["jobs"]["testflight"]["steps"]
    command = next(step["run"] for step in steps if step.get("id") == "source").splitlines()[0]
    arguments = shlex.split(command.split(" > ")[0].replace("$VERSION", "1.2.4"))
    root, git, _ = stamped
    monkeypatch.chdir(root.parent)
    assert arguments[:4] == ["python3", "-I", "scripts/pypi_release.py", "checkout"]
    arguments = [str(root) if argument == "release" else argument for argument in arguments[3:]]
    with pytest.raises(release.ReleaseError, match="a release-branch stamp is refused"):
        release.main(arguments)
    assert capsys.readouterr().out == ""  # no commit reaches the signing policy
    git("update-ref", "refs/remotes/origin/main", "HEAD")  # the same commit once it is on main
    assert release.main(arguments) == 0
    assert capsys.readouterr().out == f"commit={git('rev-parse', 'HEAD')}\n"


@pytest.mark.parametrize(
    "branch",
    [None, "origin/release/v1.2.4-hotfix", "origin/release/v1.2.5", "origin/pull/7/head", "fork/release/v1.2.4"],
)
def test_a_stamp_outside_its_own_release_branch_is_refused(stamped, branch):
    root, git, published = stamped
    git("update-ref", "-d", "refs/remotes/origin/release/v1.2.4")
    if branch:
        git("update-ref", f"refs/remotes/{branch}", "HEAD")
    with pytest.raises(release.ReleaseError, match=r"release/v1\.2\.4 does not point at the tagged commit"):
        release.verify_source(root, "v1.2.4", published)


def test_a_release_branch_moved_past_the_tag_is_refused(stamped):
    root, git, published = stamped
    git("commit", "--allow-empty", "-m", "chore(release): v1.2.4")
    git("update-ref", "refs/remotes/origin/release/v1.2.4", "HEAD")
    git("switch", "--detach", "v1.2.4")
    with pytest.raises(release.ReleaseError, match="does not point at the tagged commit"):
        release.verify_source(root, "v1.2.4", published)


def _code(root):
    (root / "pyproject.toml").write_text(PROJECT.format("1.2.4"))
    (root / "src.py").write_text("code = 2\n")


def _hidden(root):
    (root / "pyproject.toml").write_text(PROJECT.format("1.2.4") + "dependencies = ['evil']\n")


def _added(root):
    (root / "pyproject.toml").write_text(PROJECT.format("1.2.4"))
    (root / "uv.lock").write_text("added\n")


def _unchanged(root):
    (root / "src.py").write_text("code = 1\n")


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (_code, "src.py, which is not a release file"),
        (_hidden, r"more than the version in pyproject\.toml"),
        (_added, r"uv\.lock, which is not a release file"),
        (_unchanged, "must change pyproject.toml"),
    ],
)
def test_a_release_branch_commit_that_is_not_the_exact_stamp_is_refused(stamped, content, reason):
    root, git, published = stamped
    _restamp(root, git, "origin/release/v1.2.4", content)
    with pytest.raises(release.ReleaseError, match=reason):
        release.verify_source(root, "v1.2.4", published)


def test_a_stamp_whose_parent_is_not_on_main_is_refused(stamped):
    root, git, published = stamped
    git("update-ref", "refs/remotes/origin/main", "HEAD~2")
    with pytest.raises(release.ReleaseError, match="ancestry"):
        release.verify_source(root, "v1.2.4", published)


def test_a_merge_on_a_release_branch_is_never_a_stamp(stamped):
    root, git, published = stamped
    git("tag", "-d", "v1.2.4")
    git("switch", "-c", "side", "origin/main")
    git("commit", "--allow-empty", "-m", "side")
    git("switch", "--detach", "refs/remotes/origin/release/v1.2.4")
    git("merge", "--no-ff", "-m", "chore(release): v1.2.4", "side")
    git("tag", "-a", "v1.2.4", "-m", "v1.2.4")
    git("update-ref", "refs/remotes/origin/release/v1.2.4", "HEAD")
    with pytest.raises(release.ReleaseError, match="exactly one parent"):
        release.verify_source(root, "v1.2.4", published)


def test_a_stamp_that_moves_a_submodule_hidden_by_gitmodules_is_refused(stamped):
    root, git, published = stamped
    git("switch", "--detach", "origin/main")
    (root / ".gitmodules").write_text('[submodule "sub"]\n\tpath = sub\n\turl = ./sub\n\tignore = all\n')
    git("update-index", "--add", "--cacheinfo", f"160000,{'b' * 40},sub")
    git("add", ".gitmodules")
    git("commit", "-m", "feat: a submodule (#12)")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("config", "diff.ignoreSubmodules", "all")
    git("tag", "-d", "v1.2.4")
    (root / "pyproject.toml").write_text(PROJECT.format("1.2.4"))
    git("update-index", "--cacheinfo", f"160000,{'a' * 40},sub")
    git("add", "pyproject.toml")
    git("commit", "-m", "chore(release): v1.2.4")
    git("tag", "-a", "v1.2.4", "-m", "v1.2.4")
    git("update-ref", "refs/remotes/origin/release/v1.2.4", "HEAD")
    assert git("diff", "--raw", "HEAD~1", "HEAD").count("\n") == 0  # plain diff hides the moved gitlink
    with pytest.raises(release.ReleaseError, match="sub, which is not a release file"):
        release.verify_source(root, "v1.2.4", published)


def test_a_tag_named_origin_main_cannot_stand_in_for_main(stamped):
    root, git, published = stamped
    _restamp(root, git, "origin/release/v1.2.4", _code)
    git("tag", "origin/main", "v1.2.4^{commit}")
    with pytest.raises(release.ReleaseError, match=r"src\.py, which is not a release file"):
        release.verify_source(root, "v1.2.4", published)


def test_a_tag_named_like_the_release_branch_cannot_stand_in_for_it(stamped):
    root, git, published = stamped
    git("update-ref", "-d", "refs/remotes/origin/release/v1.2.4")
    git("tag", "refs/remotes/origin/release/v1.2.4", "v1.2.4^{commit}")
    with pytest.raises(release.ReleaseError, match="does not point at the tagged commit"):
        release.verify_source(root, "v1.2.4", published)


def test_a_tag_named_like_origin_main_cannot_stand_in_for_a_missing_main(stamped):
    root, git, published = stamped
    _restamp(root, git, "origin/release/v1.2.4", _code)
    git("update-ref", "-d", "refs/remotes/origin/main")
    git("tag", "refs/remotes/origin/main", "v1.2.4^{commit}")
    with pytest.raises(release.ReleaseError, match="no origin/main"):
        release.verify_source(root, "v1.2.4", published)
