"""Writing the installer's folders through to the disk, so a crash finds each move done or not done."""

import os
from pathlib import Path


def sync_directory(path: Path) -> None:
    """Write the folder's own entries through."""
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _raise_walk_error(error: OSError) -> None:
    raise error


def sync_tree(root: Path) -> None:
    """Write every file and folder below `root` through, the deepest first."""
    for directory, _, files in os.walk(root, topdown=False, onerror=_raise_walk_error):
        for name in files:
            path = Path(directory, name)
            if not path.is_symlink():
                with path.open("rb") as file:
                    os.fsync(file.fileno())
        sync_directory(Path(directory))
