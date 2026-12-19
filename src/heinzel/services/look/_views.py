"""Bounded view bundle reads and integrity checks (ADR 0094)."""

import hashlib
import os
import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Protocol, cast

MAX_VIEW_FILE = 4 * 1024 * 1024
MAX_VIEW_FILES = 400
"""Room for a picture-rich view: its modules and a few hundred pictures."""
MAX_VIEW_TOTAL = 24 * 1024 * 1024
_ASSET = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,240}$")


class ViewAssets(Protocol):
    """Declared files required to serve an immutable bundle."""

    @property
    def directory(self) -> Path: ...

    @property
    def files(self) -> tuple[tuple[str, str], ...]: ...


def _parts(name: str) -> tuple[str, ...]:
    parts = PurePosixPath(name).parts
    if not _ASSET.fullmatch(name) or not parts or any(p in {".", ".."} or p.startswith(".") for p in parts):
        msg = "A view asset needs a relative, nonhidden file path"
        raise ValueError(msg)
    return parts


class ViewAssetSource(Protocol):
    """Limits and reader owned by the historical view boundary."""

    MAX_VIEW_FILE: int
    MAX_VIEW_FILES: int
    MAX_VIEW_TOTAL: int

    def read_bundle_file(self, root: Path, name: str) -> bytes: ...


@dataclass
class _AssetSourceState:
    source: ViewAssetSource


_source = _AssetSourceState(cast("ViewAssetSource", sys.modules[__name__]))


def initialize_asset_source(source: ViewAssetSource) -> None:
    """Bind the historical facade as the owner of mutable limits and reader hooks."""
    _source.source = source


def _read(root: Path, name: str) -> bytes:
    limit = _source.source.MAX_VIEW_FILE
    parts = _parts(name)
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in parts[:-1]:
            inner = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = inner
        descriptor = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(descriptor, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                msg = "A view asset must be a regular file"
                raise ValueError(msg)
            content = handle.read(limit + 1)
        if len(content) > limit:
            msg = "A view asset exceeds four MiB"
            raise ValueError(msg)
        return content
    finally:
        os.close(directory)


def _bundle(directory: Path, entry: str) -> tuple[tuple[tuple[str, str], ...], str]:
    files: list[tuple[str, str]] = []
    total = 0
    digest = hashlib.sha256()
    try:
        listed: list[Path] = []
        counted = folders = 0
        for path in directory.rglob("*"):  # counted while walking: a huge tree is refused before it is sorted
            listed.append(path)
            folder = path.is_dir()
            counted += not folder
            folders += folder
            if counted > _source.source.MAX_VIEW_FILES or folders > _source.source.MAX_VIEW_FILES:
                msg = "View bundle exceeds its file or total size limit"
                raise ValueError(msg)
        for path in sorted(listed):
            if path.is_symlink():
                msg = "View bundles cannot contain symbolic links"
                raise ValueError(msg)
            if path.is_dir():
                continue
            name = path.relative_to(directory).as_posix()
            content = _source.source.read_bundle_file(directory, name)
            total += len(content)
            if total > _source.source.MAX_VIEW_TOTAL or len(files) >= _source.source.MAX_VIEW_FILES:
                msg = "View bundle exceeds its file or total size limit"
                raise ValueError(msg)
            file_digest = hashlib.sha256(content).hexdigest()
            files.append((name, file_digest))
            # One line per file, of a checked name (no NUL, no newline) and its own digest: the fingerprint names
            # exactly one set of (name, content), however the bytes of the files fall.
            digest.update(f"{name}\0{file_digest}\n".encode())
        if entry not in dict(files):
            msg = "View bundle entry is missing; build the plugin's web assets first"
            raise ValueError(msg)
    except OSError as exc:
        msg = "View bundle cannot be read safely"
        raise ValueError(msg) from exc
    return tuple(files), digest.hexdigest()


def read_view_asset(view: ViewAssets, name: str) -> bytes:
    """Read only declared, unchanged regular files, checking every directory relative to an open descriptor.

    Raises:
        ValueError: If a path, file or digest no longer matches its declaration.
        OSError: If a directory or file was replaced or cannot be read.
    """
    expected = dict(view.files).get(name)
    if expected is None:
        msg = "No declared view asset"
        raise ValueError(msg)
    content = _source.source.read_bundle_file(view.directory, name)
    if hashlib.sha256(content).hexdigest() != expected:
        msg = "View asset changed after discovery; rebuild the plugin and restart"
        raise ValueError(msg)
    return content


_parts.__module__ = "heinzel.kernel.look._views"
_read.__module__ = "heinzel.kernel.look._views"
_bundle.__module__ = "heinzel.kernel.look._views"
read_view_asset.__module__ = "heinzel.kernel.look._views"


# Explicit internal exports support the historical kernel facades.
__all__ = [
    "MAX_VIEW_FILE",
    "MAX_VIEW_FILES",
    "MAX_VIEW_TOTAL",
    "_ASSET",
    "Path",
    "Protocol",
    "PurePosixPath",
    "ViewAssetSource",
    "ViewAssets",
    "_bundle",
    "_parts",
    "_read",
    "_source",
    "cast",
    "hashlib",
    "os",
    "re",
    "read_view_asset",
    "stat",
    "sys",
]


def read_bundle_file(root: Path, name: str) -> bytes:
    """Read through the historical reader patchpoint."""
    return _read(root, name)


read_bundle_file.__module__ = "heinzel.kernel.look._views"
