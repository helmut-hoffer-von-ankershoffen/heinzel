"""Whether uv can find what is announced, asked before anything is changed (lqgqx, ADR 0116)."""

__lazy_modules__ = [
    "heinzel.modules.system.updater._download",
    "heinzel.modules.system.updater._update_rules",
]

import sys
import tempfile
from pathlib import Path

from heinzel import HeinzelError
from heinzel.kernel import Installation, subprocess_environment
from heinzel.modules.system.updater._announced import Announcement
from heinzel.modules.system.updater._download import not_downloaded
from heinzel.modules.system.updater._update_rules import stamp


def index_releases(announced: Announcement, core: str = "") -> list[str]:
    """The announced releases uv takes from the package index (`name==version`); `core`: hz's requirement, if known."""
    plugins = [f"{name}=={v}" for name, v in announced.plugins.items() if name not in announced.plugin_commits]
    return ([f"heinzel=={announced.core}"] if announced.core and "@" not in core else []) + plugins


def cut_offs(announced: Announcement) -> list[str]:
    """The arguments of uv for how new a file may be: in general, for hz, and for each plugin that installs at once."""
    moments = dict(sorted(announced.exclude_newer_plugins.items()))
    if announced.exclude_newer_core is not None:
        moments = {"heinzel": announced.exclude_newer_core} | moments
    general = [] if announced.exclude_newer is None else ["--exclude-newer", stamp(announced.exclude_newer)]
    return general + [part for n, at in moments.items() for part in ("--exclude-newer-package", f"{n}={stamp(at)}")]


def require_there(installation: Installation, announced: Announcement, core: str) -> None:
    """Ask uv, past its cache, whether it finds each announced release of the package index; nothing is changed.

    `uv pip compile` reads no environment. A dry run of an install does, and leaves a lock file in the tool folder that
    anybody may write, which the folder's own check then refuses. Any other answer is the install's to judge.

    It asks from a folder of its own. `uv pip` takes the index from a `pyproject.toml` or `uv.toml` around the folder it
    runs in, `uv tool install` doesn't: in a project with its own index the look then asked another one than the install
    and never found hz. An index in the person's or the computer's uv settings counts for both, so those are read.

    Raises:
        DownloadFailedError: If the index wasn't reached, or doesn't list one of them yet (`NotThereYetError`).
    """
    releases = index_releases(announced, core)
    if not releases:
        return
    with tempfile.TemporaryDirectory(prefix="hz-look-") as folder:
        wanted = Path(folder, "announced.txt")
        wanted.write_text("\n".join(releases) + "\n", encoding="utf-8")
        command = [installation.uv, "pip", "compile", str(wanted), "--no-deps", "--no-header", "--no-build"]
        command += ["--directory", folder, "--python", sys.executable, *cut_offs(announced)]
        for release in releases:
            command += ["--refresh-package", release.split("==", 1)[0]]
        try:
            found = installation.attempt(command, "Looking for the announced versions", subprocess_environment())
        except OSError:  # uv can't be started: the install says so
            return
    if found.returncode and (why := not_downloaded(HeinzelError(found.stderr), releases)) is not None:
        raise why
