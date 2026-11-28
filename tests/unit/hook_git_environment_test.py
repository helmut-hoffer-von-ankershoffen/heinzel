"""No test's git reaches the repository a git hook runs for (bead heinzel-management-70clb).

A pre-push hook exports GIT_DIR and GIT_INDEX_FILE for the pushing worktree. A test that ran git in its fixture
inherited them and committed into the pushing worktree's index. The decoy repository below plays that worktree.
"""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from heinzel.testing import scaled
from tests import conftest
from tests._git import git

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

    assert [key for key in os.environ if key.startswith("GIT_")] == []


def test_a_suite_started_by_a_hook_cannot_reach_the_hooks_repository(tmp_path):
    """End to end: pytest launched with a hook's GIT_*, a test running plain git (no helper) in its fixture."""
    decoy, head, index = _decoy(tmp_path)
    probe = tmp_path / "probe_test.py"
    probe.write_text(
        textwrap.dedent(
            """
            import os, subprocess
            import pytest

            pytestmark = pytest.mark.unit

            def test_plain_git_in_a_fixture(tmp_path):
                run = lambda *args: subprocess.run(
                    ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=T", "-c", "user.email=t@example.test",
                     *args], cwd=tmp_path, check=True, capture_output=True)
                run("init", "-q")
                (tmp_path / "AGENTS.md").write_text("three\\nline\\nfile\\n")
                run("add", "AGENTS.md")
                run("commit", "-q", "-m", "probe")
                assert [key for key in os.environ if key.startswith("GIT_")] == []
            """
        )
    )
    environment = {**os.environ, **_point_at(decoy)}
    environment.pop("PYTEST_XDIST_WORKER", None)
    environment.pop("PYTEST_ADDOPTS", None)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "tests.conftest",
            "-p",
            "no:cacheprovider",
            "-c",
            str(ROOT / "pyproject.toml"),
            "--rootdir",
            str(ROOT),
            "-n",
            "0",
            str(probe),
        ],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=scaled(120),
        check=False,
    )

    _assert_untouched(decoy, head, index)
    assert result.returncode == 0, result.stdout + result.stderr
