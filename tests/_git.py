"""Run git in a test's own fixture repository, never in the repository a git hook is running for.

A pre-push or pre-commit hook exports GIT_DIR, GIT_INDEX_FILE, GIT_WORK_TREE and friends for the pushing worktree.
A child git that inherits them writes to that worktree's index instead of the fixture's (it once committed a
three-line AGENTS.md). Every child git of a test therefore gets an environment without GIT_*, no hooks and no
global or system configuration.
"""

import os
import subprocess
from pathlib import Path

IDENTITY = {
    "GIT_AUTHOR_NAME": "Fixture",
    "GIT_AUTHOR_EMAIL": "fixture@example.test",
    "GIT_COMMITTER_NAME": "Fixture",
    "GIT_COMMITTER_EMAIL": "fixture@example.test",
}


def git_environment(extra: dict[str, str] | None = None) -> dict[str, str]:
    """The environment for a fixture git: no inherited GIT_*, isolated configuration, a fixed identity."""
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    environment.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", **IDENTITY)
    environment.update(extra or {})
    return environment


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Run `git ARGS` in the fixture repository CWD with hooks disabled and the isolated environment."""
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
        cwd=cwd,
        env=git_environment(),
        check=check,
        capture_output=True,
        text=True,
        timeout=60,
    )
