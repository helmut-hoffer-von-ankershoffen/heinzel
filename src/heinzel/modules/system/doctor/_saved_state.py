"""The doctor's look at the files hz keeps its lists in: closed to the reader, or kept after damage."""

import os
import shlex
import stat
from collections.abc import Sequence
from pathlib import Path

from heinzel import Check, Status

DEPTH = 8
"""How deep below a folder of hz the lists lie."""
NAMED = 3
"""How many files a message names before it says "and more"."""
LIMIT = 20_000
"""How many entries one look walks at most."""


def _walk(root: Path) -> tuple[list[Path], list[Path], list[Path]]:
    """Below `root`: the files, the folders, and the folders that can't be listed (closed to you)."""
    files: list[Path] = []
    folders: list[Path] = []
    closed: list[Path] = []
    pending = [(root, 1)]
    while pending and len(files) + len(folders) < LIMIT:
        folder, depth = pending.pop()
        try:
            entries = sorted(os.scandir(folder), key=lambda entry: entry.name)
        except FileNotFoundError:
            continue
        except OSError:
            closed.append(folder)
            continue
        for entry in entries:
            try:
                mode = entry.stat(follow_symlinks=False).st_mode
            except OSError:
                continue
            if stat.S_ISREG(mode):
                files.append(Path(entry.path))
            elif stat.S_ISDIR(mode):
                folders.append(Path(entry.path))
                if depth < DEPTH:
                    pending.append((Path(entry.path), depth + 1))
    return files, folders, closed


def _names(paths: list[Path], roots: list[Path]) -> str:
    def shown(path: Path) -> str:
        root = next((root for root in roots if path.is_relative_to(root)), None)
        return str(path.relative_to(root)) if root is not None else str(path)

    text = ", ".join(shown(path) for path in paths[:NAMED])
    return text + (f" and {len(paths) - NAMED} more" if len(paths) > NAMED else "")


def saved_state_checks(roots: Path | Sequence[Path]) -> list[Check]:
    """`saved files`: files and folders of hz's state, data and config that belong to another user or are closed to you.

    A file or folder left by `sudo hz` belongs to root: every list in it refuses to change until it is yours again.
    The check names the command. Copies of damaged files that hz kept are named too (not a fault).
    """
    folders_of_hz = [roots] if isinstance(roots, Path) else [root for root in roots if root.is_dir()]
    me = os.getuid() if hasattr(os, "getuid") else None
    closed: list[Path] = []
    foreign: list[Path] = []
    kept: list[Path] = []
    for root in folders_of_hz:
        files, folders, unlisted = _walk(root)
        closed.extend(unlisted)
        for path in files:
            if ".damaged-" in path.name:
                kept.append(path)
                continue
            if _other(path, me) or not os.access(path, os.R_OK | os.W_OK):
                closed.append(path)
                foreign.extend([path] if _other(path, me) else [])
        for path in folders:
            if _other(path, me) or not os.access(path, os.R_OK | os.W_OK | os.X_OK):
                closed.append(path)
                foreign.extend([path] if _other(path, me) else [])
    checks: list[Check] = []
    if closed:
        top = [root for root in folders_of_hz if any(path.is_relative_to(root) for path in foreign)]
        command = (
            'sudo chown -R "$(id -un)" ' + " ".join(shlex.quote(str(root)) for root in top)
            if foreign
            else "chmod u+rwx " + " ".join(shlex.quote(str(path)) for path in closed[:NAMED])
        )
        checks.append(
            Check(
                name="saved files",
                status=Status.DEGRADED,
                detail=f"{_names(sorted(set(closed)), folders_of_hz)} belong to another user or are closed to you; "
                "the lists in them can't be read or changed",
                fix=f"Run: {command}",
            )
        )
    if kept:
        checks.append(
            Check(
                name="damaged files kept",
                status=Status.UP,
                detail=f"hz set damaged files aside and started them new; the old ones lie in "
                f"{_names(kept, folders_of_hz)}",
            )
        )
    return checks


def _other(path: Path, me: int | None) -> bool:
    try:
        return me is not None and path.stat().st_uid != me
    except OSError:
        return False
