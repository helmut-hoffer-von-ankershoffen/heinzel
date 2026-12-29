"""Cross-version imports stay working: a move or a new name must break this fast test, not only the macOS e2e.

Two kinds of code run across a version boundary:

- `hz system update` replaces the installed files while the published process keeps its booted modules in
  memory. Each import that process makes later, inside a function, loads a file of the new tree, and that file
  takes names from the old modules in memory. Updates start from 0.9.66 or later (ADR 0180), so
  `tests/fixtures/published_resident/0.9.66.txt.gz` records that release's modules in memory after boot with their
  runtime names, the classes each of them defines and the imports made inside functions (`record.py` says how to
  record one).
- A class that moved keeps one identity: a published process that holds it from the old file must never load a
  second definition from the new one, and in the current tree the old path re-exports the very same object.
"""

import ast
import gzip
import importlib
import importlib.util
import runpy
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import MappingProxyType

import pytest

# Parsing the source tree takes seconds on a loaded runner: the integration limit, scaled by CI.
pytestmark = [pytest.mark.unit, pytest.mark.timeout(15)]

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "src"
MANIFESTS = REPO / "tests/fixtures/published_resident"
# What users update from.
VERSIONS = (
    "0.9.66",
    "0.9.98",
    "0.9.98-web",
    "0.9.98-daemon",
    "0.9.99rc33",
    "0.9.99rc33-web",
    "0.9.99rc62",
    "0.9.99rc62-web",
    "0.9.99rc74",
    "0.9.99rc74-web",
    "0.9.99rc74-daemon",
    "0.9.99rc93",
    "0.9.99rc93-web",
    "0.9.99rc93-daemon",
)
"""The oldest release users update from (ADR 0180), the one everybody on Stable has, the last one with the channel Dev's
earlier names, one whose web app shows a chat's cards, the first one with jobs for a Heinzel, and the newest: as a
command after boot, the later five as the web server after a window opened, and three as the background service after
its first job too. Another process replaces their files, and they go on with what they hold until they restart."""
DEFINING = VERSIONS  # recorded with their `define` lines
UPDATER = "heinzel.modules.system.updater"
# Packages the kernel move (KERNEL-HARNESS-056) fills: loading a moved resident class here
# after a swap bypasses its compatibility facade. Helper and package loads alone are harmless.
FACADE_ONLY = ("heinzel.spec", "heinzel.services")
# The plugin test harness: its functions import heads only inside a plugin's own tests, never in a running hz that
# finishes its update, so its function-level imports are not swap imports.
TEST_HARNESS = ("heinzel.testing",)

# Imports inside functions of a published version that already failed after a swap to a newer tree before the
# check existed (version skew of those heads and renderers, not of the update path). This list may only shrink.
KNOWN_BROKEN: dict[str, set[str]] = {version: set() for version in VERSIONS}

# Classes the published release holds that a fresh file of the current tree defines again. Only shrinks.
KNOWN_SPLIT: dict[str, set[str]] = {version: set() for version in VERSIONS}

# The pre-0.9.66 daemon recovery console, removed with its kernel ports (ADR 0180). No update runs it: only a person
# did, in a fresh interpreter of the release they asked for.
RETIRED_MODULES = (
    "heinzel.heads.daemon_recovery",
    "heinzel.kernel._daemon_recovery",
    "heinzel.spec._daemon_recovery",
    "heinzel.modules.system.daemon._interrupted_update_recovery",
    "heinzel.modules.system.daemon._legacy_retirement",
    "heinzel.modules.system.daemon._package_handover_recovery",
    # The cleanup of servers that apps before 0.9.54 left: only `hz ui attach` and a starting web service asked for
    # it, each in a fresh process of its own release.
    "heinzel.modules.system.lifecycle._strays",
    # The updater's rules for Dev, now `_schedule_early`: the web server that updates itself holds them from its start,
    # and `hz system update` reads the minimum age from them before anything is installed.
    "heinzel.modules.system.updater._schedule_edge",
)
RETIRED_NAMES = {
    "EDGE_WHEEL_PREFIX",  # Dev's names up to 0.9.99; no file of this tree asks a published kernel for them
    "EdgeRelease",
    "DaemonLegacyRecovery",
    "DaemonPackageHandoverRecovery",
    "DaemonRecoveryPlan",
    "DaemonRecoveryResult",
    "DaemonRecoverySelection",
    "_daemon_recovery",
}


@dataclass(frozen=True, slots=True)
class Call:
    """A call that a module in memory makes on `name` of `target`: so many arguments, and these by name."""

    importer: str
    target: str
    name: str
    count: int
    named: tuple[str, ...] = ()


@dataclass
class Published:
    resident: dict[str, set[str]] = field(default_factory=dict[str, set[str]])
    defines: dict[str, set[str]] = field(default_factory=dict[str, set[str]])
    lazy: list[tuple[str, str, list[str]]] = field(default_factory=list[tuple[str, str, list[str]]])
    takes: dict[str, set[str]] = field(default_factory=dict[str, set[str]])
    fields: dict[str, set[str]] = field(default_factory=dict[str, set[str]])
    calls: list["Call"] = field(default_factory=list["Call"])

    def has(self, module: str, name: str) -> bool:
        return name in self.resident.get(module, set()) or f"{module}.{name}" in self.resident


