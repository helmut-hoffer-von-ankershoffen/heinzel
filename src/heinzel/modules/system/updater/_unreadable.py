"""Plugins whose GitHub repository can't be read, and the ones the user keeps at their installed version.

A repository that was public when a plugin was added can later be private, renamed or deleted. Whether it can be read
is asked by the plugin module's probe (`plugin._probe`). The user's choice to keep a plugin as it
is lives in `kept-plugins.json` in the state folder: while it is there, nothing asks the plugin's repository and every
update installs the plugin from its own installed files (`_repack`).
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from packaging.utils import canonicalize_name

from heinzel.kernel import CorePin, private_write

KEPT_FILE = "kept-plugins.json"
KEEP_COMMAND = "hz system keep"

type Probe = Callable[[str], str | None]
"""Why the repository at a git URL can't be read, in plain words; None when it can, or when it isn't asked."""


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
