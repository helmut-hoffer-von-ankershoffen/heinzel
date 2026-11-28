"""Preserve historical identities and patch points across wheel replacement (ADR 0028).

Code that moved from a kernel leaf into spec or services keeps the leaf as its published path. A class keeps a resident
generation authoritative (`published_provider`), and a facade whose moved code reads module globals at call time keeps
setting a historical name there reaching the leaf that reads it (`keep_patch_points`). The facade stays a module that
only re-exports: it defines no class or function of its own.
"""

import sys
from collections.abc import Mapping
from types import ModuleType
from typing import cast

PatchPoints = Mapping[str, tuple[tuple[ModuleType, str], ...]]
"""For each historical name of a published path, the leaves and the names in them that the moved code reads."""


def published_provider[T](contract: type[T]) -> type[T]:
    """Keep a resident contract authoritative before its dependent models are built."""
    contract.__module__ = "heinzel.kernel._protocols"
    resident = sys.modules.get(contract.__module__)
    if resident is None:
        return contract
    return cast("type[T]", vars(resident).get(contract.__name__, contract))


def _points(module: ModuleType) -> PatchPoints:
    """The module's own `_PATCH_POINTS`, read from its namespace so no attribute of it can shadow the lookup."""
    return cast("PatchPoints", vars(module).get("_PATCH_POINTS", {}))


class PatchPointModule(ModuleType):
    """A published path whose historical names reach the leaves that read them, including deletion and restoration.

    The points are the module's own `_PATCH_POINTS`; a name it doesn't list changes only the published path.
    """

    def __setattr__(self, name: str, value: object) -> None:
        for leaf, target in _points(self).get(name, ()):
            setattr(leaf, target, value)
        super().__setattr__(name, value)

    def __delattr__(self, name: str) -> None:
        super().__delattr__(name)
        for leaf, target in _points(self).get(name, ()):
            delattr(leaf, target)


def keep_patch_points(name: str) -> None:
    """Make the loaded module `name` forward its `_PATCH_POINTS` names to the leaves that read them."""
    sys.modules[name].__class__ = PatchPointModule


__all__ = ["PatchPointModule", "PatchPoints", "keep_patch_points", "published_provider"]
