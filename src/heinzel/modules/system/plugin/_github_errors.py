"""Why GitHub answered 404 for a plugin repository: gh missing, gh signed out, or no access (bead t678).

And what to do when `gh api` itself is too slow to answer (f2h7w).
"""

__lazy_modules__ = ["heinzel.modules.system._github"]

import subprocess
import urllib.error
from collections.abc import Callable

from heinzel.modules.system._github import RateLimitedError

UNKNOWN_HINT = "for a private repository, sign in with `gh auth login`."
GH_MISSING_HINT = (
    "gh isn't installed, so only public repositories can be read; for a private one install gh and run `gh auth login`."
)
GH_SIGNED_OUT_HINT = (
    "gh isn't signed in, so only public repositories can be read; for a private one run `gh auth login`."
)
GH_NO_ACCESS_HINT = "gh is signed in, but that account has no access to this repository, or it doesn't exist."


class GitHubNotFoundError(LookupError):
    """GitHub answered 404; `hint` names why: what to check for a private repository."""

    def __init__(self, message: str, hint: str) -> None:
        super().__init__(message)
        self.hint = hint


def after_slow_gh[T](
    path: str, direct: Callable[[str, str], T], slow: subprocess.TimeoutExpired, *, authenticated: bool
) -> T:
    """Ask HTTPS once after a gh timeout, keeping GitHub's answer and its rate-limit information.

    Raises:
        GitHubNotFoundError: A request with the configured token returned 404.
        RateLimitedError: GitHub reported that the request limit was reached.
        urllib.error.HTTPError: GitHub returned another HTTP error.
        OSError: Neither transport answered, or anonymous HTTPS cannot establish whether a private repo exists.
    """
    hint = (
        "for a private repository, check the configured token's access."
        if authenticated
        else "an anonymous request cannot check access to a private repository."
    )
    try:
        return direct(path, hint)
    except GitHubNotFoundError as exc:
        if authenticated:
            raise
        # The updater treats a lookup miss as missing news. Keep the last news until gh can answer.
        msg = f"gh api {path} timed out. HTTPS returned 404, but {hint}"
        raise OSError(msg) from exc
    except (RateLimitedError, urllib.error.HTTPError):
        raise
    except OSError:
        msg = f"gh api {path} timed out"
        raise OSError(msg) from slow
