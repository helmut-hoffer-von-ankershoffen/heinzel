"""Why GitHub answered 404 for a plugin repository: gh missing, gh signed out, or no access (bead t678).

And what to do when `gh api` itself is too slow to answer (f2h7w).
"""

import subprocess
from collections.abc import Callable
from typing import Any

UNKNOWN_HINT = "for a private repository, sign in with `gh auth login`."
GH_MISSING_HINT = (
    "gh isn't installed, so only public repositories can be read; for a private one install gh and run `gh auth login`."
)
GH_SIGNED_OUT_HINT = (
    "gh isn't signed in, so only public repositories can be read; for a private one run `gh auth login`."
)
GH_NO_ACCESS_HINT = "gh is signed in, but that account has no access to this repository, or it doesn't exist."


class GitHubNotFoundError(LookupError):
    """GitHub answered 404; `hint` names why: gh missing, gh not signed in, or gh signed in without access."""

    def __init__(self, message: str, hint: str) -> None:
        super().__init__(message)
        self.hint = hint


def after_slow_gh(path: str, direct: Callable[[str], Any], slow: subprocess.TimeoutExpired) -> Any:  # noqa: ANN401
    """What one direct request answers when `gh api` timed out (a Mac that just woke): a public repository (f2h7w).

    Raises:
        OSError: gh's own timeout, when the direct request can't answer either (a private repository, no network).
    """
    try:
        return direct(path)
    except Exception:  # noqa: BLE001 - the fallback's own failure is not the reason
        msg = f"gh api {path} timed out"
        raise OSError(msg) from slow
