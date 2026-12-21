"""The files of a source-bound plugin: captured once, then compared with the disk before each use (ADR 0106)."""

import ast
import hashlib
import os
import stat
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from heinzel.spec._errors import HeinzelError

_MAX_FILES = 256
_MAX_BYTES = 2_000_000
_SETTLED_NS = 2_000_000_000
"""How old a file's last change must be before its identity alone shows that the bytes are unchanged."""


def read_source(path: Path) -> bytes:
    """Read stable regular source bytes.

    Raises:
        HeinzelError: If source is unsuitable or changed while read.
    """
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        before = os.fstat(source.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size > _MAX_BYTES:
            msg = "Source file is unsupported"
            raise HeinzelError(msg)
        data = source.read(_MAX_BYTES + 1)
        after = os.fstat(source.fileno())
    if len(data) != before.st_size or (
        before.st_dev,
        before.st_ino,
        before.st_size,
        before.st_mtime_ns,
        before.st_ctime_ns,
    ) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
        msg = "Source changed while inspected"
        raise HeinzelError(msg)
    return data


def _validate_file(entry: os.DirEntry[str]) -> None:
    """Refuse linked files and native code.

    Raises:
        HeinzelError: If the file is unsupported.
    """
    if entry.is_symlink():
        msg = "Source package contains a linked file"
        raise HeinzelError(msg)
    if entry.name.endswith((".so", ".pyd", ".dll", ".dylib")):
        msg = "Native plugin code is unsupported"
        raise HeinzelError(msg)


def _files(root: Path) -> Iterator[tuple[str, os.DirEntry[str]]]:
    """Every file of a Python-only package tree by its relative name; bytecode folders are left out.

    Yields:
        The name relative to `root`, with `/`, and the directory entry.

    Raises:
        HeinzelError: If the tree is unavailable or unsupported.
    """
    if root.is_symlink() or not root.is_dir():
        msg = "Source package is unavailable"
        raise HeinzelError(msg)
    folders = [("", str(root))]
    while folders:
        prefix, folder = folders.pop()
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.is_dir():
                    if entry.is_symlink():
                        msg = "Source package contains a linked directory"
                        raise HeinzelError(msg)
                    if entry.name != "__pycache__":
                        folders.append((f"{prefix}{entry.name}/", entry.path))
                    continue
                _validate_file(entry)
                yield prefix + entry.name, entry


type _Identity = tuple[int, int, int, int, int]


def _identity(entry: os.DirEntry[str]) -> _Identity:
    """What changes with every ordinary write or replacement, as the kernel sets the change time and not the writer.

    Two limits (ADR 0106): a write through a shared memory map shows only once it is synced, and a file system
    without a real change time shows a same-size write only by its modification time.
    """
    seen = entry.stat(follow_symlinks=False)
    return seen.st_dev, seen.st_ino, seen.st_size, seen.st_mtime_ns, seen.st_ctime_ns


def _read(entry: os.DirEntry[str]) -> tuple[bytes, _Identity | None]:
    """Read one file, with its identity from before the read; None if it was written only just now.

    A later write within the clock's resolution could leave such a young file with the same change time. The caller
    keeps the identity only for bytes it accepts.
    """
    before, now = _identity(entry), time.time_ns()
    data = read_source(Path(entry.path))
    return data, before if now - before[-1] >= _SETTLED_NS else None


@dataclass(frozen=True)
class SourceSnapshot:
    """Immutable observed source bytes and a deterministic continuity digest."""

    root: Path
    files: tuple[tuple[str, bytes], ...]
    _known: dict[str, _Identity] = field(default_factory=dict[str, _Identity], compare=False, repr=False)
    """The identity each file had when its bytes were last read and equal to the captured ones; never another's."""
    _refused: list[str] = field(default_factory=list[str], compare=False, repr=False)
    """Why the package was refused, once it was: only a restart captures it anew."""

    @classmethod
    def capture(cls, root: Path) -> "SourceSnapshot":
        """Capture a bounded Python-only package tree.

        Raises:
            HeinzelError: If the tree is unavailable, unsupported or changed.
        """
        files: dict[str, bytes] = {}
        known: dict[str, _Identity] = {}
        size = 0
        for name, entry in _files(root):
            files[name], identity = _read(entry)
            if identity is not None:
                known[name] = identity
            size += len(files[name])
            if len(files) > _MAX_FILES or size > _MAX_BYTES:
                msg = "Source package exceeds bounds"
                raise HeinzelError(msg)
        if "__init__.py" not in files:
            msg = "Source package has no initializer"
            raise HeinzelError(msg)
        return cls(root, tuple(sorted(files.items())), known)

    def verify(self) -> None:
        """Compare the package on disk with the captured bytes; only files that changed since are read again.

        An import verifies several times, so reading every file each time cost seconds of each start. A refusal is
        final for this snapshot, also when the files come back: what ran in between is unknown.

        Raises:
            HeinzelError: If the package changed, now or at an earlier check.
            OSError: If a file cannot be read; the next check tries again.
        """
        if not self._refused:
            try:
                self._compare()
            except HeinzelError as error:
                self._refused.append(str(error))
        if self._refused:
            raise HeinzelError(self._refused[0])

    def _compare(self) -> None:
        missing = dict(self.files)
        changed = "Plugin source changed; restart is required"
        for name, entry in _files(self.root):
            captured = missing.pop(name, None)
            if captured is None:
                raise HeinzelError(changed)
            if self._known.get(name) == _identity(entry):
                continue
            data, identity = _read(entry)
            if data != captured:
                raise HeinzelError(changed)
            if identity is not None:
                self._known[name] = identity
        if missing:
            raise HeinzelError(changed)

    @cached_property
    def imports(self) -> tuple[tuple[str, tuple[str, ...] | None], ...]:
        """Every absolute import the source declares: the module, and the names a `from` import takes from it."""
        found: list[tuple[str, tuple[str, ...] | None]] = []
        for name, data in self.files:
            if not name.endswith(".py"):
                continue
            for node in ast.walk(ast.parse(data, filename=name)):
                if isinstance(node, ast.Import):
                    found += [(alias.name, None) for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    found.append((node.module, tuple(alias.name for alias in node.names)))
        return tuple(found)

    def digest(self) -> str:
        digest = hashlib.sha256()
        for name, data in self.files:
            digest.update(len(name.encode()).to_bytes(4, "big"))
            digest.update(name.encode())
            digest.update(len(data).to_bytes(8, "big"))
            digest.update(data)
        return digest.hexdigest()
