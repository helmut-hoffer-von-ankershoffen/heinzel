"""Closing the open app for its update: as late as possible, and only over when its processes are really gone.

A quitting process is no longer listed by name for a moment before it is gone, and the installer, which never replaces
an app on a guess, then still counts the app as in use. On 22 December (bead bc8p1) the installer asked in that moment,
gave up, and the old app was opened again. So the app is asked to quit only once its replacement is downloaded and
verified, and the swap waits until nothing runs from the bundle.
"""

import os
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from heinzel import HeinzelError
from heinzel.heads import _desktop_kept
from heinzel.heads import _desktop_messages as say
from heinzel.heads import _desktop_seal as seal
from heinzel.heads import _desktop_widget as widget
from heinzel.heads._desktop_log import step
from heinzel.heads._desktop_release import DesktopFlavor
from heinzel.heads._desktop_report import Reporter
from heinzel.kernel._desktop_isolation import desktop_isolated


class Closing(Protocol):
    """How the installer closes the open app once its replacement is verified; False defers the install."""

    archive: Path | None
    """The release, when it was already downloaded and verified (`verified_archive`)."""

    def __call__(self, bundle: Path) -> bool:
        """Close the app at `bundle`."""
        ...


ENDED_SECONDS = 15.0
"""How long the processes of an app that quit may take to end; then the install is deferred."""
_ENDED_POLL_SECONDS = 0.1


def ended(
    bundle: Path,
    *,
    wait: float = ENDED_SECONDS,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Wait until nothing but the native app's own widgets runs from `bundle`; False if something still does."""
    with step("install", "ended", path=str(bundle)) as result:
        deadline = clock() + wait
        while widget.in_use(bundle) and not widget.can_stage(bundle):
            if clock() >= deadline:
                result["outcome"] = "running"
                return False
            sleep(_ENDED_POLL_SECONDS)
        result["outcome"] = "gone"
        return True


def own_copy_open(bundle: Path) -> bool:
    """Whether this account has the app open; another account's session may run the same bundle."""
    if desktop_isolated():
        return False
    result = subprocess.run(["/bin/ps", "-ww", "-axo", "uid=,comm="], check=True, stdout=subprocess.PIPE, timeout=10)
    widgets = os.fsencode(bundle / widget.WIDGET_EXECUTABLE)
    for line in result.stdout.splitlines():
        uid, _, path = line.strip().partition(b" ")
        inside = path.lstrip().startswith(os.fsencode(bundle) + b"/") and path.strip() != widgets
        if inside and uid == str(os.getuid()).encode():
            return True
    return False


def closes_late(home: Path | None = None) -> bool:
    """Whether the installer itself can close the open app at the end, when its replacement is ready.

    Not when an interrupted install must be recovered first, and not for an app hz has no record of, which the
    installer moves to the Trash first. Those are closed before it runs, after `verified_archive`.
    """
    from heinzel.heads import _desktop_installation as installer  # noqa: PLC0415 - only once an app is to be closed

    config = (home or Path.home()) / ".config" / "heinzel"
    return installer.desktop_installed(home) is not None and not os.path.lexists(
        config / installer.INSTALLATION_JOURNAL
    )


def verified_archive(version: str, directory: Path, reporter: Reporter, _asked: str | None = None) -> Path:
    """Download the release into the private `directory` and check the app in it, before any open app is closed.

    `_asked` is the flavor the web server of an older hz still names; a Mac gets the native app.

    Raises:
        HeinzelError: If the release can't be had or is not the expected app.
    """
    from heinzel.heads import _desktop_installation as installer  # noqa: PLC0415 - only once an app is to be closed

    # The installer's own names, so what replaces them there (a test) is used here too.
    fetch, extract = installer.fetch_archive, installer.extract_bundle  # type: ignore[attr-defined]
    archive: Path = fetch(version, directory, reporter, flavor=DesktopFlavor.NATIVE)
    expanded = directory / "expanded"
    expanded.mkdir(mode=0o700)
    try:
        with reporter.phase(say.EXTRACT):
            candidate = extract(archive, expanded)
        with reporter.phase(say.CHECK_BUNDLE):
            installer.verify_installed_bundle(candidate, version, DesktopFlavor.NATIVE)
        with reporter.phase(say.CHECK_SEAL):
            seal.require_download(candidate)
    except HeinzelError:
        _desktop_kept.forget()  # refused: the same file would be refused again, and it must not count as ready
        raise
    installer.runs_here(candidate)  # not accepted then, but kept: the file is right, this Mac is too old for it
    _desktop_kept.accept(version, DesktopFlavor.NATIVE)
    shutil.rmtree(expanded)
    return archive
