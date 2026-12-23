"""Replacing a changed desktop app by the published one of its version (`hz app doctor --fix`)."""

import subprocess
from collections.abc import Callable
from pathlib import Path

from heinzel import HeinzelError
from heinzel.heads import _desktop_kept
from heinzel.heads import _desktop_messages as say
from heinzel.heads._desktop_receipt import Receipt
from heinzel.heads._desktop_release import DesktopFlavor
from heinzel.heads._desktop_seal import ForeignAppError


def _problem(reason: str, why: Exception) -> say.Problem:
    """What a person reads: the advice has to fit why the published app could not be had."""
    from heinzel.heads._desktop_release import ReleaseGoneError  # noqa: PLC0415 - rc33 loads this file beside its own one

    if isinstance(why, (ReleaseGoneError, ForeignAppError)):
        return say.damaged_without_release(reason, why)
    if isinstance(why, OSError) or (type(why) is HeinzelError and isinstance(why.__cause__, OSError)):
        return say.damaged_without_network(reason, why)
    return say.kept_damaged(reason, why)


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
        raise DesktopInstallationError(say.not_repaired(reason, exc), _problem(reason, exc)) from exc
    if state == "deferred":
        msg = "Quit Heinzelmännchen before repairing the desktop app."
        raise DesktopInstallationError(msg, say.app_running(bundle.parent, command="doctor --fix"))
    _desktop_kept.forget()  # installed: nothing needs the download any more
    return say.installed_again(record.release, reason)
