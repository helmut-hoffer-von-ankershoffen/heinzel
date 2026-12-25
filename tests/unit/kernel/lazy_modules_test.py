"""Built-in module implementations load on first use, and their declarations stay cheap to import (ADR 0174).

Each file under `heinzel.modules` lists in `__lazy_modules__` (PEP 810) the built-in modules it imports at module level
but uses only inside functions. Python 3.15 binds those names lazily: the file of the implementation loads when an
operation, job, provider or service first touches the name, never while the kernel discovers the module. Ruff's
TID255 refuses an entry that the declaration resolves at import anyway; this test refuses the opposite, an import only
functions use that is missing from the list, and an entry nothing imports.
"""

import ast
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[3]
SOURCE = REPO / "src"
MODULES = SOURCE / "heinzel" / "modules"
PREFIX = "heinzel.modules."
LAZY = "__lazy_modules__"
# Implementations the CLI's start (`hz --version`, `hz --help`) must never load: each is behind an operation, a job
# or a provider that only a call reaches. A sentinel that loads again means a declaration started to use it.
UNLOADED_AT_START = (
    "heinzel.modules.org._reminder_service",
    "heinzel.modules.org._reminder_worker",
    "heinzel.modules.system.plugin._sources",
    "heinzel.modules.system.updater._schedule",
    "heinzel.modules.heinzel._interactive_turn",
    "heinzel.modules.system.claude._scan",
)


def _files() -> Iterator[tuple[str, ast.Module]]:
    for path in sorted(MODULES.rglob("*.py")):
        parts = list(path.relative_to(SOURCE).with_suffix("").parts)
        name = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        yield name, ast.parse(path.read_text(encoding="utf-8"))


def _declared(tree: ast.Module) -> list[str] | None:
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == LAZY for t in node.targets):
            value = ast.literal_eval(node.value)
            assert isinstance(value, list), f"{LAZY} is a literal list, so ruff and this test can read it"
            return value
    return None


def _imports(tree: ast.Module) -> dict[str, set[str]]:
    """The built-in modules a file imports at module level, with the names each import binds."""
    found: dict[str, set[str]] = {}
    # A file that an older hz in memory may load asks first whether that hz has what the rest of it needs.
    asked = [node for node in tree.body if isinstance(node, ast.If) and "hasattr(" in ast.unparse(node.test)]
    for node in [*tree.body, *(inner for condition in asked for inner in condition.body)]:
        if isinstance(node, ast.ImportFrom) and node.level == 0 and (node.module or "").startswith(PREFIX):
            found.setdefault(node.module or "", set()).update(alias.asname or alias.name for alias in node.names)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith(PREFIX):
                    found.setdefault(alias.name, set()).add(alias.asname or alias.name.partition(".")[0])
    return found


class _Immediate(ast.NodeVisitor):
    """Names the file's own execution reads; like ruff's TID255 at the project's target, annotations count."""

    def __init__(self) -> None:
        self.names: set[str] = set()

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            self.names.add(node.id)

    def _signature(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) -> None:
        arguments = node.args
        for default in [*arguments.defaults, *(d for d in arguments.kw_defaults if d is not None)]:
            self.visit(default)
        if isinstance(node, ast.Lambda):
            return
        for decorator in node.decorator_list:
            self.visit(decorator)
        every = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg]
        for argument in every:
            if argument is not None and argument.annotation is not None:
                self.visit(argument.annotation)
        if node.returns is not None:
            self.visit(node.returns)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._signature(node)  # the body runs only when called

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._signature(node)

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self._signature(node)


def _immediate(tree: ast.Module) -> set[str]:
    visitor = _Immediate()
    for node in tree.body:
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            visitor.visit(node)
    return visitor.names


def test_a_declaration_imports_lazily_every_implementation_only_its_functions_use() -> None:
    problems: list[str] = []
    for name, tree in _files():
        declared = _declared(tree)
        imports = _imports(tree)
        immediate = _immediate(tree)
        needed = sorted(module for module, bound in imports.items() if not bound & immediate)
        listed = declared or []
        if declared is not None and (not declared or declared != sorted(set(declared))):
            problems.append(f"{name}: {LAZY} is empty, repeats or is unsorted")
        problems += [f"{name}: add {module!r} to {LAZY}" for module in needed if module not in listed]
        problems += [
            f"{name}: {module!r} in {LAZY} is no module-level built-in import"
            for module in listed
            if module not in imports
        ]
    assert problems == []