def published(version: str) -> Published:
    record = Published()
    header, *lines = gzip.decompress((MANIFESTS / f"{version}.txt.gz").read_bytes()).decode().splitlines()
    assert header == f"version {version.partition('-')[0]}", f"record {version} again with record.py"
    for line in lines:
        kind, *rest = line.split(" ")
        if kind in {"resident", "planned"}:  # both are the older files by the time the new ones are there
            record.resident[rest[0]] = set(rest[1:])
        elif kind == "define":
            record.defines[rest[0]] = set(rest[1:])
        elif kind == "takes":
            record.takes[rest[0]] = set(rest[1].split(",")) if len(rest) > 1 else set()
        elif kind == "fields":
            record.fields[f"{rest[0]}.{rest[1]}"] = set(rest[2:])
        elif kind == "call":
            record.calls.append(
                Call(rest[0], rest[1], rest[2], int(rest[3]), tuple(rest[4].split(",")) if rest[4:] else ())
            )
        elif kind == "lazy" and not rest[0].startswith(TEST_HARNESS):
            record.lazy.append((rest[0], rest[1], rest[2].split(",") if len(rest) > 2 else []))
    return record


class _Parsed(dict[str, tuple[ast.Module, bool] | None]):
    """Module name to (AST, is package); a file is parsed on first lookup, so a probe pays only for what it reads."""

    def __init__(self, paths: dict[str, Path]) -> None:
        super().__init__()
        self.paths = paths
        self.update(dict.fromkeys(paths))  # None until parsed

    def __getitem__(self, module: str) -> tuple[ast.Module, bool]:
        value = super().__getitem__(module)
        if value is None:
            path = self.paths[module]
            value = (ast.parse(path.read_text()), path.name == "__init__.py")
            self[module] = value
        return value


class Tree:
    """The current source tree, read without importing it."""

    def __init__(self, root: Path) -> None:
        paths: dict[str, Path] = {}
        for path in (root / "heinzel").rglob("*.py"):
            parts = list(path.relative_to(root).with_suffix("").parts)
            paths[".".join(parts[:-1] if parts[-1] == "__init__" else parts)] = path
        self.modules = _Parsed(paths)
        self._names: dict[str, tuple[ast.Module, frozenset[str]]] = {}

    @property
    def packages(self) -> frozenset[str]:
        paths = self.modules.paths
        return frozenset(n for n, file in self.modules.items() if (file[1] if file else paths[n].stem == "__init__"))

    def defines(self, module: str, name: str) -> bool:
        if f"{module}.{name}" in self.modules:
            return True
        return name in self.defined_names(module)

    def defined_names(self, module: str) -> frozenset[str]:
        """Names anywhere in the file, preserving the cross-version model's broad definition.

        A swap asks each file hundreds of times: walk it once, and again only after a probe replaces its AST.
        """
        tree, _ = self.modules[module]
        known = self._names.get(module)
        if known is not None and known[0] is tree:
            return known[1]
        found: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                if isinstance(node.ctx, ast.Store):
                    found.add(node.id)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                found.add(node.name)
            elif isinstance(node, ast.ImportFrom):
                found.update(alias.asname or alias.name for alias in node.names)
        names = frozenset(found)
        self._names[module] = (tree, names)
        return names

    def forget(self, module: str) -> None:
        """Let go of a file's AST: with all of them held, the garbage collector takes longer than the parser."""
        self.modules.pop(module)
        self._names.pop(module, None)

    def hook_imports(self, module: str) -> Iterator[tuple[str, list[str]]]:
        """What the module's PEP 562 `__getattr__` imports when it serves a name on first use."""
        tree, package = self.modules[module]
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == "__getattr__":
                for child in ast.walk(node):
                    if isinstance(child, ast.ImportFrom):
                        target = child.module if child.level == 0 else _relative(module, package, child)
                        if target:
                            yield target, [alias.name for alias in child.names]

    def classes(self, module: str) -> set[str]:
        """The classes the module defines itself, at the top level."""
        tree, _ = self.modules[module]
        return {node.name for node in tree.body if isinstance(node, ast.ClassDef)}

    def top_level_imports(self, module: str) -> Iterator["Import"]:
        """What executing the module imports at once (outside functions and TYPE_CHECKING)."""
        tree, package = self.modules[module]
        modules: dict[str, str] = {}

        def visit(nodes: list[ast.stmt], asked: "Asked | None" = None) -> Iterator["Import"]:
            for node in nodes:
                if isinstance(node, ast.ImportFrom):
                    target = node.module if node.level == 0 else _relative(module, package, node)
                    if target and target.split(".")[0] == "heinzel":
                        modules.update({a.asname or a.name: f"{target}.{a.name}" for a in node.names})
                        yield target, tuple(alias.name for alias in node.names), asked
                elif isinstance(node, ast.Import):
                    yield from ((a.name, (), asked) for a in node.names if a.name.split(".")[0] == "heinzel")
                elif isinstance(node, ast.If):
                    yield from visit(_running(node), _question(node.test, modules) or asked)
                    yield from visit(node.orelse, asked)
                elif isinstance(node, ast.Try):
                    if not any(_guards_import(handler) for handler in node.handlers):  # a guarded import may fail
                        yield from visit(node.body, asked)
                    yield from visit([s for handler in node.handlers for s in handler.body] + node.orelse, asked)
                elif isinstance(node, ast.With):
                    yield from visit(node.body, asked)

        yield from visit(tree.body)


