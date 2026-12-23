"""No test's git reaches the repository a git hook runs for (bead heinzel-management-70clb).

A pre-push hook exports GIT_DIR and GIT_INDEX_FILE for the pushing worktree. A test that ran git in its fixture
inherited them and committed into the pushing worktree's index. The decoy repository below plays that worktree.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from heinzel.testing import process_hang
from tests import conftest
from tests._git import TEMPLATE, git, git_environment, restless

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
REDIRECTS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES")


def _decoy(tmp_path: Path) -> tuple[Path, str, bytes]:
    """The pushing worktree stand-in: one commit, an index; returns its path, HEAD and index bytes."""
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    git(decoy, "init", "-q", "-b", "main")
    (decoy / "AGENTS.md").write_text("the real file\n" * 50)
    git(decoy, "add", "AGENTS.md")
    git(decoy, "commit", "-q", "-m", "decoy")
    head = git(decoy, "rev-parse", "HEAD").stdout.strip()
    return decoy, head, (decoy / ".git" / "index").read_bytes()


def _point_at(decoy: Path) -> dict[str, str]:
    return {
        "GIT_DIR": str(decoy / ".git"),
        "GIT_INDEX_FILE": str(decoy / ".git" / "index"),
        "GIT_WORK_TREE": str(decoy),
        "GIT_PREFIX": "",
    }


def _assert_untouched(decoy: Path, head: str, index: bytes) -> None:
    assert git(decoy, "rev-parse", "HEAD").stdout.strip() == head
    assert (decoy / ".git" / "index").read_bytes() == index
    assert git(decoy, "status", "--porcelain").stdout == ""


def test_the_git_helper_commits_in_its_fixture_while_a_hook_points_git_at_another_repo(tmp_path, monkeypatch):
    decoy, head, index = _decoy(tmp_path)
    for key, value in _point_at(decoy).items():
        monkeypatch.setenv(key, value)
    fixture = tmp_path / "fixture"
    fixture.mkdir()

    git(fixture, "init", "-q", "-b", "main")
    (fixture / "AGENTS.md").write_text("three\nline\nfile\n")
    git(fixture, "add", "AGENTS.md")
    git(fixture, "commit", "-q", "-m", "fixture")

    _assert_untouched(decoy, head, index)
    assert git(fixture, "show", "HEAD:AGENTS.md").stdout == "three\nline\nfile\n"


def test_the_session_fixture_strips_every_git_variable(monkeypatch):
    for key in (*REDIRECTS, "GIT_PREFIX", "GIT_CONFIG_PARAMETERS"):
        monkeypatch.setenv(key, "from-the-hook")

    conftest._strip_git_environment()

    assert {key: value for key, value in os.environ.items() if key.startswith("GIT_")} == TEMPLATE


def _traced(repository: Path) -> str:
    """What git ran for one commit in `repository`, started past the check of tests/conftest.py."""
    return subprocess.run(
        ["env", "git", "commit", "--allow-empty", "-m", "again"],
        cwd=repository,
        env=git_environment({"GIT_TRACE": "1"}),
        check=True,
        capture_output=True,
        text=True,
        timeout=process_hang(),
    ).stderr


def _made_without_the_template(folder: Path) -> Path:
    environment = {key: value for key, value in git_environment().items() if key not in TEMPLATE}
    subprocess.run(["git", "init", "-q", str(folder)], env=environment, check=True, timeout=process_hang())
    return folder


def test_a_repository_of_a_test_is_left_alone_after_a_commit(tmp_path):
    """Its copy once failed on `.git/objects/maintenance.lock`, which git's background maintenance had just removed."""
    decoy, _, _ = _decoy(tmp_path)
    assert "maintenance run" not in _traced(decoy)
    assert "maintenance run" in _traced(_made_without_the_template(tmp_path / "other"))
    for folder, options in ((tmp_path / "clone", []), (tmp_path / "bare.git", ["--bare"])):
        git(tmp_path, "clone", "-q", *options, str(decoy), str(folder))
        assert restless(["git", "-C", str(folder), "fetch"]) is None
    shutil.copytree(decoy, tmp_path / "copy")
    assert restless(["git", "commit"], tmp_path / "copy") is None


def test_a_commit_in_a_repository_made_without_the_template_is_refused(tmp_path):
    other = _made_without_the_template(tmp_path / "other")
    for start in (subprocess.run, subprocess.Popen):
        with pytest.raises(pytest.fail.Exception, match=r"git may tidy .*/other/\.git in the background"):
            start(["git", "commit", "--allow-empty", "-m", "no"], cwd=other)
    for harmless in (["git", "status"], ["git", "-c", "maintenance.auto=false", "commit"], ["true"], "git commit"):
        assert restless(harmless, other) is None


def test_the_check_finds_the_repository_git_would_use(tmp_path):
    other = _made_without_the_template(tmp_path / "other")
    (other / "folder").mkdir()
    assert restless(["git", "-c", "a.b=c", "-C", "folder", "push", "origin"], other) == other / ".git"
    assert restless(["git", "--no-pager", "merge", "x"], str(other / "folder")) == other / ".git"
    git(other, "-c", "maintenance.auto=false", "commit", "-q", "--allow-empty", "-m", "first")
    git(other, "worktree", "add", "-q", str(tmp_path / "linked"))
    linked = restless(["git", "commit"], tmp_path / "linked")
    assert linked is not None
    assert linked.resolve() == (other / ".git").resolve()
    assert restless(["git", "commit"], tmp_path) is None  # no repository at all
    assert restless(["git", "commit"], ROOT) is None  # not a test's own
