"""Verify uv's tool directories before an install changes them: real folders, and no command of hz linked to nothing."""

import os
import shlex
from collections.abc import Mapping
from pathlib import Path

from heinzel.spec._errors import HeinzelError

COMMANDS = frozenset({"heinzel", "hz", "hz-install"})
"""The commands an install of hz writes into uv's executable directory (`project.scripts`).

uv replaces a dead link that stands in the way of a command without a word. A new command of hz therefore needs a look
at its name before the update that brings it.
"""


class DeadCommandError(HeinzelError):
    """A command of this install of hz is a link to something hz can't find.

    It may have been the person who pointed it elsewhere, at a disk that is not plugged in now, so the message says
    where it leads.
    """

    def __init__(self, link: Path, command: Path) -> None:
        """Name `link` and where it leads, and the line that points it at `command` again."""
        self.happened = f"{link} points to {link.readlink()}, which hz can't find"
        self.mend = f"ln -sfn {shlex.quote(str(command))} {shlex.quote(str(link))}"
        super().__init__(f"{self.happened}. Point it at hz again with `{self.mend}`, then try again.")


def refuse_unresolved_links(directory: Path, owned: Mapping[str, tuple[int, int, str]] | None) -> None:
    """Refuse when a command of hz in uv's executable directory is a symlink to nothing, naming it and the fix.

    The directory is shared: other tools, and the person, keep links there too. One of those that leads nowhere is not
    hz's to judge, and it once held every update of a Mac for hours. An install of hz never writes its name.

    Raises:
        HeinzelError: If such a symlink in `directory` does not resolve and is not one this update owns.
    """
    broken: list[str] = []
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.name not in COMMANDS or not entry.is_symlink():
                continue
            try:
                entry.stat(follow_symlinks=True)
            except OSError:
                link_info = entry.stat(follow_symlinks=False)
                target = str(Path(entry.path).readlink())
                if owned is None or owned.get(entry.name) != (link_info.st_dev, link_info.st_ino, target):
                    broken.append(f"{entry.path} -> {target}")
    if broken:
        names = "; ".join(sorted(broken))
        detail = (
            f"Repair unresolved uv executable symlinks before updating: {names}. Each points to a file that no "
            "longer exists. Remove the link with `rm PATH`, then try again."
        )
        raise HeinzelError(detail)


def target_directories(
    target: Mapping[str, str], owned: Mapping[str, tuple[int, int, str]] | None = None
) -> tuple[tuple[int, int], ...]:
    """Refuse a missing, replaced or symlinked authority directory.

    Raises:
        HeinzelError: If a target directory cannot be verified.
    """
    result: list[tuple[int, int]] = []
    msg = "The verified uv tool target changed; update it explicitly with uv."
    try:
        for key in ("UV_TOOL_DIR", "UV_TOOL_BIN_DIR"):
            path = Path(target[key])
            if path.is_symlink() or not path.is_dir() or path.resolve(strict=True) != path:
                raise HeinzelError(msg)
            info = path.stat()
            if key == "UV_TOOL_BIN_DIR":
                refuse_unresolved_links(path, owned)
            result.append((info.st_dev, info.st_ino))
    except (OSError, KeyError) as exc:
        raise HeinzelError(msg) from exc
    return tuple(result)