type Asked = tuple[str, str]
"""A module and a name: the import runs only where that module has it (`if hasattr(MODULE, "NAME"):`)."""
type Import = tuple[str, tuple[str, ...], Asked | None]


def _running(node: ast.If) -> list[ast.stmt]:
    """The body, unless it is for type checkers alone."""
    return [] if ast.unparse(node.test) in {"TYPE_CHECKING", "typing.TYPE_CHECKING"} else node.body


def _question(test: ast.expr, modules: Mapping[str, str]) -> Asked | None:
    """What `hasattr(MODULE, "NAME")` asks, also after `TYPE_CHECKING or`; None for any other condition."""
    if isinstance(test, ast.BoolOp) and ast.unparse(test.values[0]) == "TYPE_CHECKING" and len(test.values) == 2:
        test = test.values[1] if isinstance(test.op, ast.Or) else test
    match test:
        case ast.Call(func=ast.Name(id="hasattr"), args=[ast.Name(id=held), ast.Constant(value=str(name))]):
            return (modules[held], name) if held in modules else None
        case _:
            return None


type Imports = tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True, slots=True)
class SourceTree:
    """Immutable scan summaries; no AST or mutable container escapes into another test."""

    modules: Mapping[str, tuple[frozenset[str], frozenset[str], tuple[Import, ...], Imports]]
    packages: frozenset[str]

    def defines(self, module: str, name: str) -> bool:
        return f"{module}.{name}" in self.modules or name in self.modules[module][0]

    def classes(self, module: str) -> frozenset[str]:
        return self.modules[module][1]

    def top_level_imports(self, module: str) -> tuple[Import, ...]:
        return self.modules[module][2]

    def hook_imports(self, module: str) -> Imports:
        return self.modules[module][3]


@pytest.fixture(scope="session")
def source_tree() -> SourceTree:
    """Read the fixed repository source once per worker; mutation probes still construct Tree."""
    tree = Tree(SOURCE)
    packages = tree.packages
    summaries: dict[str, tuple[frozenset[str], frozenset[str], tuple[Import, ...], Imports]] = {}
    for module in tuple(tree.modules):
        summaries[module] = (
            tree.defined_names(module),
            frozenset(tree.classes(module)),
            tuple(tree.top_level_imports(module)),
            tuple((target, tuple(names)) for target, names in tree.hook_imports(module)),
        )
        tree.forget(module)
    return SourceTree(MappingProxyType(summaries), packages)


def _guards_import(handler: ast.ExceptHandler) -> bool:
    caught = handler.type
    if caught is None:
        return True
    names = caught.elts if isinstance(caught, ast.Tuple) else [caught]
    return any(ast.unparse(n) in {"ImportError", "ModuleNotFoundError", "Exception"} for n in names)


def _relative(module: str, package: bool, node: ast.ImportFrom) -> str:
    base = module.split(".") if package else module.split(".")[:-1]
    base = base[: len(base) - (node.level - 1)]
    return ".".join(base + ([node.module] if node.module else []))


def _loads(tree: Tree | SourceTree, target: str, names: list[str] | tuple[str, ...]) -> list[str]:
    parts = target.split(".")
    chain = [".".join(parts[:i]) for i in range(1, len(parts) + 1)] + [f"{target}.{n}" for n in names]
    return [name for name in chain if name in tree.modules]


def _run(module: str, old: Published, tree: Tree | SourceTree) -> Imports:
    """The imports `module` runs in the old process; one that asked first does without what that process lacks."""
    return tuple(
        (target, names)
        for target, names, asked in tree.top_level_imports(module)
        if asked is None or asked[0] not in old.resident or old.has(*asked) or old.has(asked[0], "__getattr__")
    )


def swap_problems(old: Published, tree: Tree | SourceTree) -> dict[str, list[str]]:
    """Per import a published process makes after a swap: what the new files ask of its modules in memory."""
    return _swap(old, tree)[0]


