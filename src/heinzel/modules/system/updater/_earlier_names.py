"""When hz may stop writing the names an earlier hz knows (`services.core._earlier_channel`).

An automatic update can go back by itself: a trial start that fails, a process that dies before the end, or a rollback
copy that the next start finds puts the earlier hz back. That one reads `dev` as an unknown channel, so the settings
file must not have it yet. The same is true while another hz is installed and this one only runs beside it.
"""

__lazy_modules__ = [
    "heinzel.modules.system.updater._schedule_policy",
]

import logging
import os
from pathlib import Path
from typing import Any

from packaging.version import InvalidVersion, Version

from heinzel import ConfigEditor, HeinzelError
from heinzel.kernel import KERNEL_SECTION, Installation
from heinzel.kernel._logging import log_event
from heinzel.modules.system.updater._schedule_policy import development_reason
from heinzel.services.core import _earlier_channel
from heinzel.services.install._mutation_gates import installation_mutation_pending


def installed_for_good(installation: Installation, state: Path, version: str) -> bool:
    """Whether the running hz `version` is the installed uv tool and no earlier one can come back by itself.

    The update's own success mark is the tool's startup record: hz writes it only for an installation it has verified,
    after the trial start, and it names exactly the files on disk. Until the rollback copy is deleted the update can
    still go back, so the copy and every other open change are asked for last: whoever puts files back holds one.

    Raises:
        HeinzelError: If the installation can't be inspected.
    """
    if development_reason(state) is not None or not installation.is_tool:
        return False
    try:
        same = Version(installation.installed_core_version()) == Version(version)
    except InvalidVersion:
        return False
    return same and installation.startup_state_matches() and not _open_change(installation, state)


def _open_change(installation: Installation, state: Path) -> bool:
    folder = state / "auto-update"
    return installation_mutation_pending(installation.prefix, state) or any(
        os.path.lexists(folder / name) for name in ("before-update.partial", "after-update")
    )


def retire_earlier_names(kernel: Any, version: str, events: logging.Logger, *, plan: bool = False) -> bool:  # noqa: ANN401 - any head's kernel
    """Store Dev under its name now in the user's settings file, once this hz `version` is installed for good.

    `plan` says that the updater's saved plan still has earlier names too. True when the caller may drop those. A file
    that can't be written, or an installation that can't be judged, loses nothing: every read translates the names,
    and the next start or `hz system update` tries again.
    """
    try:
        file = kernel.provides(ConfigEditor) and _earlier_channel.stored(kernel.config)
        if not (file or plan) or not kernel.provides(Installation):
            return False
        if not installed_for_good(kernel.resolve(Installation), kernel.settings.state_dir, version):
            return False
        key = f"{KERNEL_SECTION}.{_earlier_channel.KEY}"
        if file and kernel.resolve(ConfigEditor).replace(key, _earlier_channel.EARLIER, _earlier_channel.NAME):
            log_event(events, "update.channel_named", outcome="ok")
    except (HeinzelError, OSError) as exc:
        log_event(events, "update.channel_named", level=logging.WARNING, outcome="error", error=type(exc).__name__)
        return False
    return True
