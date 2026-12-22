"""Clear the staging folders an interrupted app install left behind (a kill or a crash skips the installer's cleanup).

The caller holds the desktop installation lock and found no journal, so no install of this home runs and no recovery
needs a folder. A folder goes only if everything about it is the installer's: the exact name, this user's private
directory, nothing but the files an install stages, no process inside, and a day without a change. The day covers what
the lock can't: /Applications is shared with installs of another home of the same user.
"""

import os
import re
import shutil
import stat
import time
from collections.abc import Callable, Iterable
from pathlib import Path

from heinzel.heads._desktop_archive import BUNDLE_NAME
from heinzel.heads._desktop_log import step

STAGE_PREFIX = ".heinzel-desktop-"
STALE_SECONDS = 24 * 60 * 60
_NAME = re.compile(r"\.heinzel-desktop-[a-z0-9_]{8}")
_STAGED = re.compile(
    rf"{re.escape(BUNDLE_NAME)}|expanded|provenance\.sigstore\.json|(desktop-(swift-)?)?artifact-manifest\.json"
    r"|heinzel-desktop-(swift-)?[0-9][A-Za-z0-9.]*-darwin-arm64\.tar\.gz|desktop-(installation|owned-cli)\.json"
)


def _stale(folder: Path, now: float, in_use: Callable[[Path], bool]) -> bool:
    """Whether `folder` is provably an ended install's.

    Raises:
        OSError: If it can't be inspected.
    """
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != stat.S_IRWXU:
        return False
    entries = sorted(folder.iterdir())
    if not all(_STAGED.fullmatch(entry.name) for entry in entries):
        return False
    times = [info, *(entry.lstat() for entry in entries)]
    if now - max(max(item.st_mtime, item.st_ctime) for item in times) < STALE_SECONDS:
        return False
    app = folder / BUNDLE_NAME
    return app not in entries or not in_use(app)


def clear_stale_staging(
    folders: Iterable[Path], in_use: Callable[[Path], bool], now: Callable[[], float] = time.time
) -> list[Path]:
    """Remove what an interrupted install left in `folders`; a folder that can't be judged or removed stays.

    Leftovers never stop an install: a refusal by the file system is skipped, and the next run tries again.
    """
    removed: list[Path] = []
    for parent in folders:
        try:
            found = sorted(path for path in parent.iterdir() if _NAME.fullmatch(path.name))
        except OSError:
            continue
        for folder in found:
            try:
                if not _stale(folder, now(), in_use):
                    continue
                with step("recover", "stale", path=str(folder)) as result:
                    shutil.rmtree(folder)
                    result["outcome"] = "removed"
            except OSError:
                continue
            removed.append(folder)
    return removed