def test_the_check_reads_function_bodies_as_later_and_declarations_as_now() -> None:
    tree = ast.parse(
        "from heinzel.modules.a._service import Service, helper\n"
        "from heinzel.modules.a._models import Settings\n"
        "from heinzel.modules.a._render import render\n"
        "module.settings(Settings)\n"
        "@module.operation(render=lambda value: render(value))\n"
        "def show(service: Service) -> str:\n"
        "    return helper()\n"
    )
    imports, immediate = _imports(tree), _immediate(tree)
    assert sorted(m for m, bound in imports.items() if not bound & immediate) == ["heinzel.modules.a._render"]


PROBE_SECONDS = 60  # one probe boots Python and imports every built-in module


def _probe(code: str) -> dict[str, list[str]]:
    environment = {key: value for key, value in os.environ.items() if not key.startswith("HZ_")}
    result = subprocess.run(
        [sys.executable, "-I", "-c", code],
        capture_output=True,
        text=True,
        check=False,
        env=environment,
        timeout=scaled(PROBE_SECONDS),
    )
    assert result.returncode == 0, result.stderr[-4000:]
    found: dict[str, list[str]] = json.loads(result.stdout.splitlines()[-1])
    return found


@pytest.mark.timeout(PROBE_SECONDS + 10)  # outlast the probe, or the 5 s unit limit kills the test first
def test_the_cli_start_declares_every_module_without_loading_the_implementations() -> None:
    probe = _probe(
        "import json, sys\n"
        "from heinzel.kernel import boot\n"
        "from heinzel.heads import cli\n"
        "kernel = boot(builtin_only=True)\n"
        "cli.build(kernel)\n"
        f"print(json.dumps({{'loaded': sorted(m for m in {list(UNLOADED_AT_START)!r} if m in sys.modules),\n"
        "  'modules': [r.qualname for r in kernel.modules]}))\n"
    )
    assert probe["loaded"] == []
    assert {"system", "org", "heinzel", "system.daemon"} <= set(probe["modules"])


@pytest.mark.timeout(PROBE_SECONDS + 10)  # outlast the probe, or the 5 s unit limit kills the test first
def test_every_lazy_binding_of_a_built_in_module_resolves() -> None:
    """A lazy name that names nothing fails at its first call; resolve them all here instead."""
    probe = _probe(
        "import importlib, json, pkgutil, sys\n"
        "import heinzel.modules as root\n"
        "names = [root.__name__] + [i.name for i in pkgutil.walk_packages(root.__path__, root.__name__ + '.')]\n"
        "broken, resolved = [], 0\n"
        "for name in names:\n"
        "    module = importlib.import_module(name)\n"
        "    for key in [k for k, v in vars(module).items() if type(v).__name__ == 'lazy_import']:\n"
        "        try:\n"
        "            getattr(module, key)\n"
        "            resolved += 1\n"
        "        except Exception as exc:\n"
        "            broken.append(f'{name}.{key}: {type(exc).__name__}: {exc}')\n"
        "print(json.dumps({'broken': broken, 'resolved': [str(resolved)]}))\n"
    )
    assert probe["broken"] == []
    assert int(probe["resolved"][0]) > 0


@pytest.mark.timeout(PROBE_SECONDS + 10)  # outlast the probe, or the 5 s unit limit kills the test first
def test_the_resident_manifest_records_the_lazy_bindings_a_booted_process_still_holds() -> None:
    """After an in-place update, a pending binding loads the new file: the manifest lists it like a function import."""
    record = REPO / "tests/fixtures/published_resident/record.py"
    probe = _probe(
        "import ast, importlib.util, json, sys\n"
        f"spec = importlib.util.spec_from_file_location('record', {str(record)!r})\n"
        "record = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(record)\n"
        "from heinzel.kernel import boot\n"
        "boot(builtin_only=True)\n"
        "import heinzel.modules.org as org\n"
        "tree = ast.parse(open(org.__file__, encoding='utf-8').read())\n"
        "found = sorted({target for target, _ in record._pending(org.__name__, True, tree, org)})\n"
        "print(json.dumps({'targets': found, 'loaded': [m for m in found if m in sys.modules]}))\n"
    )
    assert "heinzel.modules.org._reminder_service" in probe["targets"]
    assert probe["loaded"] == []