class _Naming(Tree):
    """The current tree, where only a file that names one of `held` imports something; the others are never parsed."""

    def __init__(self, root: Path, held: Iterable[str]) -> None:
        super().__init__(root)
        self.texts = {module: path.read_text(encoding="utf-8") for module, path in self.modules.paths.items()}
        words = {module.rpartition(".")[2] for module in held}
        self.naming = {module for module, text in self.texts.items() if any(word in text for word in words)}

    def top_level_imports(self, module: str) -> Iterator["Import"]:
        return super().top_level_imports(module) if module in self.naming else iter(())

    def loadable(self, module: str, resident: Mapping[str, set[str]]) -> bool:
        """Whether a process with `resident` in memory may load the file: a package, or one that a new file names."""
        word = module.rpartition(".")[2]
        return self.modules.paths[module].stem == "__init__" or any(
            word in text for name, text in self.texts.items() if name != module and name not in resident
        )


def swap_problems_of_few(old: Published, root: Path = SOURCE) -> dict[str, list[str]]:
    """`swap_problems` for an `old` with few modules in memory, without parsing the whole tree.

    Only a file that names a module in memory can ask it for something. Each of them is looked at, whether the imports
    of `old` lead to it or not, so this finds all that `swap_problems` finds. A problem of a file that only modules
    in memory name is none: they are the older ones, and nothing loads that file.
    """
    tree = _Naming(root, old.resident)
    asked = {target for _, target, _ in old.lazy}
    anywhere = [("", module, list[str]()) for module in sorted(tree.naming - old.resident.keys() - asked)]
    found = swap_problems(replace(old, lazy=[*old.lazy, *anywhere]), tree)
    return {target: lines for target, lines in found.items() if target in asked or tree.loadable(target, old.resident)}


def swap_fresh_loads(old: Published, tree: Tree | SourceTree) -> dict[str, set[str]]:
    """Per import a published process makes after a swap: the files of the new tree it loads fresh."""
    return _swap(old, tree)[1]


def _swap(old: Published, tree: Tree | SourceTree) -> tuple[dict[str, list[str]], dict[str, set[str]]]:
    problems: dict[str, list[str]] = {}
    loaded: dict[str, set[str]] = {}
    for _importer, target, names in old.lazy:
        found = problems.setdefault(target, [])
        if target in old.resident:  # loaded already; only its submodules not yet in memory come from the new tree
            fresh = [name for name in names if f"{target}.{name}" not in old.resident]
            found += [
                f"{target}.{n} is gone" for n in fresh if not old.has(target, n) and f"{target}.{n}" not in tree.modules
            ]
            todo = [f"{target}.{name}" for name in fresh if f"{target}.{name}" in tree.modules]
        elif target not in tree.modules:
            found.append(f"{target} is gone")
            continue
        else:
            found += [f"{target}.{name} is gone" for name in names if not tree.defines(target, name)]
            todo = _loads(tree, target, names)
        seen = loaded.setdefault(target, set())
        while todo:
            module = todo.pop()
            if module in seen or module in old.resident:
                continue
            seen.add(module)
            for imported, wanted in _run(module, old, tree):
                if imported in old.resident:
                    missing = [n for n in wanted if not old.has(imported, n) and f"{imported}.{n}" not in tree.modules]
                    if missing and "__getattr__" in old.resident[imported] and imported in tree.modules:
                        # the resident hook serves them on first use and loads its files from the new tree
                        for hooked, served in tree.hook_imports(imported):
                            todo += _loads(tree, hooked, served)
                        missing = [n for n in missing if not tree.defines(imported, n)]
                    found += [f"{module} needs {imported}.{n}" for n in missing]  # a new file loads fresh
                    todo += [f"{imported}.{n}" for n in wanted if f"{imported}.{n}" in tree.modules]
                todo += _loads(tree, imported, wanted)
    found_problems = {target: sorted(set(found)) for target, found in problems.items() if found}
    return found_problems, {target: fresh for target, fresh in loaded.items() if fresh}


def moved_classes(old: Published, tree: Tree | SourceTree) -> dict[str, str]:
    """`module.Class` a published process defines in a file that no longer defines it itself (moved or gone)."""
    return {
        f"{module}.{name}": module
        for module, names in old.defines.items()
        for name in names
        if module not in tree.modules or name not in tree.classes(module)
    }


def _moved_to(old_module: str, name: str, new_module: str, tree: Tree | SourceTree) -> bool:
    """A move keeps the file name, or the old file re-exports the class from its new file."""
    if old_module.rpartition(".")[2] == new_module.rpartition(".")[2]:
        return True
    return old_module in tree.modules and any(
        target == new_module and name in names for target, names, _ in tree.top_level_imports(old_module)
    )


def swap_identity_problems(old: Published, tree: Tree | SourceTree) -> dict[str, list[str]]:
    """Per import after a swap: fresh files that define again a class the process holds, or that only facades load."""
    moved: dict[str, set[str]] = {}
    for qualified, module in moved_classes(old, tree).items():
        moved.setdefault(qualified.rpartition(".")[2], set()).add(module)
    problems: dict[str, list[str]] = {}
    for target, fresh in swap_fresh_loads(old, tree).items():
        splits = {
            (module, name, held)
            for module in fresh
            for name in tree.classes(module)
            for held in moved.get(name, set())
            if _moved_to(held, name, module, tree)
        }
        # A fresh service leaf or empty package is not itself a second class definition.
        # Require the same qualified move evidence as the identity diagnostic.
        owners = {module for module, _, _ in splits}
        found = [f"{module} defines {name} again; the process holds it from {held}" for module, name, held in splits]
        found += [f"{module} is facade-only and loads fresh" for module in owners if module.startswith(FACADE_ONLY)]
        if found:
            problems[target] = sorted(set(found))
    return problems


