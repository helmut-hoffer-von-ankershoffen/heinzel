"""What the background repair (`hz system doctor heal`) left for the daemon's status: its last repair and a block.

The doctor writes `self-heal.json` in the daemon's state folder; the daemon only reads the two facts its status item
shows, so neither module imports the other. A file that can't be read shows nothing: the note is quiet by design.
"""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._manager_commands",
]

import json
import sys
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, cast

from heinzel import HeinzelError
from heinzel._adapter_system import SYSTEM_RUNNER
from heinzel.kernel import private_read
from heinzel.modules.system.daemon._manager_commands import LOGIN_ITEMS, LOGIN_ITEMS_PANE
from heinzel.modules.system.daemon._models import BackgroundSettings, DaemonStatus

if TYPE_CHECKING:
    from heinzel.modules.system.daemon._idle import Repair

STATE = "self-heal.json"
WATCHED = timedelta(minutes=15)
"""The repair asks every 5 minutes (`system.doctor`): one that has not looked for this long isn't running."""


def with_note(status: DaemonStatus, folder: Path) -> DaemonStatus:
    """`status` with the last automatic repair and, while macOS or the organization blocks it, the settings page."""
    data = _note(folder)
    if data is None or not status.installed:
        return status
    repaired = _moment(data.get("repaired_at"))
    blocked = (
        LOGIN_ITEMS_PANE if data.get("blocked") is True and data.get("settings_page") == LOGIN_ITEMS_PANE else None
    )
    return status.model_copy(update={"repaired_at": repaired, "blocked_page": blocked})


def background_repair(folder: Path, now: datetime) -> "Repair | None":
    """What the background repair does about a stopped daemon: it tries, it failed, or only the person can allow it.

    After one that failed the next is up to six hours away, so that is no longer mending itself. None when none has
    looked lately: a development checkout, or neither the web server nor the Mac app runs.
    """
    data = _note(folder)
    looked = None if data is None else _moment(data.get("checked_at"))
    if data is None or looked is None or looked.tzinfo is None or now - looked > WATCHED:
        return None
    if data.get("blocked") is True:
        return "blocked"
    return "failed" if data.get("failures") else "tries"


def _note(folder: Path) -> dict[str, object] | None:
    try:
        loaded: object = json.loads(private_read(folder / STATE))
    except (OSError, ValueError, HeinzelError):
        return None
    return cast("dict[str, object]", loaded) if isinstance(loaded, dict) else None


def _moment(value: object) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if isinstance(value, str) and value else None
    except ValueError:
        return None


def open_background_settings(
    platform: str | None = None, opener: Callable[[list[str]], object] | None = None
) -> BackgroundSettings:
    """Open System Settings where the person allows Heinzel in the background.

    Raises:
        OSError: If macOS's `open` can't be started.
    """
    if (platform or sys.platform) != "darwin":
        return BackgroundSettings(opened=False, message="Allow hz to run in the background in your desktop's settings.")
    command = ["/usr/bin/open", LOGIN_ITEMS_PANE]
    if opener is None:
        SYSTEM_RUNNER.run(command, timeout=10)
    else:
        opener(command)
    return BackgroundSettings(
        opened=True,
        message=f'{LOGIN_ITEMS} is open: turn Heinzel (or hz) on under "Allow in the Background". Heinzel retries '
        "by itself once it is allowed.",
    )
