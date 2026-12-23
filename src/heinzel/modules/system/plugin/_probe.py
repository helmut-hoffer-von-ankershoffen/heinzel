"""Whether a plugin's GitHub repository can be read, asked the way uv would: `git ls-remote` with the same credentials.

A repository that was public when a plugin was added can later be private, renamed or deleted.
"""

__lazy_modules__ = ["heinzel.modules.system.plugin._sources"]

import subprocess
import sys
from urllib.parse import urlsplit

from heinzel._adapter_system import SYSTEM_RUNNER
from heinzel.kernel import subprocess_environment
from heinzel.modules.system.plugin._sources import git_credentials
from heinzel.ports import ProcessRunner

PROBE_SECONDS = 20.0
"""How long GitHub may take to say whether a repository can be read."""

_NETWORK = ("could not resolve host", "failed to connect", "couldn't connect", "timed out", "network is", "ssl", "tls")
_MISSING = ("repository not found", "not found", "404", "does not appear to be a git repository")
_REFUSED = ("authentication failed", "could not read username", "terminal prompts disabled", "403", "denied")
_NO_CREDENTIAL = "could not read username"
"""Git's words when no helper gave it a sign-in at all; a sign-in that is read and refused gets other words."""
_KEYCHAIN_CLOSED = ("user interaction is not allowed", "-25308")

SIGN_IN_UNREADABLE = "this session can't read the GitHub sign-in; run this in the hz app or in a terminal on that Mac"


def keepable(reason: str) -> bool:
    """Whether a reason lasts, so keeping the plugin helps: not the network's and not this session's."""
    return not reason.endswith("(network error)") and reason != SIGN_IN_UNREADABLE


def classify(output: str) -> str:
    """What git's error says about a repository, in plain words."""
    text = output.lower()
    if any(sign in text for sign in _NETWORK):
        return "GitHub couldn't be reached (network error)"
    if any(sign in text for sign in _REFUSED):
        return "GitHub refused access (the repository is private, or this account has no access to it)"
    if any(sign in text for sign in _MISSING):
        return "GitHub says there is no such repository (deleted, renamed or private, or no access to it)"
    return "git couldn't read the repository"


def _sign_in_closed(said: str, runner: ProcessRunner, environment: dict[str, str]) -> bool:
    """Whether no sign-in was read because macOS keeps the login keychain closed to this session (SSH).

    No token is asked for: git's own words tell that none came, launchctl which session this is.
    """
    text = said.lower()
    if _NO_CREDENTIAL not in text:
        return False
    if any(sign in text for sign in _KEYCHAIN_CLOSED):
        return True
    try:
        session = runner.run(["/bin/launchctl", "managername"], timeout=PROBE_SECONDS, env=environment)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return session.returncode == 0 and session.stdout.strip() not in ("", "Aqua")


def probe_github(url: str, runner: ProcessRunner = SYSTEM_RUNNER, platform: str = sys.platform) -> str | None:
    """Why the github.com repository at `url` can't be read; None when it can. Other hosts are not asked."""
    if urlsplit(url).hostname != "github.com":
        return None
    # The runner takes a complete environment: git needs HOME (its config, ssh keys) and PATH (git, gh, ssh).
    inherited = subprocess_environment()
    # An inherited askpass helper could open a GUI prompt; empty values turn every prompt off.
    quiet = {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_ASKPASS": "", "SSH_ASKPASS": ""}
    environment = inherited | git_credentials(inherited) | quiet
    environment.setdefault("GIT_SSH_COMMAND", "ssh -oBatchMode=yes")
    try:
        result = runner.run(["git", "ls-remote", "--quiet", url, "HEAD"], timeout=PROBE_SECONDS, env=environment)
    except subprocess.TimeoutExpired:
        return "GitHub didn't answer in time (network error)"
    except OSError:
        return None  # no git here: the install says what is missing
    if result.returncode == 0:
        return None
    if platform == "darwin" and _sign_in_closed(result.stderr, runner, environment):
        return SIGN_IN_UNREADABLE
    return classify(result.stderr)
