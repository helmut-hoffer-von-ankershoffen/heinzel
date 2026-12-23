"""Updating a plugin that was installed from a checkout on this machine (ADR 0116, amended).

Automatic updates never touch these plugins. A person may: the checkout is fetched and fast-forwarded when that
loses nothing, then the plugin is installed again from it. Every refusal says why and how to fix it.
"""

import shlex
import shutil
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

from heinzel.kernel import subprocess_environment

READ_TIMEOUT = 10
"""Seconds git may take to read the checkout."""
FETCH_TIMEOUT = 120
"""Seconds git may take to fetch from the remote."""


@dataclass(frozen=True, slots=True)
class Blocked:
    """Why a checkout can't be updated, and the command or step that fixes it."""

    reason: str
    fix: str


@dataclass(frozen=True, slots=True)
class Ready:
    """A clean checkout on a branch that tracks a remote branch."""

    branch: str
    upstream: str
    remote: str
    head: str


def git(
    repository: Path, *arguments: str, timeout: int = READ_TIMEOUT, environment: Mapping[str, str] | None = None
) -> str:
    """Run git in `repository` without a shell and return its output.

    Raises:
        LookupError: If git answers with an error; its words are the message.
        OSError: If git can't be run or takes too long.
    """
    env = (
        dict(environment)
        if environment is not None
        else {k: v for k, v in subprocess_environment().items() if not k.startswith("GIT_")}
    )
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        result = subprocess.run(  # noqa: S603 - resolved git, argument list, no shell
            [shutil.which("git") or "git", "-C", str(repository), *arguments],
            capture_output=True,
            check=False,
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        msg = f"git {arguments[0]} timed out"
        raise OSError(msg) from exc
    if result.returncode != 0:
        raise LookupError(result.stderr.decode(errors="replace").strip() or f"git {arguments[0]} failed")
    return result.stdout.decode(errors="replace").strip()


class _Refusal(Exception):  # noqa: N818 - a refusal is an answer, not an error
    """Carries the `Blocked` answer out of the checks."""

    def __init__(self, reason: str, fix: str) -> None:
        super().__init__(reason)
        self.blocked = Blocked(reason, fix)


def _stop(reason: str, fix: str) -> NoReturn:
    raise _Refusal(reason, fix)


def inspect(path: Path) -> Ready | Blocked:
    """Whether the checkout at `path` can be fast-forwarded without losing anything; nothing is changed."""
    here = f"git -C {shlex.quote(str(path))}"
    try:
        return _inspect(path, here)
    except _Refusal as refusal:
        return refusal.blocked
    except LookupError as exc:
        return Blocked(f"{path} can't be read as a git checkout ({exc}).", f"Look at it: {here} status")
    except OSError as exc:
        return Blocked(f"Git could not read {path} ({exc}).", "Try again; if it repeats, run git there by hand.")


def _inspect(path: Path, here: str) -> Ready:
    if not path.is_dir():
        _stop(
            f"The checkout {path} is gone.",
            "Put it back, or install the plugin again from its new place: `hz system plugin add PATH`.",
        )
    git(path, "rev-parse", "--is-inside-work-tree")
    if git(path, "status", "--porcelain", "--untracked-files=no"):
        _stop(f"The checkout {path} has uncommitted changes.", f"Commit or stash them: {here} status")
    try:
        branch = git(path, "symbolic-ref", "--quiet", "--short", "HEAD")
    except LookupError:
        _stop(
            f"The checkout {path} is on a detached HEAD, with no branch to update.",
            f"Check out the branch it follows, e.g. {here} switch main",
        )
    try:
        upstream = git(path, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}")
        remote = git(path, "config", "--get", f"branch.{branch}.remote")
    except LookupError:
        _stop(
            f"The branch {branch} of {path} tracks no remote branch, so there is nothing to update from.",
            f"Name one: {here} branch --set-upstream-to=origin/{branch} {branch}",
        )
    return Ready(branch, upstream, remote, git(path, "rev-parse", "HEAD"))


def advance(path: Path, ready: Ready, environment: Mapping[str, str]) -> str | Blocked:
    """Fetch the remote and fast-forward the branch; the new HEAD commit, or why that is not possible."""
    here = f"git -C {shlex.quote(str(path))}"
    try:
        git(path, "fetch", "--quiet", ready.remote, timeout=FETCH_TIMEOUT, environment=environment)
    except (LookupError, OSError) as exc:
        return Blocked(
            f"Fetching {ready.remote} failed: {str(exc)[:200]}",
            f"Check the network and your access, or run {here} fetch",
        )
    try:
        git(path, "merge", "--ff-only", "--quiet", ready.upstream)
        return git(path, "rev-parse", "HEAD")
    except LookupError:
        return Blocked(
            f"The branch {ready.branch} and {ready.upstream} have diverged; it can't be fast-forwarded.",
            f"Bring them together yourself, e.g. {here} pull --rebase",
        )
    except OSError as exc:
        return Blocked(f"Git could not update {path} ({exc}).", f"Run it by hand: {here} merge --ff-only")
