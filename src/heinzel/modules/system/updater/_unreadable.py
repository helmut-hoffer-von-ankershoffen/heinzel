"""Plugins whose GitHub repository can't be read, and the ones the user keeps at their installed version.

A repository that was public when a plugin was added can later be private, renamed or deleted. Whether it can be read
is asked the way uv would read it, `git ls-remote` with the same credentials. The user's choice to keep a plugin as it
is lives in `kept-plugins.json` in the state folder: while it is there, nothing asks the plugin's repository and every
update installs the plugin from its own installed files (`_repack`).
"""

__lazy_modules__ = ["heinzel.modules.system.plugin._sources"]

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit

from packaging.utils import canonicalize_name

from heinzel._adapter_system import SYSTEM_RUNNER
from heinzel.kernel import CorePin, private_write, subprocess_environment
from heinzel.modules.system.plugin._sources import git_credentials
from heinzel.ports import ProcessRunner

PROBE_SECONDS = 20.0
"""How long GitHub may take to say whether a repository can be read."""
KEPT_FILE = "kept-plugins.json"
KEEP_COMMAND = "hz system keep"

type Probe = Callable[[str], str | None]
"""Why the repository at a git URL can't be read, in plain words; None when it can, or when it isn't asked."""

_NETWORK = ("could not resolve host", "failed to connect", "couldn't connect", "timed out", "network is", "ssl", "tls")
_MISSING = ("repository not found", "not found", "404", "does not appear to be a git repository")
_REFUSED = ("authentication failed", "could not read username", "terminal prompts disabled", "403", "denied")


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


def probe_github(url: str, runner: ProcessRunner = SYSTEM_RUNNER) -> str | None:
    """Why the github.com repository at `url` can't be read; None when it can. Other hosts are not asked."""
    if urlsplit(url).hostname != "github.com":
        return None
    environment = git_credentials(subprocess_environment()) | {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    environment.setdefault("GIT_SSH_COMMAND", "ssh -oBatchMode=yes")
    try:
        result = runner.run(["git", "ls-remote", "--quiet", url, "HEAD"], timeout=PROBE_SECONDS, env=environment)
    except subprocess.TimeoutExpired:
        return "GitHub didn't answer in time (network error)"
    except OSError:
        return None  # no git here: the install says what is missing
    return None if result.returncode == 0 else classify(result.stderr)


def unreadable(pins: list[CorePin], probe: Probe | None, skip: frozenset[str] = frozenset()) -> dict[str, str]:
    """Each plugin from git whose repository can't be read, with why; those in `skip` are not asked."""
    found: dict[str, str] = {}
    asked: dict[str, str | None] = {}  # plugins often share one repository
    for pin in pins:
        name = str(canonicalize_name(pin.name.partition("[")[0]))
        if probe is None or pin.git is None or name in skip:
            continue
        if pin.git not in asked:
            asked[pin.git] = probe(pin.git)
        if (reason := asked[pin.git]) is not None:
            found[name] = reason
    return found


def refusal(found: dict[str, str]) -> str:
    """Why an update that was not told to skip these plugins stops, and how to tell it."""
    lines = [f"Can't read the repository of {name}: {reason}." for name, reason in sorted(found.items())]
    skip = " ".join(f"--skip {name}" for name in sorted(found))
    keep = " && ".join(f"{KEEP_COMMAND} {name}" for name in sorted(found))
    return "\n".join(
        [
            *lines,
            "Nothing was changed.",
            f"To update everything else and keep the installed version, this once: hz system update {skip}",
            f"To keep it for every update, automatic ones too: {keep}",
            "In the app: Updates, Review update details, then Skip.",
        ]
    )


@dataclass(frozen=True)
class KeptPlugins:
    """The plugins the user keeps at their installed version, by name, each with the repository it came from."""

    folder: Path | None
    """The state folder; none keeps nothing."""

    def read(self) -> dict[str, str]:
        """Name to repository URL; empty when nothing is kept or the file can't be read (an update then asks)."""
        if self.folder is None:
            return {}
        try:
            data: object = json.loads((self.folder / KEPT_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        return {
            n: u for n, u in cast("dict[object, object]", data).items() if isinstance(n, str) and isinstance(u, str)
        }

    def names(self, pins: list[CorePin]) -> frozenset[str]:
        """The installed plugins the choice applies to: still installed from the repository it was made for."""
        kept = self.read()
        return frozenset(
            name
            for pin in pins
            if pin.git is not None and kept.get(name := str(canonicalize_name(pin.name.partition("[")[0]))) == pin.git
        )

    def write(self, kept: dict[str, str]) -> None:
        """Save the choices.

        Raises:
            OSError: If the state folder can't be written.
        """
        if self.folder is not None:
            private_write(self.folder / KEPT_FILE, json.dumps(kept, indent=2, sort_keys=True) + "\n")
