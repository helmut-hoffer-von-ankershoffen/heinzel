"""The doctor's look at the files hz keeps its lists in: closed to the reader, or kept after damage."""

import os
import shlex
import stat
from pathlib import Path

from heinzel import Check, Status

DEPTH = 2
"""How deep below the state folder the lists lie."""
NAMED = 3
"""How many files a message names before it says "and more"."""


def _files(root: Path, depth: int = DEPTH) -> list[Path]:
    """The regular files below `root`, at most `depth` folders deep; what can't be listed is skipped."""
    found: list[Path] = []
    try:
        entries = sorted(os.scandir(root), key=lambda entry: entry.name)
    except OSError:
        return found
    for entry in entries:
        try:
            mode = entry.stat(follow_symlinks=False).st_mode
        except OSError:
            continue
        if stat.S_ISREG(mode):
            found.append(Path(entry.path))
        elif stat.S_ISDIR(mode) and depth > 1:
            found.extend(_files(Path(entry.path), depth - 1))
    return found


def _names(paths: list[Path], root: Path) -> str:
    shown = ", ".join(str(path.relative_to(root)) for path in paths[:NAMED])
    return shown + (f" and {len(paths) - NAMED} more" if len(paths) > NAMED else "")


def saved_state_checks(state_dir: Path) -> list[Check]:
    """`saved files`: files of the state folder that belong to another user or are closed to you, with the command.

    A file left by `sudo hz` belongs to root: every list in it refuses to change until it is yours again. Copies of
    damaged files that hz kept are named too (not a fault; the old file lies there for you to look at).
    """
    me = os.getuid() if hasattr(os, "getuid") else None
    closed: list[Path] = []
    foreign = False
    kept: list[Path] = []
    for path in _files(state_dir):
        if ".damaged-" in path.name:
            kept.append(path)
            continue
        try:
            owner = path.stat().st_uid
        except OSError:
            continue
        other = me is not None and owner != me
        if other or not os.access(path, os.R_OK | os.W_OK):
            closed.append(path)
            foreign = foreign or other
    checks: list[Check] = []
    if closed:
        command = (
            f'sudo chown -R "$(id -un)" {shlex.quote(str(state_dir))}'
            if foreign
            else "chmod u+rw " + " ".join(shlex.quote(str(path)) for path in closed[:NAMED])
        )
        checks.append(
            Check(
                name="saved files",
                status=Status.DEGRADED,
                detail=f"{_names(closed, state_dir)} belong to another user or are closed to you; "
                "the lists in them can't be changed",
                fix=f"Run: {command}",
            )
        )
    if kept:
        checks.append(
            Check(
                name="damaged files kept",
                status=Status.UP,
                detail=f"hz set damaged files aside and started them new; the old ones lie in "
                f"{_names(kept, state_dir)}",
            )
        )
    return checks
