"""Installed, versioned view bundles: data declarations and bounded local asset reads (ADR 0094).

`ViewLet` lives in `heinzel.services.look._view_let` and the bounded reads in `heinzel.services.look._views`; both keep
this module as their `__module__`. The reads take their limits and reader from this module when they run, and setting
a name `ViewLet` reads here (a test's `monkeypatch`) still reaches it.
"""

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
from heinzel.services.look import _view_let
from heinzel.services.look import _views as _assets
from heinzel.services.look._views import (
    MAX_VIEW_FILE,
    MAX_VIEW_FILES,
    MAX_VIEW_FILM,
    MAX_VIEW_FILMS_TOTAL,
    MAX_VIEW_TOTAL,
    VIEW_FILMS,
    _bundle,
    _parts,
    _read,
    is_film,
    read_view_asset,
)
from heinzel.spec._published import PatchPoints, keep_patch_points

VIEW_ABI = _view_let.VIEW_ABI
MAX_ORDER = _view_let.MAX_ORDER
MAX_REFRESH = _view_let.MAX_REFRESH
MAX_TEXT = _view_let.MAX_TEXT
MAX_ACTIONS = _view_let.MAX_ACTIONS
ViewSlot = _view_let.ViewSlot
_ASSET = _view_let._ASSET  # noqa: SLF001 - the historical private name
ViewLet = _view_let.ViewLet
read_bundle_file = _assets.read_bundle_file

_assets.initialize_asset_source(cast("_assets.ViewAssetSource", sys.modules[__name__]))


# The globals `ViewLet` and the bundle reader read when they run, so a patch here reaches the leaf that reads it.
_PATCH_POINTS: PatchPoints = {
    name: ((_view_let, name),)
    for name in (
        "MAX_ACTIONS",
        "MAX_ORDER",
        "MAX_REFRESH",
        "MAX_TEXT",
        "NAME_PATTERN",
        "TypeAdapter",
        "_bundle",
        "_parts",
        "re",
        "replace",
    )
} | {"_read": ((_assets, "_read"),)}

# Explicit historical re-exports.
__all__ = [
    "MAX_ACTIONS",
    "MAX_ORDER",
    "MAX_REFRESH",
    "MAX_TEXT",
    "MAX_VIEW_FILE",
    "MAX_VIEW_FILES",
    "MAX_VIEW_FILM",
    "MAX_VIEW_FILMS_TOTAL",
    "MAX_VIEW_TOTAL",
    "NAME_PATTERN",
    "VIEW_ABI",
    "VIEW_FILMS",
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
    "is_film",
    "os",
    "re",
    "read_bundle_file",
    "read_view_asset",
    "replace",
    "stat",
    "sys",
]

keep_patch_points(__name__)
