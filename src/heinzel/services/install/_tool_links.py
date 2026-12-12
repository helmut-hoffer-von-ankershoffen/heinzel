"""Verify uv's tool directories before an install changes them: real folders, and no broken link of this tool."""

import os
from collections.abc import Callable, Collection, Mapping
from pathlib import Path

from heinzel.spec._errors import HeinzelError


def refuse_unresolved_links(
    directory: Path,
    owned: Mapping[str, tuple[int, int, str]] | None,
    tool: Path,
    written_names: Callable[[], Collection[str] | None],
) -> None:
    """Refuse when uv's executable directory holds a broken symlink of this tool, naming each one and how to fix it.

    A link is this tool's when uv would write its name (`written_names`, the receipt's entrypoints) or it points into
    the tool folder `tool`. Any other broken link belongs to someone else and does not hold the update. With the names
    unknown, every broken link counts; `written_names` is asked only about a broken link.

    Raises:
        HeinzelError: If such a symlink does not resolve and is not one this update owns.
    """
    broken: list[str] = []
    with os.scandir(directory) as entries:
        for entry in entries:
            if not entry.is_symlink():
                continue
            try:
                entry.stat(follow_symlinks=True)
            except OSError:
                link_info = entry.stat(follow_symlinks=False)
                target = str(Path(entry.path).readlink())
                written = written_names()
                if written is not None and entry.name not in written:
                    pointed = Path(os.path.realpath(directory / target))
                    if not pointed.is_relative_to(tool):
                        continue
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
    target: Mapping[str, str],
    owned: Mapping[str, tuple[int, int, str]] | None,
    tool: Path,
    written_names: Callable[[], Collection[str] | None],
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
                refuse_unresolved_links(path, owned, tool, written_names)
            result.append((info.st_dev, info.st_ino))
    except (OSError, KeyError) as exc:
        raise HeinzelError(msg) from exc
    return tuple(result)