@pytest.mark.parametrize("version", VERSIONS)
def test_a_published_process_can_finish_its_update_on_the_current_tree(version: str, source_tree: SourceTree) -> None:
    broken = swap_problems(published(version), source_tree)
    excused = KNOWN_BROKEN[version].union(RETIRED_MODULES)
    new = {target: found for target, found in broken.items() if target not in excused}
    assert new == {}, "keep these imports light or keep the names; see heinzel.modules.system.updater"
    assert KNOWN_BROKEN[version] <= set(broken), "remove the entries that work now from KNOWN_BROKEN"


@pytest.mark.parametrize("version", VERSIONS)
def test_each_record_names_what_an_older_hz_loads_before_it_installs(version: str) -> None:
    # Without these a new file that asks the older ones for something would seem to take it from the new ones.
    recorder = runpy.run_path(str(MANIFESTS / "record.py"))
    assert set(recorder["PLANNED"]) <= set(published(version).resident), f"record {version} again with record.py"


@pytest.mark.parametrize("version", VERSIONS)
def test_words_taken_from_the_older_checklist_after_the_install_are_found(version: str) -> None:
    # On 25 December 2026 each published hz ended its own update with an ImportError: `_render` came from the new files.
    tree, render, word = Tree(SOURCE), "heinzel.modules.system._render", "A_WORD_NO_RELEASE_HAS"
    file, package = tree.modules[render]
    taken = ast.parse(f"from {UPDATER}._update_steps import {word}").body
    tree.modules[render] = (ast.Module(body=[*file.body, *taken], type_ignores=[]), package)
    found = swap_problems(published(version), tree)["heinzel.modules.system._render"]
    assert found == [f"{render} needs {UPDATER}._update_steps.{word}"]


@pytest.mark.parametrize("lost", ["", "Searched", "MOST_READ", "TurnSearches"])
def test_the_look_at_few_modules_finds_what_the_look_at_the_whole_tree_finds(
    lost: str, source_tree: SourceTree
) -> None:
    models, operations = "heinzel.modules.heinzel._search_models", "heinzel.modules.heinzel._search_operations"
    names = {name for name in source_tree.modules[models][0] if name != lost}
    old = Published(resident={models: names}, lazy=[(operations, operations, ["register_search_operations"])])
    whole = {line for lines in swap_problems(old, source_tree).values() for line in lines}
    few = {line for lines in swap_problems_of_few(old).values() for line in lines}
    assert whole <= few
    assert bool(whole) == bool(few) == bool(lost)


def _found_by_discovery(old: Published, tree: Tree | SourceTree) -> dict[str, list[str]]:
    """What the built-in modules that are new in this tree ask of an older hz: its last look at the installed modules
    walks the folder `heinzel/modules`, which holds the new files by then, and imports what it finds there."""
    look = [("discovery", name, []) for name in _new_modules(old, tree)]
    return swap_problems(Published(resident=old.resident, lazy=look), tree)


def _new_modules(old: Published, tree: Tree | SourceTree) -> list[str]:
    packages = tree.packages - set(old.resident)
    return sorted(n for n in packages if n.startswith("heinzel.modules.") and "._" not in n)  # as its discovery walks


def _asked_of_the_registration(old: Published, tree: Tree) -> list[str]:
    """What new built-in modules register with that an older hz does not know: its own `Module` is still in memory."""
    problems: list[str] = []
    for name in _new_modules(old, tree):
        for node in ast.walk(tree.modules[name][0]):
            match node:
                case ast.Call(func=ast.Name(id="Module")):
                    method = "Module"
                case ast.Call(func=ast.Attribute(value=ast.Name(id="module"), attr=method)):
                    pass
                case _:
                    continue
            known = old.takes.get(method)
            asked = [method] if known is None else [f"{method}({k.arg}=)" for k in node.keywords if k.arg not in known]
            problems += [f"{name} needs {what}" for what in asked if not what.endswith("(None=)")]
    return problems


@pytest.mark.parametrize("version", VERSIONS)
def test_a_new_built_in_module_loads_in_an_older_hz_that_updates_itself(version: str, source_tree: SourceTree) -> None:
    found = _found_by_discovery(published(version), source_tree)
    assert found == {}, "take the name from the new file that defines it, or write `heinzel.NAME` where it is needed"


@pytest.mark.parametrize("name", ["heinzel.modules.brand_new", "heinzel.modules.system.brand_new"])
def test_a_new_built_in_module_that_asks_for_a_new_name_is_found(name: str) -> None:
    # On 29 December 2026 the update to rc94 ended with an ImportError from `system.place`: only the top was looked at.
    tree = Tree(SOURCE)
    tree.modules[name] = (ast.parse("from heinzel import Module, NothingDue"), True)
    assert _found_by_discovery(published("0.9.99rc33"), tree) == {name: [f"{name} needs heinzel.NothingDue"]}


