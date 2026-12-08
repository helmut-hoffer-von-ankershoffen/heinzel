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
from datetime import datetime
from pathlib import Path

from heinzel import HeinzelError
from heinzel._adapter_system import SYSTEM_RUNNER
from heinzel.kernel import private_read
from heinzel.modules.system.daemon._manager_commands import LOGIN_ITEMS, LOGIN_ITEMS_PANE
from heinzel.modules.system.daemon._models import BackgroundSettings, DaemonStatus

STATE = "self-heal.json"


def with_note(status: DaemonStatus, folder: Path) -> DaemonStatus:
    """`status` with the last automatic repair and, while macOS or the organization blocks it, the settings page."""
    try:
        data = json.loads(private_read(folder / STATE))
    except (OSError, ValueError, HeinzelError):
        return status
    if not isinstance(data, dict) or not status.installed:
        return status
    repaired = _moment(data.get("repaired_at"))
    page = data.get("settings_page") if data.get("blocked") is True else None
    blocked = page if page == LOGIN_ITEMS_PANE else None
    return status.model_copy(update={"repaired_at": repaired, "blocked_page": blocked})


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
    (opener or (lambda command: SYSTEM_RUNNER.run(command, timeout=10)))(["/usr/bin/open", LOGIN_ITEMS_PANE])
    return BackgroundSettings(
        opened=True,
        message=f'{LOGIN_ITEMS} is open: turn Heinzel (or hz) on under "Allow in the Background". Heinzel retries '
        "by itself once it is allowed.",
    )
