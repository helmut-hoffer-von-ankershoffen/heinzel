"""What becomes of a copy that a dead update left: the installed hz is looked at first (ADR 0116).

Until somebody looks at the copy, a person may have installed hz again, with the very command hz names for a tool that
is broken. So the copy is not the truth just because it is there. The installed hz stays, and the copy goes, when it
starts and every one of its files is proven (ADR 0108). The copy goes back only over an hz that can't be proven.
"""

__lazy_modules__ = [
    "heinzel.modules.system.updater._announced",
    "heinzel.modules.system.updater._busy",
]

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from heinzel import HeinzelError
from heinzel._adapter_system import SYSTEM_CLOCK
from heinzel.kernel import Installation
from heinzel.kernel._install_source import PLUGIN_CHANGE
from heinzel.kernel._logging import log_event
from heinzel.modules.system.updater._announced import ToolSnapshot, environment_versions
from heinzel.modules.system.updater._busy import InstallationBusyError
from heinzel.services.core._remembered import remembered
from heinzel.services.install import _start_check

log = logging.getLogger(__name__)

STARTUP_PENDING = ".heinzel-startup-pending"
LONGEST = timedelta(days=1)
"""How long an hz that somebody else installed is waited for while nobody can be asked about it, such as offline."""


def settle_left_copy(installation: Installation, folder: Path, data: Path, now: datetime | None = None) -> bool:
    """Put the copy in `folder` back, or drop it because the installed hz is proven; whether it went back.

    A change of plugins never moves hz and has a rule of its own (`ToolSnapshot.recover_interrupted`). `data` is the
    data folder, which the proof reads the installed profile from. The caller holds the update lock.

    Raises:
        InstallationBusyError: If the installed hz is somebody else's and nobody can say yet; nothing was touched.
        HeinzelError: If the copy went back and can't be verified.
        OSError: If it can't be put back or removed; what is left of it stays.
    """
    folder = folder.parent.resolve() / folder.name
    copy = folder / "before-update"
    if copy.is_symlink() or not copy.is_dir() or (folder / PLUGIN_CHANGE).is_file():
        return ToolSnapshot.recover_interrupted(installation, folder)
    tool = installation.for_interrupted_update()
    snapshot = ToolSnapshot(tool.prefix, copy, folder / "after-update")
    installed, before, expected = _hz(tool.prefix), _hz(copy), snapshot.expected()
    proven, reason = _proven(tool, snapshot, data) if installed else (False, "no hz is installed")
    versions: dict[str, Any] = {"installed": installed, "expected": expected, "copy": before}
    if proven:
        snapshot.discard()
        log_event(log, "update.copy.dropped", level=logging.WARNING, **versions)
        return False
    if proven is None and installed not in {before, expected} and _recent(copy, now or SYSTEM_CLOCK.now()):
        msg = (
            f"An update that ended half way left a copy of hz {before}, and nobody can say yet whether the installed "
            f"hz {installed} is whole ({reason}). Nothing was changed; hz looks again by itself."
        )
        raise InstallationBusyError(msg)
    back = ToolSnapshot.recover_interrupted(installation, folder)
    log_event(log, "update.copy.put_back", level=logging.WARNING, reason=reason, **versions)
    return back


def _proven(tool: Installation, snapshot: ToolSnapshot, data: Path) -> tuple[bool | None, str]:
    """Whether the installed hz starts and is proven, and why not; None when a later look may find out."""
    start = _start_check.look(str(tool.prefix / "bin/python"))
    if start.version is None:
        return (False, "it doesn't start") if start.broken else (None, "it was still starting")
    if tool.repaired_startup_state_matches():
        return True, ""
    from heinzel.modules.system._startup_adoption import adopt  # noqa: PLC0415 - only for a copy

    state = snapshot.copy.parent.parent
    gates = {snapshot.copy, snapshot.aside, state / "daemon/mutation-pending.json", tool.prefix / STARTUP_PENDING}
    recorded = snapshot.recovery_content() is not None  # taken from a tool that matched its record
    result = adopt(tool, state, data, tolerated=frozenset(gates), recorded=recorded)
    return (None if result.undecided else result.adopted), result.reason


def _hz(tool: Path) -> str | None:
    """The version of hz in the tool folder, or in a copy of it; None when there is none to read."""
    try:
        return environment_versions(tool).get("heinzel")
    except (OSError, ValueError, TypeError, HeinzelError):
        return None


def _recent(copy: Path, now: datetime) -> bool:
    taken = remembered(datetime.fromtimestamp(copy.stat().st_mtime, UTC), now)
    return taken is not None and now - taken < LONGEST