@pytest.mark.parametrize("version", VERSIONS)
def test_a_new_built_in_module_registers_in_an_older_hz_that_updates_itself(version: str) -> None:
    # On 24 December 2026 the update from 0.9.66 stopped here: its `operation` did not know `health_feature`.
    found = _asked_of_the_registration(published(version), Tree(SOURCE))
    assert found == [], "pass it only where it is known, as heinzel.modules.suggest does with `PREVIEW`"


def test_a_new_built_in_module_that_registers_with_something_new_is_found() -> None:
    old = published("0.9.66")
    tree = Tree(SOURCE)
    source = """
module = Module("brand_new", "New.", colour="red")

@module.operation(read_only=False, health_feature="x", **MORE)
def one(): ...

@module.operation
def two(): ...

module.sings("a song")
"""
    tree.modules["heinzel.modules.brand_new"] = (ast.parse(source), True)
    assert sorted(_asked_of_the_registration(old, tree)) == [
        "heinzel.modules.brand_new needs Module(colour=)",
        "heinzel.modules.brand_new needs operation(health_feature=)",
        "heinzel.modules.brand_new needs sings",
    ]


def test_a_file_that_asks_first_needs_only_what_the_older_hz_has() -> None:
    """Pin the model: `if hasattr(MODULE, "NAME")` counts where the held module has the name, and only there."""
    held, fresh = "heinzel.services.core._attention", "heinzel.modules.brand_new"
    source = """
from heinzel.services.core import _attention as planner
if TYPE_CHECKING or hasattr(planner, "plan_day"):
    from heinzel.services.core._attention import plan_day, plan_night
"""
    tree = Tree(SOURCE)
    tree.modules[fresh] = (ast.parse(source), False)

    def problems(*names: str) -> list[str]:
        old = Published({"heinzel.services.core": {"_attention"}, held: set(names)}, lazy=[("probe", fresh, [])])
        return swap_problems(old, tree).get(fresh, [])

    assert problems("Object") == []
    assert problems("plan_day") == [f"{fresh} needs {held}.plan_night"]
    tree.modules[fresh] = (ast.parse(source.replace("hasattr(planner", "hasattr(unknown")), False)
    assert problems("Object") == [f"{fresh} needs {held}.plan_day", f"{fresh} needs {held}.plan_night"]


def test_a_held_module_that_serves_names_on_first_use_is_no_excuse() -> None:
    tree = Tree(SOURCE)
    tree.modules["heinzel.held"] = (ast.parse("def __getattr__(name): ...\nplan = other = 1\n"), False)
    fresh = "from heinzel import held\nif hasattr(held, 'plan'):\n    from heinzel.held import plan, gone\n"
    tree.modules["heinzel.fresh"] = (ast.parse(fresh), False)
    old = Published(resident={"heinzel": set(), "heinzel.held": {"__getattr__"}}, lazy=[("x", "heinzel.fresh", [])])
    assert swap_problems(old, tree) == {"heinzel.fresh": ["heinzel.fresh needs heinzel.held.gone"]}


@pytest.mark.parametrize("name", ["TYPE_CHECKING", "typing.TYPE_CHECKING"])
@pytest.mark.parametrize(("when", "runs"), [("", False), ("not ", True)])
def test_only_what_is_for_type_checkers_alone_is_left_out(name: str, when: str, runs: bool) -> None:
    tree = Tree(SOURCE)
    tree.modules["heinzel.fresh"] = (ast.parse(f"if {when}{name}:\n    from heinzel.held import gone\n"), False)
    old = Published(resident={"heinzel": set(), "heinzel.held": set()}, lazy=[("x", "heinzel.fresh", [])])
    assert bool(swap_problems(old, tree)) is runs


def test_recent_evidence_loads_without_any_resident_kernel_exports() -> None:
    """A synthetic resident package needs no exports to load the fresh child and its services home.

    Both ancestor packages are already loaded, as Python requires. The published release imports the module only
    when asked, so its process can load it fresh after a swap; this minimal closure pins that it needs no kernel
    exports.
    """
    target = "heinzel.kernel.recent_clients"
    old = Published(resident={"heinzel": set(), "heinzel.kernel": set()})
    old.lazy = [("probe", target, ["RecentClient", "RecentUse", "recent_clients"])]
    tree = Tree(SOURCE)
    assert swap_problems(old, tree) == {}
    home = "heinzel.services.core._recent_clients"
    assert swap_fresh_loads(old, tree) == {
        target: {
            target,
            home,
            "heinzel.services",
            "heinzel.services._resident",
            "heinzel.services.core",
            "heinzel.spec",
            "heinzel.spec._published",
        }
    }

    # Pin the guard: an accidental dependency on a new kernel export must fail.
    source, package = tree.modules[home]
    tree.modules[home] = (ast.parse("from heinzel.kernel import RecentUse\n" + ast.unparse(source)), package)
    assert swap_problems(old, tree) == {target: [f"{home} needs heinzel.kernel.RecentUse"]}


