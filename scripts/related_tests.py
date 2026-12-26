# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Pick the tests a change can affect, from the import graph, for the pre-push hook and for `sm check`.

    python scripts/related_tests.py FILE ...            the hook's unit tests, or ALL
    python scripts/related_tests.py --closest FILE ...  for `sm check`: the closest first, then what they do not cover

A test is related when it is itself changed, when a changed file is one of the modules it imports directly or through
other modules (`from heinzel.a import b` follows `b` to the module that defines it, not to everything `heinzel`
re-exports; an `if TYPE_CHECKING:` block never runs and is not an import), when it asks for a fixture of the
`heinzel.testing` plugin (which builds a kernel), when it is named after a changed module
(`tests/unit/<module>_test.py`), or, for a changed script, when it mentions the script by name (tests load scripts by
path). Only `tests/unit` is selected: that is what the fast gate runs. `None` means "cannot tell, run everything": a
changed file that is neither Python under `src/heinzel`, `tests` or `scripts` nor a document (configuration, lockfile,
packaged data, the template), a `conftest.py`, or the `heinzel.testing` plugin, which every test loads. CI runs the
whole suite either way.

`--closest` never answers ALL. Of 37 faults that reached CI in one week, 22 had passed a check that ran no related test,
because one changed file could not be mapped. It skips such a file, names it in its last line, and adds the integration
tests that import a changed file themselves. The caller runs as many as it has time for, from the top.
"""

import ast
import functools
import re
import sys
import tomllib
from collections import Counter, deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON_ROOTS = {"heinzel": "src/heinzel", "tests": "tests"}
DOCUMENT = re.compile(r"(?:.*\.md|docs/.*|mkdocs\.yml)")
MAPPABLE = re.compile(r"(?:src/heinzel/.*|tests/.*|scripts/[^/]*)\.py")


def module_file(dotted: str, files: frozenset[str]) -> str | None:
    """The file of a dotted module path (`heinzel.kernel.x`) among the project's files, or None when it is not ours."""
    top, _, rest = dotted.partition(".")
    base = PYTHON_ROOTS.get(top)
    if base is None:
        return None
    path = "/".join((base, *rest.split("."))) if rest else base
    for candidate in (f"{path}.py", f"{path}/__init__.py"):
        if candidate in files:
            return candidate
    return None


def import_statements(text: str) -> list[tuple[bool, ast.Import | ast.ImportFrom]]:
    """Parse the whole file so valid Python syntax cannot hide an import from the graph.

    The body of `if TYPE_CHECKING:` is left out: it never runs, so no test can reach a module through it (its `else`
    branch runs and is kept). Counting it made `kernel -> services.core._notifications -> _attention`, an annotation
    only, select nine tenths of the unit suite for a change to `_attention.py`.
    """
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    found: list[tuple[bool, ast.Import | ast.ImportFrom]] = []
    stack: list[tuple[ast.AST, bool]] = [(tree, True)]
    while stack:
        parent, top_level = stack.pop()
        for child in _block_children(parent):
            if isinstance(child, ast.If) and _type_checking_only(child.test):
                stack.append((ast.Module(body=child.orelse, type_ignores=[]), False))  # the `else` runs
                continue
            if isinstance(child, ast.Import | ast.ImportFrom):
                found.append((top_level, child))
            elif isinstance(child, ast.stmt | ast.ExceptHandler | ast.match_case):
                stack.append((child, False))
    return found


def _type_checking_only(test: ast.expr) -> bool:
    """`if TYPE_CHECKING:` or `if typing.TYPE_CHECKING:`: a block only type checkers read."""
    name = test.attr if isinstance(test, ast.Attribute) else getattr(test, "id", None)
    return name == "TYPE_CHECKING"


_BLOCKS = ("body", "orelse", "finalbody", "handlers", "cases")
"""The fields that hold statements: an import is a statement, so expressions are never walked (half the cost)."""


def _block_children(node: ast.AST) -> list[ast.AST]:
    children: list[ast.AST] = []
    for name in _BLOCKS:
        value = getattr(node, name, None)
        if isinstance(value, list):
            children.extend(item for item in value if isinstance(item, ast.AST))
    return children


TESTING_PLUGIN = "src/heinzel/testing/__init__.py"
PLUGIN_FIXTURE = re.compile(r"\bhz_(?:kernel|credentials|prompter|head|conformance)\b|\bdef \w+\([^)]*\bhz\b")
"""A test asking for a fixture of the `heinzel.testing` plugin depends on it (and the kernel the fixture builds)."""


