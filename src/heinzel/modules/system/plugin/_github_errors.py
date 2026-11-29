"""Why GitHub answered 404 for a plugin repository: gh missing, gh signed out, or no access (bead t678)."""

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