@pytest.mark.parametrize("version", DEFINING)
def test_a_published_process_never_loads_a_second_definition_of_a_class_it_holds(
    version: str,
    source_tree: SourceTree,
) -> None:
    found = {line for lines in swap_identity_problems(published(version), source_tree).values() for line in lines}
    known = {line for line in found if line.split(" ")[0] in KNOWN_SPLIT[version]}
    assert sorted(found - known) == [], "keep the old file as a re-export and import the class from there"
    assert {line.split(" ")[0] for line in known} == KNOWN_SPLIT[version], "remove what is fixed from KNOWN_SPLIT"


@pytest.mark.parametrize("version", DEFINING)
def test_a_moved_class_is_the_same_object_at_its_old_path(version: str, source_tree: SourceTree) -> None:
    """The current tree: every class a published version defined is, where its old file still exists, one object."""
    tree = source_tree
    split: list[str] = []
    for qualified, module in moved_classes(published(version), tree).items():
        name = qualified.rpartition(".")[2]
        if module not in tree.modules or not tree.defines(module, name):
            continue  # gone from the old path: the swap test above decides whether a published process needs it
        held = getattr(importlib.import_module(module), name)
        home = importlib.import_module(held.__module__)
        if getattr(home, held.__qualname__, None) is not held:
            split.append(f"{qualified} is not {held.__module__}.{held.__qualname__}")
    assert split == []


@pytest.mark.parametrize("version", VERSIONS)
def test_the_kernel_entry_keeps_every_name_the_published_updater_holds(version: str) -> None:
    """`heinzel.kernel` stays a re-export of all its published names while the code behind it moves."""
    import heinzel.kernel

    names = published(version).resident["heinzel.kernel"] - set(dir(heinzel.kernel)) - RETIRED_NAMES
    assert sorted(n for n in names if importlib.util.find_spec(f"heinzel.kernel.{n}") is None) == []


def test_a_resident_lazy_hook_serves_only_the_names_the_current_package_has() -> None:
    """The published updater package answers `Activity` through its PEP 562 hook; a name the hook lost is a problem."""
    tree, old, updater = Tree(SOURCE), published("0.9.66"), "heinzel.modules.system.updater"
    # The web head now asks `updater.api`, a file the published release never held; pin the model with a file
    # that asks the package.
    asker = "heinzel.heads.web._auto_update"
    tree.modules[asker] = (ast.parse(f"from {updater} import Activity"), False)
    needs = f"{asker} needs {updater}.Activity"
    assert needs not in swap_problems(old, tree).get("heinzel.heads", [])
    source = ast.unparse(tree.modules[updater][0]).replace("Activity, ", "").replace("'Activity', ", "")
    tree.modules[updater] = (ast.parse(source), True)
    assert needs in swap_problems(old, tree)["heinzel.heads"]


def test_every_published_version_records_its_classes() -> None:
    for version in DEFINING:
        assert published(version).defines, f"record {version} again with record.py"


def test_the_identity_check_catches_a_second_definition() -> None:
    """Pin the model: a class moved to a fresh file that a published process loads after the swap is a split."""
    tree = Tree(SOURCE)
    old = published("0.9.66")
    module, names = next((m, n) for m, n in sorted(old.defines.items()) if m in tree.modules and m in old.resident)
    name = min(names)
    renderer = "heinzel.modules.system._render"
    copy = "heinzel.spec._moved"
    tree.modules[module] = (ast.parse(f"from {copy} import {name}"), tree.modules[module][1])
    tree.modules[copy] = (ast.parse(f"class {name}: ..."), False)
    tree.modules[renderer] = (ast.parse(f"from {copy} import {name}"), False)
    found = swap_identity_problems(old, tree)[renderer]
    assert f"{copy} defines {name} again; the process holds it from {module}" in found
    assert f"{copy} is facade-only and loads fresh" in found


ENTRIES = [
    "heinzel.__main__",
    "heinzel._lifecycle_control",
    "_heinzel_launcher",
    "heinzel.kernel",  # the kernel entry: its names are re-exports, its path stays (KERNEL-HARNESS-056)
    "heinzel.kernel._kernel",
    "heinzel.kernel._boot",
    "heinzel.heads.cli",
    "heinzel.testing",
]


@pytest.mark.parametrize("name", ENTRIES)
def test_cross_version_product_entries_keep_their_module_names(name: str) -> None:
    """Older installed tools and desktop apps start the newer one by these module names."""
    assert importlib.util.find_spec(name) is not None, name


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("heinzel.heads.cli._serve", "heinzel.heads._compose"),
        ("heinzel.kernel._signals", "heinzel.spec._signals"),
    ],
)
def test_a_moved_module_keeps_its_old_path_with_the_same_objects(old: str, new: str) -> None:
    """A kept old path re-exports every name of the new module, as is."""
    before, after = importlib.import_module(old), importlib.import_module(new)
    assert before.__all__, old
    assert {name: getattr(before, name) is getattr(after, name) for name in before.__all__} == dict.fromkeys(
        before.__all__, True
    )


