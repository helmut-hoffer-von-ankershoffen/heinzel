"""Replacing a changed desktop app by the published one of its version (`hz app doctor --fix`)."""

import subprocess
from collections.abc import Callable
from pathlib import Path

from heinzel import HeinzelError
from heinzel.heads import _desktop_messages as say
from heinzel.heads._desktop_receipt import Receipt
from heinzel.heads._desktop_release import DesktopFlavor


def install_again(install: Callable[..., str], bundle: Path, config: Path, record: Receipt, reason: str) -> str:
    """Let the installer's `install` put the recorded version there again, checked like every install.

    Returns:
        The line that says what was wrong and what was done.

    Raises:
        DesktopInstallationError: If the app is open or can't be had; the present one is unchanged then.
    """
    from heinzel.heads._desktop_installation import DesktopInstallationError  # noqa: PLC0415 - it imports this module

    try:
        state = install(
            record.release,
            Path(record.executable),
            bundle,
            config,
            record,
            keep_quarantine=False,
            flavor=DesktopFlavor(record.flavor),
            repair=True,
        )
    except (HeinzelError, OSError, subprocess.SubprocessError) as exc:
        raise DesktopInstallationError(say.not_repaired(reason, exc), say.kept_damaged(reason, exc)) from exc
    if state == "deferred":
        msg = "Quit Heinzelmännchen before repairing the desktop app."
        raise DesktopInstallationError(msg, say.app_running(bundle.parent, command="doctor --fix"))
    return say.installed_again(record.release, reason)
