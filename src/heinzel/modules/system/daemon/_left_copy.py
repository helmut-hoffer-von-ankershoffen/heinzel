"""The copy of hz that a dead update left, once a standard install takes its place (ADR 0116).

When the update died while hz was out of the tool, nobody is left to put the copy back: the person runs the standard
installer. So the copy doesn't stop it, and goes together with the dead update's marker, once the new hz is verified.
"""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._recovery_files",
]

import logging
import shutil
from pathlib import Path

from heinzel.kernel._install_source import PLUGIN_CHANGE
from heinzel.kernel._logging import log_event
from heinzel.kernel.install._offline_uv import fsync_directory
from heinzel.modules.system.daemon._recovery_files import path_absent

logger = logging.getLogger(__name__)

COPY, PARTIAL, ASIDE = "before-update", "before-update.partial", "after-update"
_RETIRED, _NOTES = "before-update.retired", ".rollback"


def left_copy(state: Path) -> tuple[Path, ...]:
    """The gates a dead update's copy is; one that is a link is not hz's own, and stays a gate."""
    folder = state / "auto-update"
    return tuple(folder / name for name in (COPY, PARTIAL, ASIDE) if not (folder / name).is_symlink())


def retire_copy(state: Path) -> None:
    """Delete the copy a dead update left, with everything beside it, after a verified install.

    Raises:
        OSError: If the copy can't be taken out of the way; it then still counts.
    """
    folder = state / "auto-update"
    if not path_absent(folder / COPY):
        shutil.rmtree(folder / _RETIRED, ignore_errors=True)
        (folder / COPY).rename(folder / _RETIRED)  # at once: half of a deleted copy must never go back
        fsync_directory(folder)
        log_event(logger, "daemon.copy.retired", level=logging.WARNING)
    for name in (_RETIRED, PARTIAL, ASIDE, _NOTES):
        shutil.rmtree(folder / name, ignore_errors=True)
    (folder / PLUGIN_CHANGE).unlink(missing_ok=True)