def test_the_rest_head_keeps_the_authority_names_the_kit_now_owns() -> None:
    """The Host and Origin policy moved to the head kit; `heinzel.heads.api` still answers with the same objects."""
    from heinzel.heads import _kit, api

    names = ("API_HOST_HELP", "DEFAULT_PORTS", "FORBIDDEN", "LOOPBACK", "WEB_HOST_HELP", "refusal", "request_refusal")
    for name in names:
        assert getattr(api, name) is getattr(_kit, name), name


def test_the_published_process_cannot_load_spec_errors_directly() -> None:
    """Pin the model: a post-swap renderer must use resident errors, not a fresh file that defines them again."""
    tree = Tree(SOURCE)
    held, fresh, renderer = "heinzel.kernel._errors", "heinzel.spec._errors", "heinzel.modules.system._render"
    original, package = tree.modules[renderer]
    direct = ast.parse(f"from {fresh} import HeinzelError").body
    tree.modules[renderer] = (ast.Module(body=[*original.body, *direct], type_ignores=[]), package)
    old = Published({held: {"HeinzelError"}}, {held: {"HeinzelError"}}, [("probe", renderer, [])])
    found = {line for lines in swap_identity_problems(old, tree).values() for line in lines}
    assert f"{fresh} is facade-only and loads fresh" in found
    assert f"{fresh} defines HeinzelError again; the process holds it from {held}" in found


def test_a_published_window_caller_must_keep_using_the_kernel_facades() -> None:
    """Pin the model: a newly loaded caller must reuse both published runtime types."""
    tree = Tree(SOURCE)
    renderer = "heinzel.modules.system._render"
    original, package = tree.modules[renderer]
    direct = ast.parse("from heinzel.spec._window import Window, Span").body
    tree.modules[renderer] = (ast.Module(body=[*original.body, *direct], type_ignores=[]), package)
    held = {"heinzel.kernel._protocols": {"Window"}, "heinzel.kernel._duration": {"Span"}}
    old = Published(dict(held), dict(held), [("probe", renderer, [])])
    found = {line for lines in swap_identity_problems(old, tree).values() for line in lines}
    assert "heinzel.spec._window defines Window again; the process holds it from heinzel.kernel._protocols" in found
    assert "heinzel.spec._window defines Span again; the process holds it from heinzel.kernel._duration" in found


def test_fresh_service_helpers_are_not_class_identity_splits() -> None:
    """Package and helper loads alone do not prove that a resident class was replaced."""
    tree = Tree(SOURCE)
    helper = "heinzel.services._identity_probe"
    tree.modules[helper] = (ast.parse("class Unrelated: ..."), False)
    old = Published(lazy=[("probe", helper, [])])
    assert swap_identity_problems(old, tree) == {}


def test_stale_published_look_class_still_reports_a_split() -> None:
    """A service importing a moved look definition must not evade the qualified check."""
    tree = Tree(SOURCE)
    held = "heinzel.kernel.look._soundscapes"
    fresh = "heinzel.services.look._soundscapes"
    old = Published({held: {"Soundscape"}}, {held: {"Soundscape"}}, [("probe", fresh, ["Soundscape"])])
    found = swap_identity_problems(old, tree)[fresh]
    assert f"{fresh} defines Soundscape again; the process holds it from {held}" in found
    assert f"{fresh} is facade-only and loads fresh" in found


def test_a_swap_walks_each_file_once_and_sees_a_replaced_one(monkeypatch: pytest.MonkeyPatch) -> None:
    """Walking the syntax tree again for every name asked for made two probes miss the limit under load (cjai6)."""
    tree, module = Tree(SOURCE), "heinzel.kernel"
    walks: list[ast.AST] = []
    real = ast.walk

    def counted(node: ast.AST) -> Iterator[ast.AST]:
        walks.append(node)
        return real(node)

    monkeypatch.setattr(ast, "walk", counted)
    assert tree.defines(module, "Kernel")
    assert len(walks) == 1
    assert not tree.defines(module, "Replaced")
    assert len(walks) == 1
    tree.modules[module] = (ast.parse("class Replaced: ..."), True)
    assert tree.defines(module, "Replaced")
    assert not tree.defines(module, "Kernel")


def test_a_mutation_probe_parses_only_the_files_its_swap_reaches(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each probe builds its own Tree; parsing every source file per probe cost seconds on a loaded runner (whj7p)."""
    parsed: list[str] = []
    real = ast.parse

    def counted(source: str) -> ast.Module:
        parsed.append(source[:40])
        return real(source)

    monkeypatch.setattr(ast, "parse", counted)
    tree = Tree(SOURCE)
    assert parsed == []  # listing the files reads none of them
    old = Published(resident={"heinzel": set(), "heinzel.kernel": set()})
    old.lazy = [("probe", "heinzel.kernel.recent_clients", ["RecentClient"])]
    assert swap_problems(old, tree) == {}
    assert 0 < len(parsed) < len(tree.modules) // 4
