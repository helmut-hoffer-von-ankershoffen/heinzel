"""Verified origins of the host runtime modules a captured plugin may import (stdlib, core, pydantic).

The host loads many modules on first use (ADR 0174), so a declared stdlib, core or pydantic module may not be in
`sys.modules` when a plugin's source is sealed. `HostRuntimeOrigins.load` finds such a module first and executes it
only when its spec already has a verified host origin, so a shadowing file on `sys.path` never runs.
"""

import importlib.util
import os
import sys
import sysconfig
from dataclasses import dataclass, field
from importlib import machinery
from importlib.machinery import ModuleSpec
from importlib.metadata import distribution
from pathlib import Path
from types import ModuleType
from typing import cast

from heinzel.spec._errors import HeinzelError

type _Folders = dict[str, tuple[tuple[int, int], str]]
"""Real folders by the name they were asked for, each with the device and inode it had then."""


def _real(path: str, folders: _Folders) -> str:
    """The real path of a file; its folder is resolved again only when another one stands there."""
    folder, name = os.path.split(path)
    if name in {"", ".", ".."} or os.path.islink(path):  # noqa: PTH114 - thousands of answers at every start
        return os.path.realpath(path)
    try:
        seen = os.stat(folder)  # noqa: PTH116 - as above
    except OSError:
        return os.path.realpath(path)
    identity = (seen.st_dev, seen.st_ino)
    if folder not in folders or folders[folder][0] != identity:  # another folder, or a link to one, took its place
        folders[folder] = (identity, os.path.realpath(folder))
    return os.path.join(folders[folder][1], name)  # noqa: PTH118 - as above


def _inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


@dataclass(frozen=True)
class HostRuntimeOrigins:
    """Where this process's own stdlib, core and pydantic files live."""

    stdlib: str
    site_roots: tuple[str, ...]
    core_root: str
    pydantic_files: frozenset[str]
    folders: _Folders = field(default_factory=dict[str, tuple[tuple[int, int], str]], compare=False, repr=False)
    """Real folders by the name they were asked for: one seal asks a thousand times about a few dozen."""

    @classmethod
    def current(cls) -> "HostRuntimeOrigins":
        """Read the running host's origins.

        Raises:
            HeinzelError: If the core or pydantic origin cannot be verified.
        """
        core_file = vars(sys.modules["heinzel"]).get("__file__")
        if not isinstance(core_file, str):
            msg = "The host core runtime has no verifiable origin"
            raise HeinzelError(msg)
        dist = distribution("pydantic")
        if dist.files is None:
            msg = "The host pydantic manifest is unavailable"
            raise HeinzelError(msg)
        locations = [dist.locate_file(item) for item in dist.files]
        if any(not isinstance(location, Path) for location in locations):
            msg = "The host pydantic manifest has unsupported locations"
            raise HeinzelError(msg)
        folders: _Folders = {}
        return cls(
            os.path.realpath(sysconfig.get_path("stdlib")),
            tuple(os.path.realpath(sysconfig.get_path(key)) for key in ("purelib", "platlib")),
            os.path.dirname(os.path.realpath(core_file)),  # noqa: PTH120 - compared as text below
            frozenset(_real(str(location), folders) for location in locations),
            folders,
        )

    def trusted(self, spec: ModuleSpec, file: object) -> bool:
        """Whether a spec comes from the host's own stdlib, core or pydantic files.

        Raises:
            HeinzelError: If a built-in or frozen loader or a recorded origin changed.
        """
        origin = spec.origin
        if origin in {"built-in", "frozen"}:
            expected = machinery.BuiltinImporter if origin == "built-in" else machinery.FrozenImporter
            canonical = expected.find_spec(spec.name)
            if cast("object", spec.loader) is not expected or canonical is None or canonical.origin != origin:
                msg = "A host runtime loader changed"
                raise HeinzelError(msg)
            return True
        if not isinstance(origin, str) or file != origin:
            msg = "A host runtime origin changed"
            raise HeinzelError(msg)
        path = _real(origin, self.folders)
        top = spec.name.split(".")[0]
        valid = (
            (top == "heinzel" and _inside(path, self.core_root))
            or (top == "pydantic" and path in self.pydantic_files)
            or (
                top in sys.stdlib_module_names
                and _inside(path, self.stdlib)
                and not any(_inside(path, site) for site in self.site_roots)
                and not {"site-packages", "dist-packages"}.intersection(Path(path[len(self.stdlib) :]).parts)
            )
        )
        loaders = (machinery.SourceFileLoader, machinery.SourcelessFileLoader, machinery.ExtensionFileLoader)
        return valid and isinstance(spec.loader, loaders)

    def load(self, name: str) -> ModuleType:
        """Import a declared host runtime module that is not loaded yet, only from a verified origin.

        Raises:
            HeinzelError: If the module is unavailable or its origin is unverified.
        """
        self.folders.clear()  # this module is about to run, so its whole path is resolved anew
        try:
            spec = importlib.util.find_spec(name)
        except (ImportError, ValueError):
            spec = None
        if spec is None:
            msg = f"A declared host runtime module is not available: {name}"
            raise HeinzelError(msg)
        if spec.name != name or not self.trusted(spec, spec.origin if spec.has_location else None):
            msg = f"A declared host runtime origin is unverified: {name}"
            raise HeinzelError(msg)
        return importlib.import_module(name)


def is_submodule(package: ModuleType, name: str) -> bool:
    """Whether a not yet loaded name is a submodule of a loaded package; finding it executes no code."""
    if vars(package).get("__path__") is None:
        return False
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False
