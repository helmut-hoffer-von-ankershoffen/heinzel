"""One word to the running background service and to every open window: something about a Heinzel changed (ADR 0194).

The service reads the jobs that are made from data, such as the ones a person approved for a Heinzel, when it starts.
Whoever changes such data touches one file; the service looks at it in every loop, at the latest after half a minute.
The web server looks at it every second and tells its windows (`heads/web/_stream.py`): so a new hat, name or job is
seen at once also where nobody pressed anything.
"""

import contextlib
import os
from pathlib import Path
from typing import Final

FILE: Final = "jobs-changed"
"""The file, in the background service's state folder. It holds nothing; only that it was touched counts."""


def tell(state_dir: Path) -> None:
    """Say that the jobs changed; a service that can't be told finds out by itself within a quarter of an hour."""
    folder = state_dir / "daemon"
    with contextlib.suppress(OSError):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        opened = os.open(folder / FILE, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            os.utime(opened)
        finally:
            os.close(opened)


def told(folder: Path) -> int | None:
    """What changes with every word; None while there was none. `folder` is the service's own state folder."""
    try:
        return (folder / FILE).lstat().st_mtime_ns
    except OSError:
        return None


__all__ = ["FILE", "tell", "told"]