@functools.cache
def graph() -> "Graph":
    """One graph per process: parsing the tree is the cost."""
    return Graph()


class Graph:
    """Who imports whom among the project's own files, resolved to the defining module."""

    def __init__(self) -> None:
        """Read every Python file once; the graph is built from their import statements."""
        self.files = sorted(
            path.relative_to(ROOT).as_posix()
            for base in (*PYTHON_ROOTS.values(), "scripts")
            for path in (ROOT / base).rglob("*.py")
            if "__pycache__" not in path.parts
        )
        self.known = frozenset(self.files)
        self.statements = {file: import_statements(_text(file)) for file in self.files}
        self._resolved: dict[tuple[str, str], str | None] = {}
        self.imports = {file: self._imports(file) for file in self.files}
        if TESTING_PLUGIN in self.known:  # its fixtures reach a test by name, not by an import
            for file in self.files:
                if file.startswith("tests/") and PLUGIN_FIXTURE.search(_text(file)):
                    self.imports[file].add(TESTING_PLUGIN)

    def package(self, file: str) -> str:
        """The dotted package a file's relative imports start from."""
        parts = Path(file).with_suffix("").parts
        top = next((name for name, base in PYTHON_ROOTS.items() if file.startswith(base + "/")), None)
        if top is None:
            return ""
        dotted = [top, *parts[len(Path(PYTHON_ROOTS[top]).parts) :]]
        return ".".join(dotted if file.endswith("__init__.py") else dotted[:-1]).removesuffix(".__init__")

    def _imports(self, file: str) -> set[str]:
        found: set[str] = set()
        for _, node in self.statements[file]:
            if isinstance(node, ast.Import):
                found.update(filter(None, (module_file(alias.name, self.known) for alias in node.names)))
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    parent = self.package(file).split(".")
                    parent = parent[: len(parent) - node.level + 1]
                    base = ".".join([*parent, *([node.module] if node.module else [])])
                for alias in node.names:
                    target = self.resolved(base, alias.name)
                    if target:
                        found.add(target)
        found.discard(file)
        return found

    def resolved(self, package: str, name: str) -> str | None:
        """`resolve` once per imported name: the same names are imported by hundreds of files."""
        key = (package, name)
        if key not in self._resolved:
            self._resolved[key] = self.resolve(package, name, set())
        return self._resolved[key]

    def resolve(self, package: str, name: str, seen: set[str]) -> str | None:
        """The file that defines `name` imported from `package`: a submodule, a re-export's source, else the package."""
        sub = module_file(f"{package}.{name}", self.known)
        if sub:
            return sub
        init = module_file(package, self.known)
        if init is None or init in seen:
            return init
        seen.add(init)
        if init.endswith("__init__.py"):
            for top_level, node in self.statements[init]:
                if (
                    top_level
                    and isinstance(node, ast.ImportFrom)
                    and any((a.asname or a.name) == name for a in node.names)
                ):
                    base = node.module or ""
                    if node.level:
                        parent = self.package(init).split(".")
                        parent = parent[: len(parent) - node.level + 1]
                        base = ".".join([*parent, *([node.module] if node.module else [])])
                    original = next(a.name for a in node.names if (a.asname or a.name) == name)
                    return self.resolve(base, original, seen) or init
        return init

    def dependents(self, changed: set[str]) -> set[str]:
        """Every file that reaches a changed file through imports."""
        return set(self.distances(changed))

    def distances(self, changed: set[str]) -> dict[str, int]:
        """Every file that reaches a changed file, with the imports on the shortest way: 0 is the file itself."""
        reverse: dict[str, set[str]] = {}
        for file, targets in self.imports.items():
            for target in targets:
                reverse.setdefault(target, set()).add(file)
        reached, queue = dict.fromkeys(changed, 0), deque(changed)
        while queue:
            file = queue.popleft()
            for importer in reverse.get(file, ()):
                if importer not in reached:
                    reached[importer] = reached[file] + 1
                    queue.append(importer)
        return reached


