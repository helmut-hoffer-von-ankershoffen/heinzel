"""Heads reach the kernel only through KernelView and the protocols built on it (K5b).

Every kernel a head annotates is a KernelView protocol, every member a head reads on such a kernel is declared by
that protocol, and both head fixtures provide exactly that surface. So the structural fake and the real kernel stay
interchangeable for every head.
"""

import ast
import inspect
from pathlib import Path
from typing import Protocol

import pytest

from heinzel.kernel._head_view import HeadKernel, OperationKernel
from heinzel.spec import KernelView
from heinzel.testing.heads import FakeKernel, RealKernelFixture

pytestmark = pytest.mark.unit

HEADS = Path(__file__).resolve().parents[3] / "src" / "heinzel" / "heads"
VIEWS: dict[str, type[Protocol]] = {
    "KernelView": KernelView,
    "OperationKernel": OperationKernel,
    "HeadKernel": HeadKernel,
}
CONCRETE = {"Kernel", "FakeKernel", "RealKernelFixture"}
COMPOSITION_ROOTS = {
    # Composition roots that construct a concrete kernel; they may only shrink. Each fresh kernel is then used
    # through HeadKernel only.
    ("cli/_join.py", "Kernel"),
    ("cli/_setup.py", "Kernel"),
}
CONCRETE_ANNOTATIONS = {
    # Concrete kernel annotations awaiting lane D (heads); they may only shrink.
    ("daemon_recovery.py", "_selected_recovery_kernel", "Kernel"),
}


def members(view: type) -> set[str]:
    return {name for cls in view.__mro__ if cls is not object for name in vars(cls) if not name.startswith("_")}


def names(annotation: ast.expr | None) -> set[str]:
    """The identifiers an annotation names, including those in string (forward) annotations."""
    if annotation is None:
        return set()
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        try:
            annotation = ast.parse(annotation.value, mode="eval").body
        except SyntaxError:
            return set()
    found: set[str] = set()
    for node in ast.walk(annotation):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found |= names(node)
    return found


def view_of(annotation: ast.expr | None) -> str | None:
    matched = [name for name in VIEWS if name in names(annotation)]
    return matched[0] if len(matched) == 1 else None


def head_files() -> list[tuple[str, ast.Module]]:
    return [
        (path.relative_to(HEADS).as_posix(), ast.parse(path.read_text(encoding="utf-8")))
        for path in sorted(HEADS.rglob("*.py"))
    ]


def functions(tree: ast.AST) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    return [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]


def typed_kernels(function: ast.FunctionDef | ast.AsyncFunctionDef, owner: dict[str, str]) -> dict[ast.expr, str]:
    """Kernel-typed expressions in a function: annotated parameters and annotated attributes of `self`."""
    arguments = function.args
    parameters = {
        argument.arg: view
        for argument in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]
        if (view := view_of(argument.annotation))
    }
    found: dict[ast.expr, str] = {}
    for node in ast.walk(function):
        if not isinstance(node, ast.Attribute):
            continue
        value = node.value
        if isinstance(value, ast.Name) and value.id in parameters:
            found[node] = parameters[value.id]
        elif (
            isinstance(value, ast.Attribute)
            and isinstance(value.value, ast.Name)
            and value.value.id == "self"
            and value.attr in owner
        ):
            found[node] = owner[value.attr]
    return found


def class_attributes(tree: ast.AST) -> dict[ast.FunctionDef | ast.AsyncFunctionDef, dict[str, str]]:
    """Map each method to the kernel-typed attributes its class declares (`kernel: HeadKernel`)."""
    owners: dict[ast.FunctionDef | ast.AsyncFunctionDef, dict[str, str]] = {}
    for cls in (node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)):
        declared: dict[str, str] = {}
        for item in ast.walk(cls):
            if isinstance(item, ast.AnnAssign) and (view := view_of(item.annotation)):
                target = item.target
                if isinstance(target, ast.Name):
                    declared[target.id] = view
                elif isinstance(target, ast.Attribute):
                    declared[target.attr] = view
        for method in functions(cls):
            owners.setdefault(method, {}).update(declared)
    return owners


def test_protocols_extend_kernel_view():
    for view in (OperationKernel, HeadKernel):
        assert KernelView in view.__mro__
        assert members(KernelView) <= members(view)


def test_heads_read_only_declared_view_members():
    undeclared = []
    checked = 0
    for path, tree in head_files():
        owners = class_attributes(tree)
        for function in functions(tree):
            for node, view in typed_kernels(function, owners.get(function, {})).items():
                checked += 1
                if node.attr not in members(VIEWS[view]):
                    undeclared.append(f"{path}:{node.lineno} {view}.{node.attr}")
    assert checked > 100, "the scan no longer finds the heads' kernel reads"
    assert undeclared == []


def test_heads_annotate_kernels_only_as_kernel_view_protocols():
    concrete = set()
    for path, tree in head_files():
        for function in functions(tree):
            arguments = function.args
            annotated = [
                *(argument.annotation for argument in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]),
                function.returns,
            ]
            concrete |= {(path, function.name, name) for item in annotated for name in names(item) & CONCRETE}
        concrete |= {
            (path, "<attribute>", name)
            for node in ast.walk(tree)
            if isinstance(node, ast.AnnAssign)
            for name in names(node.annotation) & CONCRETE
        }
    assert concrete == CONCRETE_ANNOTATIONS


def test_heads_construct_concrete_kernels_only_in_known_composition_roots():
    constructed = {
        (path, node.func.id)
        for path, tree in head_files()
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in CONCRETE
    }
    assert constructed == COMPOSITION_ROOTS


@pytest.mark.parametrize("fixture", [FakeKernel, RealKernelFixture])
def test_fixtures_provide_exactly_the_head_surface(settings, fixture):
    kernel = fixture(settings=settings)
    public = {name for name in dir(kernel) if not name.startswith("_")}
    assert members(HeadKernel) <= public
    assert public - members(HeadKernel) <= {"capability_settings"}
    for name in members(KernelView):
        declared = inspect.signature(getattr(KernelView, name))
        assert list(inspect.signature(getattr(kernel, name)).parameters) == list(declared.parameters)[1:]
