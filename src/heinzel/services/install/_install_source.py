"""What a distribution was installed from, per its `direct_url.json` (PEP 610).

A distribution's metadata names its homepage, which says nothing about where this copy came from: a local repository or
a fork carries the same one.
"""

import importlib.metadata
import json
from collections.abc import Collection
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import unquote, urlsplit, urlunsplit

if TYPE_CHECKING:
    from heinzel.services.install._receipt_pins import CorePin

KEPT_FOLDER = "kept-wheels"
"""Where the wheels of plugins kept at their installed version live, beneath the state folder."""
KEPT_SOURCE = "heinzel_source.json"
"""In such a wheel's metadata: where the install it was made from came from, as JSON: its `direct_url.json` text, and
the requirement the receipt had (`entry`, `pin`)."""


_DEPTH = 4
"""The parts of a kept wheel's path that say what it is: the folder, the name, the digest and the file."""


def is_kept_copy(path: str | None) -> bool:
    """Whether a path is a wheel hz made of an installed plugin: `kept-wheels/<name>/<digest>/<wheel>`."""
    parts = Path(path or "").parts
    return len(parts) >= _DEPTH and parts[-_DEPTH] == KEPT_FOLDER and parts[-1].endswith(".whl")


def missing_kept_copies(pins: Collection["CorePin"]) -> str | None:
    """What to do when the receipt installs plugins from kept copies that are gone; None when all are there."""
    lines = [
        f"The kept copy of {pin.name} is gone. Rebuild it from the installed files first: hz system keep {pin.name}"
        for pin in pins
        if pin.kind == "local" and is_kept_copy(pin.ref) and not Path(pin.ref or "").is_file()
    ]
    return "\n".join(lines) or None


def source_record(distribution: importlib.metadata.Distribution) -> str | None:
    """The distribution's `direct_url.json`, or of a kept plugin the one of the install its wheel was made from.

    Only an install from a wheel beneath `kept-wheels` is read through; anything else says what it says itself.

    Raises:
        OSError: If the metadata can't be read.
    """
    text = distribution.read_text("direct_url.json")
    if not text:
        return text
    try:
        data: object = json.loads(text)
    except ValueError:
        return text
    if not isinstance(data, dict) or "archive_info" not in data:
        return text
    parts = urlsplit(str(cast("dict[str, Any]", data).get("url") or ""))
    if parts.scheme != "file" or f"/{KEPT_FOLDER}/" not in parts.path:
        return text
    try:
        kept: object = json.loads(distribution.read_text(KEPT_SOURCE) or "null")
    except ValueError:
        return text
    recorded: object = cast("dict[str, Any]", kept).get("direct_url") if isinstance(kept, dict) else None
    return recorded if isinstance(recorded, str) else text


def installed_from(distribution: importlib.metadata.Distribution | str | None) -> str | None:
    """The repository, directory or file installed from, with `#subdirectory=` and the short git commit.

    A local source is its path; a remote one its URL without `git+`, credentials or a query. None for an install from
    an index, or when nothing says.
    """
    try:
        if isinstance(distribution, str):
            distribution = importlib.metadata.distribution(distribution)
        if distribution is None:
            return None
        data: object = json.loads(source_record(distribution) or "null")
        if not isinstance(data, dict):
            return None
        record = cast("dict[str, Any]", data)
        text = _location(str(record.get("url") or ""))
    except (importlib.metadata.PackageNotFoundError, OSError, ValueError):
        return None
    if not text:
        return None
    if subdirectory := record.get("subdirectory"):
        text += f"#subdirectory={subdirectory}"
    vcs: object = record.get("vcs_info")
    if isinstance(vcs, dict) and (commit := cast("dict[str, Any]", vcs).get("commit_id")):
        text += f" (commit {str(commit)[:7]})"
    return text


def _location(url: str) -> str:
    parts = urlsplit(url.removeprefix("git+"))
    if parts.scheme == "file":
        return unquote(parts.path)
    if not parts.netloc:  # `git@host:owner/repository`
        return parts.path.rpartition("@")[2]
    return urlunsplit((parts.scheme, parts.netloc.rpartition("@")[2], parts.path, "", ""))


PLUGIN_CHANGE = "plugin-change"
"""In `auto-update`, beside the copy of the tool folder: the copy belongs to a keep, skip or undo, not to an update;
its text says whether the installation's startup record matched when that started."""


def cut_short_change(state: Path) -> bool:
    """Whether a keep, skip or undo died half way: its copy of the tool folder, whole or partial, is still there."""
    folder = state / "auto-update"
    return (folder / PLUGIN_CHANGE).is_file() and any(folder.glob("before-update*"))


def unrecorded_change(state: Path, since_ns: int) -> bool:
    """Whether a change of plugins begun since `since_ns`, with no matching startup record, is over.

    Over means its copy of the tool folder is gone, put back or retired; no startup record can then vouch for the
    installation.
    """
    folder = state / "auto-update"
    try:
        note = folder / PLUGIN_CHANGE
        if note.read_text(encoding="utf-8").strip() != "unrecorded" or note.stat().st_mtime_ns < since_ns:
            return False
    except (OSError, UnicodeError):
        return False
    return not any((folder / name).exists() for name in ("before-update", "before-update.partial"))
