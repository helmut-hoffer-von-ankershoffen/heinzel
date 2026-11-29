"""Preserve historical identities and patch points across wheel replacement (ADR 0028).

Code that moved from a kernel leaf into spec or services keeps the leaf as its published path. A class keeps a resident
generation authoritative (`published_provider`), and a facade whose moved code reads module globals at call time keeps
setting a historical name there reaching the leaf that reads it (`keep_patch_points`). The facade stays a module that
only re-exports: it defines no class or function of its own.
"""

import importlib
import sys
from collections.abc import Callable, Iterable, Mapping
from types import ModuleType
from typing import Any, cast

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


def published_leaves(resident_path: str, names: Iterable[str], leaves: Mapping[str, str]) -> dict[str, ModuleType]:
    """The modules behind a published path, by kind: a resident generation that holds every name, else the leaves.

    A process of the release that defined `names` at `resident_path` keeps that module for every kind across a wheel
    swap; otherwise each kind's leaf is imported now, by the module name the facade gives, so the facade's own load
    stays light.
    """
    resident = sys.modules.get(resident_path)
    if resident is not None and all(name in vars(resident) for name in names):
        return dict.fromkeys(leaves, resident)
    return {kind: importlib.import_module(module) for kind, module in leaves.items()}


def complete_generation(published: ModuleType, required: Iterable[str], load: Callable[[], ModuleType]) -> ModuleType:
    """The `_resident` module of `published`, read now, when it has every `required` name; else what `load` returns."""
    resident = cast("ModuleType", vars(published)["_resident"])
    return resident if all(hasattr(resident, name) for name in required) else load()


def publish_namespace(namespace: dict[str, Any], published: str, *, alias: bool = False) -> None:
    """Give the module's own classes and functions their historical `__module__`; adopt a complete resident module.

    A process that loaded the historical module before a wheel swap keeps it; a fresh module executed later then
    serves that resident namespace, so patches and class identities stay one. A facade that is still importing this
    module is partial and is never adopted. With `alias`, a module that is the whole published path (a same-module
    facade) also answers at it when nothing holds that path yet, so its classes resolve where their `__module__`
    says even when only this module was imported (built-in modules load lazily, ADR 0174).
    """
    name = namespace["__name__"]
    contract = {key for key, value in tuple(namespace.items()) if getattr(value, "__module__", None) == name}
    for value in tuple(namespace.values()):
        if getattr(value, "__module__", None) == name:
            value.__module__ = published
    resident = sys.modules.get(published)
    if (
        resident is not None
        and not getattr(getattr(resident, "__spec__", None), "_initializing", False)
        and contract <= vars(resident).keys()
    ):
        sys.modules[name] = resident
    elif alias and name in sys.modules:
        sys.modules.setdefault(published, sys.modules[name])


def keep_patch_points(name: str) -> None:
    """Make the loaded module `name` forward its `_PATCH_POINTS` names to the leaves that read them."""
    sys.modules[name].__class__ = PatchPointModule


__all__ = [
    "PatchPointModule",
    "PatchPoints",
    "complete_generation",
    "keep_patch_points",
    "publish_namespace",
    "published_leaves",
    "published_provider",
]
