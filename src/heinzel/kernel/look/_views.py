"""Installed, versioned view bundles: data declarations and bounded local asset reads (ADR 0094)."""

import hashlib
import os
import re
import stat
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Literal, cast

from pydantic import TypeAdapter

from heinzel.kernel._lets import NAME_PATTERN, Let
from heinzel.kernel.look._contributions import Effect
from heinzel.services.look import _views as _assets
from heinzel.services.look._views import (
    MAX_VIEW_FILE,
    MAX_VIEW_FILES,
    MAX_VIEW_TOTAL,
    _bundle,
    _parts,
    _read,
    read_view_asset,
)

VIEW_ABI = 1
MAX_ORDER = 9999
MAX_REFRESH = 86400
MAX_TEXT = 280
MAX_ACTIONS = 8
ViewSlot = Literal["page", "panel", "sidebar", "settings", "background"]
_ASSET = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,240}$")


@dataclass(frozen=True, kw_only=True, slots=True)
class ViewLet(Let):
    """A module-owned factory bundle; the head supplies the shared SDK, never another React runtime."""

    directory: Path
    source: str
    title: str
    fallback: str
    entry: str = "index.js"
    abi: int = VIEW_ABI
    slot: ViewSlot = "panel"
    order: int = 500
    refresh: int = 60
    section: str | None = None
    route: str | None = None
    actions: dict[str, Effect] = field(default_factory=dict[str, Effect])
    diagnostic: str | None = field(init=False, default=None)
    fingerprint: str = field(init=False)
    files: tuple[tuple[str, str], ...] = field(init=False, repr=False)

    def _validate_metadata(self) -> None:
        """Validate metadata and fingerprint exactly the files the head may serve.

        Raises:
            ValueError: If metadata, paths, sizes or the entry module are invalid.
        """
        if not NAME_PATTERN.fullmatch(self.name) or not NAME_PATTERN.fullmatch(self.source):
            msg = "View and source names must be module operation names"
            raise ValueError(msg)
        self._validate_numbers()
        for text in (self.title, self.fallback):
            if not text.strip() or len(text) > MAX_TEXT or any(not c.isprintable() for c in text):
                msg = "View titles and fallbacks need bounded, printable text"
                raise ValueError(msg)
        if self.route is not None and (not re.fullmatch(r"/[a-z0-9][a-z0-9/-]*", self.route) or "//" in self.route):
            msg = "A view route must be a fixed local page path"
            raise ValueError(msg)
        if self.slot == "page" and self.route is None:
            msg = "A page view must declare its route"
            raise ValueError(msg)
        self._validate_actions()
        if not self.entry.endswith(".js"):
            msg = "A view entry must be a JavaScript module"
            raise ValueError(msg)
        _parts(self.entry)

    def _validate_numbers(self) -> None:
        if any(type(value) is not int for value in (self.abi, self.order, self.refresh)):
            msg = "View ABI, order and refresh must be strict integers"
            raise ValueError(msg)
        if self.slot not in {"page", "panel", "sidebar", "settings", "background"} or self.abi < 1:
            msg = "Unsupported view slot or SDK ABI"
            raise ValueError(msg)
        if not 0 <= self.order <= MAX_ORDER or not 1 <= self.refresh <= MAX_REFRESH:
            msg = "View order or refresh is out of bounds"
            raise ValueError(msg)

    def _validate_actions(self) -> None:
        if len(self.actions) > MAX_ACTIONS or any(not NAME_PATTERN.fullmatch(name) for name in self.actions):
            msg = "A view has at most eight named actions"
            raise ValueError(msg)
        for action in self.actions.values():
            TypeAdapter(Effect).validate_python(action)

    def __post_init__(self) -> None:
        """Validate the declaration without making a broken optional view hide Python operations."""
        self._validate_metadata()
        if not self.directory.exists():
            # Editable Python installs remain useful before the independent frontend build has run.
            object.__setattr__(self, "files", ())
            object.__setattr__(self, "fingerprint", "")
            return
        try:
            files, fingerprint = _bundle(self.directory, self.entry)
        except (OSError, ValueError):
            files, fingerprint = (), ""
            object.__setattr__(self, "diagnostic", "Build this plugin's view bundle before opening its view")
        object.__setattr__(self, "files", files)
        object.__setattr__(self, "fingerprint", fingerprint)

    def prepared(self) -> "ViewLet":
        """Recheck an editable declaration after its independent frontend build."""
        return self if self.files else replace(self)


def read_bundle_file(root: Path, name: str) -> bytes:
    """Read through the historical reader patchpoint."""
    return _read(root, name)


_assets.initialize_asset_source(cast("_assets.ViewAssetSource", sys.modules[__name__]))


# Explicit historical re-exports.
__all__ = [
    "MAX_ACTIONS",
    "MAX_ORDER",
    "MAX_REFRESH",
    "MAX_TEXT",
    "MAX_VIEW_FILE",
    "MAX_VIEW_FILES",
    "MAX_VIEW_TOTAL",
    "NAME_PATTERN",
    "VIEW_ABI",
    "Effect",
    "Let",
    "Literal",
    "Path",
    "PurePosixPath",
    "TypeAdapter",
    "ViewLet",
    "ViewSlot",
    "_bundle",
    "_parts",
    "_read",
    "cast",
    "dataclass",
    "field",
    "hashlib",
    "os",
    "re",
    "read_bundle_file",
    "read_view_asset",
    "replace",
    "stat",
    "sys",
]
