"""What an interpreter refusal says: the cause and the fix that keeps the plugins (25i3)."""

import os
import stat
from pathlib import Path

from heinzel.spec._errors import HeinzelError

RESTORE = "hz system plugin restore"
"""Adds back the plugins a rebuilt tool environment dropped (25i3); every interpreter refusal names it."""


def unverified(path: Path | str, cause: str) -> str:
    """Why an interpreter can't be verified: what it is, the cause, and the fix that keeps the plugins."""
    return (
        f"The original tool interpreter {path} {cause}, so it cannot be verified; inspect the installation before "
        "updating. To move to a uv-managed Python: uv tool install --reinstall --python-preference only-managed "
        f"heinzel, then add the plugins back: {RESTORE}"
    )


def external_parents(path: Path) -> None:
    """Refuse an interpreter below a folder somebody else may write.

    Raises:
        HeinzelError: Naming that folder and the way out.
    """
    for parent in path.parents:
        info = parent.stat()
        sticky_root = info.st_uid == 0 and bool(info.st_mode & stat.S_ISVTX)
        if info.st_uid not in {0, os.getuid()} or (info.st_mode & 0o022 and not sticky_root):
            # Homebrew's group-writable folders land here: name the folder and the uv-managed Python that avoids it.
            msg = (
                f"External interpreter directory {parent} has unsafe ownership or permissions. "
                "Reinstall with a uv-managed Python: uv tool install --reinstall --managed-python heinzel, "
                f"then add the plugins back: {RESTORE}"
            )
            raise HeinzelError(msg)
