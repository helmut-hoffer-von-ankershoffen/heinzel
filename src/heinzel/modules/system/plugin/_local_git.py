"""Reading a plugin's git repository on this machine, with git alone."""

import base64
import re
import shlex
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from heinzel import HeinzelError
from heinzel.kernel import subprocess_environment

TIMEOUT = 10
"""Seconds git may take for one read."""
LOCAL_BASE = "local"
"""The `base` of the paths `local_getter` answers, in the place of `repos/<owner>/<repository>`."""
CONTENTS = re.compile(r"^local/contents/(?P<path>[^?]*)\?ref=(?P<ref>[0-9a-f]{40,64})$")


def _run_git(repository: Path, *arguments: str) -> bytes:
    """Run git in `repository` without a shell; a failure raises `LookupError` (nothing there) or `OSError`.

    Raises:
        LookupError: If git answers with an error: the revision, path or repository isn't there.
        OSError: If git can't be run or takes too long.
    """
    try:
        result = subprocess.run(  # noqa: S603 - resolved git, argument list, no shell
            [shutil.which("git") or "git", "-C", str(repository), *arguments],
            capture_output=True,
            check=False,
            timeout=TIMEOUT,
            env={k: v for k, v in subprocess_environment().items() if not k.startswith("GIT_")},
        )
    except subprocess.TimeoutExpired as exc:
        msg = f"git {arguments[0]} timed out"
        raise OSError(msg) from exc
    if result.returncode != 0:
        raise LookupError(result.stderr.decode(errors="replace").strip() or f"git {arguments[0]} failed")
    return result.stdout


def local_getter(repository: Path) -> Callable[[str], Any]:
    """Answers what `github_project_at` asks of GitHub's contents API from a local repository, with git.

    Only `local/contents/<path>?ref=<full commit>` is answered: a file as `{type, content}` (base64), a directory as
    its entries. Anything else, or a path git doesn't know at that commit, raises `LookupError`.
    """

    def get(path: str) -> Any:  # noqa: ANN401 - free-form JSON
        match = CONTENTS.match(path)
        if match is None:
            msg = f"not found: {path}"
            raise LookupError(msg)
        where, ref = unquote(match["path"]).strip("/"), match["ref"]
        if any(part in {"", ".", ".."} for part in where.split("/")) and where:  # a plain path, never an escape
            msg = f"not found: {path}"
            raise LookupError(msg)
        if where.endswith(".toml"):
            body = _run_git(repository, "show", f"{ref}:{where}")
            return {"type": "file", "content": base64.b64encode(body).decode()}
        listing = _run_git(repository, "ls-tree", "-z", f"{ref}:{where}")
        entries = [item.split(b"\t", 1) for item in listing.split(b"\0") if item]
        return [
            {"name": name.decode(errors="replace"), "type": "dir" if meta.split()[1] == b"tree" else "file"}
            for meta, name in entries
        ]

    return get


def local_revision(repository: Path, ref: str | None) -> str:
    """The commit `ref` (else HEAD) names in a repository on this machine.

    Raises:
        HeinzelError: If the repository has no commit yet, or no commit has that ref.
        OSError: If git can't be run.
    """

    def commit(name: str) -> str | None:
        try:  # `--quiet` prints nothing when there is no such commit, so what is wrong is said here
            return _run_git(repository, "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}").decode().strip()
        except LookupError:
            return None

    if (found := commit(ref or "HEAD")) is not None:
        return found
    if commit("HEAD") is None and not _run_git(repository, "for-each-ref", "--count=1"):
        git = f"git -C {shlex.quote(str(repository))}"
        why = (
            "it has no commit yet, and a plugin is installed from a commit. Commit first: "
            f'{git} add -A && {git} commit -m "first"'
        )
    elif ref is not None:
        why = f"it has no commit, branch or tag named {ref!r}. Name one that exists, or leave out @{ref}."
    else:
        why = f"it has no commit checked out. Check out a branch, or name one: {repository}@BRANCH."
    msg = f"Can't read {repository}: {why}"
    raise HeinzelError(msg)
