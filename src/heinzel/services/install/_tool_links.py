"""Verify uv's tool directories before an install changes them: real folders, and no tool link to nothing."""

import os
import re
from collections.abc import Mapping
from pathlib import Path

from heinzel.spec._errors import HeinzelError

# `uv python install` links these names; `uv tool install` never writes them.
_INTERPRETER_LINK = re.compile(r"(python|pypy|graalpy)(\d+(\.\d+)*)?[dt]?")


def refuse_unresolved_links(directory: Path, owned: Mapping[str, tuple[int, int, str]] | None) -> None:
    """Refuse when uv's executable directory holds a symlink to nothing, naming each one and how to fix it.

    A broken interpreter link (`python3.13`) does not count: no tool install writes that name. Any other broken link
    does, also a foreign one, because uv replaces it unnoticed when the new version has a command of its name.

    Raises:
        HeinzelError: If a symlink in `directory` does not resolve and is not one this update owns.
    """
    broken: list[str] = []
    with os.scandir(directory) as entries:
        for entry in entries:
            if not entry.is_symlink() or _INTERPRETER_LINK.fullmatch(entry.name):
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
            "longer exists. Reinstall the tool that owns it with `uv tool install --force NAME`, or remove the link "
            "with `rm PATH` when no installed tool needs it."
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
