"""The release tags of the maintainer's github.com repositories, read anonymously by `git ls-remote` (ADR 0137).

git's smart HTTP has no per-address hourly limit like the anonymous REST API's 60 requests, which every Mac behind one
router shares. git runs with nothing of the user's: an environment built from an allow-list (no `GIT_*` variable of the
caller), a fresh empty home and working folder (no `.gitconfig`, `.netrc` or repository configuration), no system or
global configuration, no credential helper, no prompt, and https as the only protocol. It asks only the https URL of a
first-party repository, for release tag names only.
"""

import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
from typing import Any

REPOSITORIES = frozenset(
    {("helmut-hoffer-von-ankershoffen", "heinzel"), ("helmut-hoffer-von-ankershoffen", "heinzel-plugins")}
)
"""The only repositories git is asked about; the same as `_plugin_releases.FIRST_PARTY` (a test holds them equal)."""
OWNER_REPOSITORIES = REPOSITORIES | frozenset(
    {("helmut-hoffer-von-ankershoffen", "heinzel-media"), ("helmut-hoffer-von-ankershoffen", "heinzel-acme")}
)
"""The maintainer's repositories whose tagged plugin releases install at once on edge, as GitHub owner and name,
matched whole (never by prefix): the first-party ones and the maintainer's own plugin repositories (ADR 0137, 18 Dec).
A plugin followed from any other repository waits the minimum age on edge too."""
PATTERN = re.compile(r"refs/tags/[A-Za-z0-9][A-Za-z0-9_.-]*/v(\*|\d[\dA-Za-z.+-]*)", re.ASCII)
"""A release tag pattern: `refs/tags/<distribution>/v*` or one exact `refs/tags/<distribution>/vX.Y.Z`."""
REF = re.compile(r"refs/tags/[A-Za-z0-9][A-Za-z0-9_.-]*/v\d[\dA-Za-z.+-]*(\^\{\})?", re.ASCII)
"""A release tag in git's answer, or its peeled line; anything else in the answer is dropped."""
OBJECT = re.compile(r"[0-9a-f]{40}")
PASSED = ("PATH", "LANG", "LC_ALL", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy", "NO_PROXY", "no_proxy")
"""The only variables of the caller's environment git sees: where programs are, the language, the proxy."""


def environment(home: str) -> dict[str, str]:
    """Git's whole environment: the `PASSED` variables, `home` for HOME, and no configuration, credentials or prompt."""
    kept = {name: value for name in PASSED if (value := os.environ.get(name)) is not None}
    return kept | {
        "HOME": home,
        "XDG_CONFIG_HOME": home,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CEILING_DIRECTORIES": home,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": "https",
    }


def ls_remote(owner: str, repository: str, pattern: str, timeout: float) -> list[tuple[str, str]]:
    """The release tags matching `pattern` of a first-party github.com repository with their objects, `^{}` included.

    The seam tests fake.

    Raises:
        OSError: If the repository is no first-party one, the pattern no release tag pattern, git is missing, the
            repository can't be read anonymously over https, or it takes too long.
    """
    if (owner, repository) not in REPOSITORIES or not PATTERN.fullmatch(pattern):
        msg = f"git is asked only for release tags of first-party repositories, not {owner}/{repository} {pattern}"
        raise OSError(msg)
    git = shutil.which("git")
    if git is None:
        msg = "git is not installed"
        raise OSError(msg)
    url = f"https://github.com/{urllib.parse.quote(owner, safe='')}/{urllib.parse.quote(repository, safe='')}.git"
    command = [git, "-c", "protocol.allow=never", "-c", "protocol.https.allow=always", "-c", "credential.helper="]
    with tempfile.TemporaryDirectory(prefix="hz-git-") as home:
        try:
            result = subprocess.run(  # noqa: S603 - resolved git with fixed arguments and no shell
                [*command, "ls-remote", "--tags", "--", url, pattern],
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout,
                env=environment(home),
                cwd=home,
            )
        except subprocess.TimeoutExpired as exc:
            msg = f"git ls-remote {url} timed out"
            raise OSError(msg) from exc
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or f"git ls-remote {url} failed")
    pairs: list[tuple[str, str]] = []
    for line in result.stdout.splitlines():
        sha, _, ref = line.partition("\t")
        if OBJECT.fullmatch(sha) and REF.fullmatch(ref):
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


def owned(
    repository: tuple[str, str] | None,
    *,
    allowed: frozenset[tuple[str, str]] = OWNER_REPOSITORIES,
) -> bool:
    """Match an already parsed GitHub owner and repository by ASCII spelling, ignoring case."""
    if repository is None:
        return False
    owner, name = repository
    # PluginSource.github has already removed the clone URL's .git suffix.
    return owner.isascii() and name.isascii() and (owner.lower(), name.lower()) in allowed
