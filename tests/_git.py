"""Run git in a test's own fixture repository, never in the repository a git hook is running for.

A pre-push or pre-commit hook exports GIT_DIR, GIT_INDEX_FILE, GIT_WORK_TREE and friends for the pushing worktree.
A child git that inherits them writes to that worktree's index instead of the fixture's (it once committed a
three-line AGENTS.md). Every child git of a test therefore gets an environment without GIT_*, no hooks and no
global or system configuration.

After a commit, a fetch and the like, git may go on in the background to tidy the repository. A test that copies or
deletes it then finds files that come and go (`.git/objects/maintenance.lock`). So every repository of a test starts
from `tests/fixtures/git_template`, whose configuration switches that off for good, whatever a later git has in its
environment.
"""

import os
import re
import subprocess
from collections.abc import Sequence
from pathlib import Path

TEMPLATE = {"GIT_TEMPLATE_DIR": str(Path(__file__).resolve().parent / "fixtures" / "git_template")}
"""For the environment of every `git init` and `git clone` of a test; tests/conftest.py sets it for the whole run."""
TIDIES = frozenset({"am", "cherry-pick", "commit", "fetch", "merge", "pull", "push", "rebase", "revert"})
"""The git commands that may start its background maintenance."""
QUIET = re.compile(r"^\[maintenance\]\s+auto = false$", re.MULTILINE)

_CHECKOUT = Path(__file__).resolve().parents[1]

IDENTITY = {
    "GIT_AUTHOR_NAME": "Fixture",
    "GIT_AUTHOR_EMAIL": "fixture@example.test",
    "GIT_COMMITTER_NAME": "Fixture",
    "GIT_COMMITTER_EMAIL": "fixture@example.test",
}


def git_environment(extra: dict[str, str] | None = None) -> dict[str, str]:
    """The environment for a fixture git: no inherited GIT_*, isolated configuration, a fixed identity."""
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    environment.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", **TEMPLATE, **IDENTITY)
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


def _repository(folder: Path) -> Path | None:
    """The folder with the configuration of the repository that git finds from `folder`; None without one."""
    for place in (folder, *folder.parents):
        found = place / ".git"
        if found.is_file():  # a linked worktree
            found = place / found.read_text(encoding="utf-8").removeprefix("gitdir:").strip()
            common = found / "commondir"
            return found / common.read_text(encoding="utf-8").strip() if common.is_file() else found
        if found.is_dir():
            return found
        if (place / "HEAD").is_file() and (place / "objects").is_dir():
            return place  # a bare one
    return None


def _where(words: list[str], folder: Path) -> Path | None:
    """The folder the git command `words` works in, started in `folder`; None unless it may tidy up afterwards."""
    rest = iter(words[1:])
    for word in rest:
        if word == "-C":
            folder = (folder / next(rest, "")).resolve()
        elif word in {"-c", "--git-dir", "--work-tree", "--namespace"}:
            next(rest, "")
        elif not word.startswith("-"):
            return folder if word in TIDIES else None
    return None


def restless(command: object, cwd: object = None) -> Path | None:
    """The repository that `command`, a git that may tidy up afterwards, works in without `TEMPLATE`; None if it's fine.

    This checkout itself is not judged: no test commits to it.
    """
    if isinstance(command, str | bytes | os.PathLike) or not isinstance(command, Sequence) or not command:
        return None
    words = [os.fsdecode(word) for word in command]
    if Path(words[0]).name != "git" or "maintenance.auto=false" in words:
        return None
    folder = _where(words, Path(os.fsdecode(cwd) if cwd else Path.cwd()).resolve())  # type: ignore[arg-type]
    if folder is None or folder.is_relative_to(_CHECKOUT):
        return None
    found = _repository(folder)
    config = found / "config" if found else None
    quiet = config is None or not config.is_file() or QUIET.search(config.read_text(encoding="utf-8"))
    return None if quiet else found