def related_tests(changed: list[str]) -> list[str] | None:
    """Test files for the changed paths, or None when only the whole suite is a safe answer."""
    code = [path for path in changed if MAPPABLE.fullmatch(path)]
    others = [path for path in changed if path not in code and not DOCUMENT.fullmatch(path)]
    if others or any(path.endswith("conftest.py") or path == TESTING_PLUGIN for path in code):
        return None
    tree = graph()
    existing = [path for path in code if path in tree.known]  # a deleted file leaves its importers to the graph's
    reached = tree.dependents(set(existing))  # names, which no longer resolve: its tests simply fail in CI
    tests = {path for path in reached if re.fullmatch(r"tests/unit/.*_test\.py", path)}  # the hook runs unit tests
    for path in code:
        stem = Path(path).stem
        if path.startswith("scripts/"):
            mention = re.compile(rf"(?<![\w]){re.escape(stem)}(?![\w])")
            tests |= {
                t
                for t in tree.files
                if t.startswith("tests/unit/") and t.endswith("_test.py") and mention.search(_text(t))
            }
        elif path.startswith("src/heinzel/"):
            tests |= {t for t in tree.files if t.endswith(f"/{stem}_test.py") and t.startswith("tests/unit/")}
    return sorted(test for test in tests if (ROOT / test).is_file())


def closest_tests(changed: list[str]) -> tuple[list[str], str]:
    """The test files of a change that a check before the push runs, closest first, and one line on what they leave out.

    First the changed tests and the tests named after a changed module, then by the number of imports between, and among
    equals the quicker first: more of them fit the caller's time. A unit test counts at any distance; an integration
    test when it imports a changed file itself, because nearly all of them reach a change of the kernel somehow. A test
    that names a changed file by its path counts like one that imports it.
    """
    every = [path for path in changed if path.endswith("conftest.py") or path == TESTING_PLUGIN]
    code = [path for path in changed if MAPPABLE.fullmatch(path) and path not in every]
    data = [path for path in changed if not MAPPABLE.fullmatch(path) and not DOCUMENT.fullmatch(path)]
    tree = graph()
    away = {
        path: steps
        for path, steps in tree.distances({path for path in code if path in tree.known}).items()
        if re.fullmatch(r"tests/(?:unit|integration)/.*_test\.py", path)
    }
    own = {f"{Path(path).stem}_test.py" for path in code if path.startswith("src/heinzel/")}
    scripts = {Path(path).stem for path in code if path.startswith("scripts/")}
    script = re.compile(rf"(?<![\w])(?:{'|'.join(map(re.escape, scripts))})(?![\w])") if scripts else None
    named: set[str] = set()
    for test in tree.files:
        if not re.fullmatch(r"tests/(?:unit|integration)/.*_test\.py", test):
            continue
        text = _text(test)
        if Path(test).name in own:
            away[test] = 0
        elif script is not None and script.search(text):
            away[test] = min(away.get(test, 1), 1)
        if found := {path for path in data if path in text}:
            named |= found
            away[test] = min(away.get(test, 1), 1)
    far = [test for test, steps in away.items() if steps > 1 and test.startswith("tests/integration/")]
    costs = _costs()
    tests = sorted(away.keys() - set(far), key=lambda test: (away[test], costs.get(test, 1.0), test))
    missed = [path for path in data if path not in named]
    left = [
        *([f"{len(missed)} changed file(s) that no test names ({_folders(missed)})"] if missed else []),
        *([f"{', '.join(every)}, which every test loads"] if every else []),
        *([f"{len(far)} integration test file(s) that reach the change only through other modules"] if far else []),
        "every end-to-end test",
    ]
    return tests, "; ".join(left)


def _costs() -> dict[str, float]:
    """The measured cost of each test file (scripts/lane_costs.py), for the order alone: without a table, by name."""
    costs: dict[str, float] = {}
    for level in ("unit", "integration"):
        table = ROOT / "tests" / level / "lane_costs.toml"
        if table.is_file():
            rows = tomllib.loads(table.read_text(encoding="utf-8")).get("linux", {})
            costs |= {f"tests/{name}": cost for name, cost in rows.items()}
    return costs


def _folders(paths: list[str]) -> str:
    """The first folder of each path, or the file at the top, with how often it comes: `web/ 12, pyproject.toml`."""
    counts = Counter(f"{path.split('/')[0]}/" if "/" in path else path for path in paths)
    return ", ".join(f"{name} {count}" if name.endswith("/") else name for name, count in counts.most_common())


def _text(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8", errors="replace")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--closest"]:
        closest, missing = closest_tests(sys.argv[2:])
        print("\n".join([*closest, f"not covered: {missing}"]))
    else:
        result = related_tests(sys.argv[1:])
        print("ALL" if result is None else "\n".join(result))
