"""The release tags of a public github.com repository, read anonymously by `git ls-remote` (ADR 0137).

git's smart HTTP has no per-address hourly limit like the anonymous REST API's 60 requests, which every Mac behind one
router shares. Asked without a token, a credential helper or any of the user's git configuration.
"""

import shutil
import subprocess
import urllib.parse
from typing import Any

from heinzel.kernel import subprocess_environment

ANONYMOUS_GIT = {
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_ASKPASS": "",
    "SSH_ASKPASS": "",
}
"""git without the user's configuration, credential helpers, URL rewrites or prompts: a public repository only."""
_OBJECT_LENGTH = 40


def ls_remote(owner: str, repository: str, pattern: str, timeout: float) -> list[tuple[str, str]]:
    """The refs matching `pattern` of a public github.com repository with their objects, `^{}` lines included.

    The seam tests fake.

    Raises:
        OSError: If git is missing, the repository can't be read anonymously, or it takes too long.
    """
    git = shutil.which("git")
    if git is None:
        msg = "git is not installed"
        raise OSError(msg)
    url = f"https://github.com/{urllib.parse.quote(owner)}/{urllib.parse.quote(repository)}.git"
    try:
        result = subprocess.run(  # noqa: S603 - resolved git, fixed arguments, no shell
            [git, "-c", "credential.helper=", "ls-remote", "--tags", "--", url, pattern],
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
            env=subprocess_environment() | ANONYMOUS_GIT,
        )
    except subprocess.TimeoutExpired as exc:
        msg = f"git ls-remote {url} timed out"
        raise OSError(msg) from exc
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or f"git ls-remote {url} failed")
    pairs: list[tuple[str, str]] = []
    for line in result.stdout.splitlines():
        sha, _, ref = line.partition("\t")
        if len(sha) == _OBJECT_LENGTH and all(c in "0123456789abcdef" for c in sha) and ref:
            pairs.append((ref, sha))
    return pairs


def listed(pairs: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """`git ls-remote` pairs in the REST API's `matching-refs` shape: an annotated tag names its tag object."""
    peeled = {ref.removesuffix("^{}") for ref, _ in pairs if ref.endswith("^{}")}
    return [
        {"ref": ref, "object": {"type": "tag" if ref in peeled else "commit", "sha": sha}}
        for ref, sha in sorted(pairs)
        if not ref.endswith("^{}")
    ]


def named(pairs: list[tuple[str, str]], ref: str) -> str | None:
    """The commit `ref` names in `git ls-remote` pairs: the peeled one of an annotated tag; None without the tag."""
    found = dict(pairs)
    return found.get(f"{ref}^{{}}") or found.get(ref)


def repository(base: str) -> tuple[str, str]:
    """Owner and repository of a GitHub API path made by `_plugin_releases._base`."""
    _, owner, repository = base.split("/")
    return urllib.parse.unquote(owner), urllib.parse.unquote(repository)
