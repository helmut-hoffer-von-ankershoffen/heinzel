"""The doctor's look at the files hz keeps its lists in: closed to the reader, unreadable, or kept after damage."""

import os
import shlex
import stat
from collections import deque
from collections.abc import Sequence
from pathlib import Path

from heinzel import Check, Status

DEPTH = 8
"""How deep below a folder of hz the lists lie."""
NAMED = 3
"""How many files a message names before it says "and more"."""
LIMIT = 20_000
"""How many entries one look walks at most."""
LIST_SUFFIXES = (".json", ".jsonl", ".txt", ".done")
"""The files that are read once to see that they can be: hz's lists. Caches and wheels are not."""
MAX_LIST = 8 * 1024 * 1024
"""A list larger than this is not read; only its rights are looked at."""


class _Found:
    """What one look at the folders found."""

    def __init__(self) -> None:
        self.closed: list[Path] = []  # belong to another user or are closed to you
        self.foreign: list[Path] = []  # of those, the ones that belong to another user
        self.unread: list[Path] = []  # lists that are open to you and still fail to read
        self.kept: list[Path] = []  # copies of damaged files
        self.cut = False  # the walk ended at its limit


def _listed(folder: Path, found: _Found) -> list[os.DirEntry[str]]:
    """The entries of `folder`; a folder that can't be listed is named as closed."""
    try:
        # git keeps its objects read-only: a checkout (a team's) is not hz's list
        return sorted((e for e in os.scandir(folder) if e.name != ".git"), key=lambda entry: entry.name)
    except FileNotFoundError:
        return []
    except OSError:
        found.closed.append(folder)
        return []


def _walk(roots: Sequence[Path], found: _Found, me: int | None) -> None:
    """Level by level, so the lists near the top come before the masses below: each folder and file is judged."""
    seen = [0]
    for root in roots:
        _judge(root, found, me, is_folder=True)
    pending = deque((root, 1) for root in roots)
    while pending:
        folder, depth = pending.popleft()
        entries = _listed(folder, found)
        for entry in entries:
            if seen[0] >= LIMIT:
                found.cut = True
                return
            seen[0] += 1
            path = Path(entry.path)
            try:
                mode = entry.stat(follow_symlinks=False).st_mode
            except OSError:
                continue
            if stat.S_ISDIR(mode):
                _judge(path, found, me, is_folder=True)
                if depth < DEPTH:
                    pending.append((path, depth + 1))
            elif ".damaged-" in entry.name:
                found.kept.append(path)
            elif stat.S_ISREG(mode) or stat.S_ISLNK(mode):
                _judge(path, found, me, is_folder=False)


def _judge(path: Path, found: _Found, me: int | None, *, is_folder: bool) -> None:
    if _other(path, me):
        found.closed.append(path)
        found.foreign.append(path)
        return
    if not is_folder and not path.name.endswith(LIST_SUFFIXES):
        return  # no list: git keeps its objects read-only, a venv links to the system's Python
    if not is_folder:
        try:
            with path.open("rb") as handle:
                handle.read(MAX_LIST)
        except FileNotFoundError:
            return  # a link to nowhere or a file gone since: nothing to read
        except PermissionError:
            found.closed.append(path)
            return
        except OSError:
            found.unread.append(path)
            return
    if not os.access(path, os.R_OK | os.W_OK | (os.X_OK if is_folder else 0)):
        found.closed.append(path)


def _names(paths: list[Path], roots: Sequence[Path]) -> str:
    def shown(path: Path) -> str:
        root = next((root for root in roots if path.is_relative_to(root)), None)
        relative = str(path.relative_to(root)) if root is not None else str(path)
        return path.name if relative == "." else relative

    text = ", ".join(shown(path) for path in paths[:NAMED])
    return text + (f" and {len(paths) - NAMED} more" if len(paths) > NAMED else "")


def _other(path: Path, me: int | None) -> bool:
    try:
        return me is not None and path.lstat().st_uid != me
    except OSError:
        return False


def saved_state_checks(roots: Path | Sequence[Path]) -> list[Check]:
    """`saved files`: files and folders of hz's state, data and config that belong to another user or are closed to you.

    A file or folder left by `sudo hz` belongs to root: every list in it refuses to change until it is yours again.
    Each list is read once, so one that fails to read right now is named too, with the command that moves it away.
    Copies of damaged files that hz kept are named as well (not a fault).
    """
    folders_of_hz = [roots] if isinstance(roots, Path) else [root for root in roots if root.is_dir()]
    me = os.getuid() if hasattr(os, "getuid") else None
    found = _Found()
    _walk(folders_of_hz, found, me)
    checks: list[Check] = []
    if found.closed:
        closed = sorted(set(found.closed))
        top = [root for root in folders_of_hz if any(path.is_relative_to(root) for path in found.foreign)]
        command = (
            'sudo chown -R "$(id -un)" ' + " ".join(shlex.quote(str(root)) for root in top)
            if found.foreign
            else "chmod u+rwx " + " ".join(shlex.quote(str(path)) for path in closed[:NAMED])
        )
        checks.append(
            Check(
                name="saved files",
                status=Status.DEGRADED,
                detail=f"{_names(closed, folders_of_hz)} belong to another user or are closed to you; "
                "the lists in them can't be read or changed",
                fix=f"Run: {command}",
            )
        )
    if found.unread:
        unread = sorted(set(found.unread))
        checks.append(
            Check(
                name="unreadable lists",
                status=Status.DEGRADED,
                detail=f"{_names(unread, folders_of_hz)} can't be read right now; changes to them are refused",
                fix="Run: "
                + " && ".join(
                    f"mv {shlex.quote(str(path))} {shlex.quote(str(path) + '.unreadable')}" for path in unread[:NAMED]
                )
                + " (hz starts the list new; the old file stays beside it)",
            )
        )
    if found.cut:
        checks.append(
            Check(
                name="saved files looked at",
                status=Status.UP,
                detail=f"{LIMIT} entries were looked at; folders with more were not looked at to the end",
            )
        )
    if found.kept:
        checks.append(
            Check(
                name="damaged files kept",
                status=Status.UP,
                detail=f"hz set damaged files aside and started them new; the old ones lie in "
                f"{_names(sorted(found.kept), folders_of_hz)}",
            )
        )
    return checks
