"""Kernel leaves that define code only get fewer: new classes and functions go to spec or services (refactor 0.9.59).

A leaf is a module under `src/heinzel/kernel/` other than a package's `__init__.py`. It bears definitions when its top
level has a class or a function; a facade that only re-exports names does not. The baseline lists every bearing leaf.
A leaf that is not listed may not start defining code, and a listed leaf that no longer does leaves the list, so the
count only falls. It started at 75 leaves, 43 of them the ones the refactor plan moves (K1 to K4).
"""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
KERNEL = ROOT / "src/heinzel/kernel"
BASELINE = ROOT / "tests/fixtures/kernel-definition-leaves.txt"
START = 75
"""Definition-bearing kernel leaves when the ratchet started; the baseline may never list more."""
DEFINITIONS = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)

pytestmark = pytest.mark.unit


def bears_definitions(source: str) -> bool:
    """Whether a module's top level defines a class or a function."""
    return any(isinstance(node, DEFINITIONS) for node in ast.parse(source).body)


def bearing_leaves(kernel: Path = KERNEL, root: Path = ROOT) -> set[str]:
    """The kernel leaves that define code, by repository path."""
    return {
        path.relative_to(root).as_posix()
        for path in kernel.rglob("*.py")
        if path.name != "__init__.py" and bears_definitions(path.read_text(encoding="utf-8"))
    }


def baseline() -> set[str]:
    """The leaves the baseline still allows to define code."""
    lines = BASELINE.read_text(encoding="utf-8").splitlines()
    return {line for line in lines if line and not line.startswith("#")}


def problems(now: set[str], allowed: set[str]) -> list[str]:
    """What breaks the ratchet: a leaf that starts defining code, or a baseline entry that no longer does."""
    found = [
        f"{path} defines code in the kernel: put it in spec or services behind a facade"
        for path in sorted(now - allowed)
    ]
    found += [f"{path} no longer defines code: delete it from the baseline" for path in sorted(allowed - now)]
    return found


def test_definition_bearing_kernel_leaves_only_get_fewer() -> None:
    assert problems(bearing_leaves(), baseline()) == []


def test_the_baseline_never_lists_more_than_at_the_start() -> None:
    assert len(baseline()) <= START


def test_the_ratchet_refuses_a_new_bearing_leaf_and_a_stale_entry() -> None:
    found = problems({"src/heinzel/kernel/_old.py", "src/heinzel/kernel/_new.py"}, {"src/heinzel/kernel/_old.py"})
    assert found == [
        "src/heinzel/kernel/_new.py defines code in the kernel: put it in spec or services behind a facade"
    ]
    stale = problems(set(), {"src/heinzel/kernel/_gone.py"})
    assert stale == ["src/heinzel/kernel/_gone.py no longer defines code: delete it from the baseline"]
    assert problems({"src/heinzel/kernel/_old.py"}, {"src/heinzel/kernel/_old.py"}) == []


def test_only_top_level_classes_and_functions_count(tmp_path: Path) -> None:
    kernel = tmp_path / "src/heinzel/kernel"
    (kernel / "sub").mkdir(parents=True)
    (kernel / "__init__.py").write_text("def boot():\n    pass\n")
    (kernel / "_facade.py").write_text("from heinzel.spec._x import X\n\nY = X\n__all__ = ['X', 'Y']\n")
    (kernel / "_typed.py").write_text("from typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    import os\n")
    (kernel / "_function.py").write_text("def run():\n    pass\n")
    (kernel / "sub" / "_class.py").write_text("class Thing:\n    pass\n")
    (kernel / "sub" / "_async.py").write_text("async def wait():\n    pass\n")

    assert bearing_leaves(kernel, tmp_path) == {
        "src/heinzel/kernel/_function.py",
        "src/heinzel/kernel/sub/_class.py",
        "src/heinzel/kernel/sub/_async.py",
    }
