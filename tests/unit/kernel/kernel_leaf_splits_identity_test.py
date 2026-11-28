"""Kernel leaves the 0.9.59 sweep split keep their published path, identities and seams for the part that moved.

The part that needs no kernel type moved to spec or services; the part that holds a kernel type stays in the leaf and
re-exports the moved names. Each moved class and function keeps the kernel path as its `__module__`, pickles name it,
the leaf's own code reads the moved names at the kernel path at call time, and a moved module loaded fresh beneath a
process that holds the published module serves that resident namespace instead of defining a class again.
"""

import ast
import importlib
import inspect
import pickle
import sys
from pathlib import Path
from types import ModuleType
from typing import cast

import pytest

pytestmark = pytest.mark.unit

PAIRS = [
    ("heinzel.kernel._exposure", "heinzel.spec._head_exposure"),
    ("heinzel.kernel._exposure", "heinzel.spec._login_exposure"),
    ("heinzel.kernel._bindings", "heinzel.spec._capability_bindings"),
    ("heinzel.kernel._bindings", "heinzel.services.core._capability_routing"),
    ("heinzel.kernel._bindings", "heinzel.services.core._capabilities"),
]


def _defined(module: ModuleType) -> set[str]:
    """The classes and functions the module's own file defines at its top level (not imported, not dunders)."""
    tree = ast.parse(Path(cast("str", module.__file__)).read_text(encoding="utf-8"))
    kinds = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    return {node.name for node in tree.body if isinstance(node, kinds)}


def _moved(home: ModuleType, published: str) -> dict[str, object]:
    """The classes and functions the moved module defines itself, by name."""
    return {
        name: vars(home)[name] for name in _defined(home) if getattr(vars(home)[name], "__module__", None) == published
    }


@pytest.mark.parametrize(("published", "home"), PAIRS)
def test_every_moved_definition_is_the_published_object_and_pickles_by_it(published, home):
    kernel, moved = importlib.import_module(published), importlib.import_module(home)
    own = _moved(moved, published)
    assert own, home
    for name, value in own.items():
        assert getattr(kernel, name) is value, name
        assert (value.__module__, value.__qualname__) == (published, name)  # type: ignore[attr-defined]
        if inspect.isclass(value):
            reference = f"c{published}\n{name}\np0\n.".encode()
            assert pickle.dumps(value, protocol=0) == reference
            assert pickle.loads(reference) is value  # noqa: S301 - fixed class reference in test


@pytest.mark.parametrize("published", sorted({published for published, _ in PAIRS}))
def test_the_published_leaf_still_defines_only_what_needs_the_kernel(published):
    kernel = importlib.import_module(published)
    homes = [importlib.import_module(home) for path, home in PAIRS if path == published]
    assert kernel not in homes
    moved = {name for home in homes for name in _moved(home, published)}
    own = _defined(kernel)
    for name, value in vars(kernel).items():
        definition = inspect.isclass(value) or inspect.isfunction(value)
        if definition and value.__module__ == published and not name.startswith("__"):
            assert (name in own) != (name in moved), name


@pytest.mark.parametrize(("published", "home"), PAIRS)
def test_a_moved_home_loaded_after_a_swap_serves_the_resident_published_module(published, home, monkeypatch):
    """A process that holds the published module keeps its classes: the fresh home adopts that namespace."""
    moved = importlib.import_module(home)
    resident = ModuleType(published)
    resident.__dict__.update(vars(importlib.import_module(published)))
    package, _, leaf = home.rpartition(".")
    monkeypatch.setitem(sys.modules, published, resident)
    monkeypatch.delitem(sys.modules, home)
    monkeypatch.delattr(importlib.import_module(package), leaf)
    fresh = importlib.import_module(home)
    assert fresh is resident
    for name in _moved(moved, published):
        assert getattr(fresh, name) is getattr(moved, name)


def test_exposed_reads_restricts_at_the_published_path(monkeypatch):
    from heinzel.kernel import _exposure

    calls = []

    class Kernel:
        def lets(self, kind):
            return [("record", type("Op", (), {"private": False, "heads": None, "func": None})())]

        def available(self, func):
            return True

    def refuse(heads, head):
        calls.append(head)
        return True

    monkeypatch.setattr(_exposure, "restricts", refuse)
    assert _exposure.exposed(Kernel(), "cli") == []  # type: ignore[arg-type]
    assert calls == ["cli"]


def test_the_kernel_entry_still_names_the_moved_objects():
    import heinzel.kernel
    from heinzel.spec import _head_exposure

    for name in ("ServedTool", "ServedTools", "command_words", "restricts", "MCP_HTTP", "MCP_STDIO"):
        assert getattr(heinzel.kernel, name) is getattr(_head_exposure, name), name


def test_a_patch_at_the_bindings_path_reaches_every_leaf_that_reads_the_name(monkeypatch):
    from heinzel.kernel import _bindings
    from heinzel.services.core import _capabilities, _capability_routing

    monkeypatch.setattr(_bindings, "_SHOWN", 3)
    assert (_capability_routing._SHOWN, _capabilities._SHOWN) == (3, 3)
    monkeypatch.setattr(_bindings, "_wrap", marker := object())
    assert _capability_routing._wrap is marker
    assert _capabilities._wrap is marker
    monkeypatch.undo()
    assert _capabilities._SHOWN == _capability_routing._SHOWN == 80


def test_the_bindings_path_keeps_every_historical_name():
    from heinzel.kernel import _bindings

    for name in _bindings._HISTORICAL:
        leaf = _bindings._PATCH_POINTS[name][0][0]
        assert getattr(_bindings, name) is vars(leaf)[name], name
