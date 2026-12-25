"""Record what a published Heinzel holds in memory when it replaces its own files, for the cross-version test.

`hz system update` swaps the installed files while the old process keeps running with its booted kernel. Every
later import that process makes loads the new file, which then takes names from the old modules in memory. This
script runs inside a published interpreter, standard library only, with its own HOME, and writes one manifest:

    resident MODULE NAME...        a module in memory after the CLI boot, with its runtime names
    planned MODULE NAME...         the same for one that comes later, but before `hz system update` installs
    define MODULE CLASS...         the classes a resident module defines itself (`__module__` is the module)
    fields MODULE CLASS NAME...    the fields of such a class that is a pydantic model
    takes METHOD ARGUMENT,...      what a method of `heinzel.Module` can be called with; `Module` itself for a new one
    lazy IMPORTER TARGET NAME,...  an import the published code makes inside a function, or a module-level
                                   PEP 810 lazy import (`__lazy_modules__`) still unresolved after the boot
                                   (ADR 0174), so after a swap
    call IMPORTER TARGET NAME COUNT KEYWORD,...
                                   a call that a resident module makes on a name of a module not yet in memory: how
                                   many arguments it gives, and which by name

Record a published version (never against a real profile):

    HOME="$(mktemp -d)" uv run --no-project --isolated --with heinzel==VERSION python -I \
        tests/fixtures/published_resident/record.py | gzip -n -9 > tests/fixtures/published_resident/VERSION.txt.gz

With `web` as its argument the process is the web server after a window opened, in this interpreter on a free port:
what an update that another process made replaces beneath it until it restarts. With `daemon` it is the background
service after its first job ran, in a child of its own.

Stored compressed: the names are a published version's own, and text scans of the tests must not read them.
"""

import ast
import contextlib
import importlib
import inspect
import io
import os
import signal
import sys
import threading
import time
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path

PLANNED = tuple(
    f"heinzel.modules.system.updater.{name}"
    for name in ("_announced", "_recovery_staging", "_unreadable", "_update_rules", "_update_steps")
)
"""What `hz system update` loads after the boot and before it installs, for its plan and its list of steps."""


def _heinzel(name: str | None) -> bool:
    return name is not None and (name == "heinzel" or name.startswith("heinzel."))


def _target(module: str, package: bool, node: ast.ImportFrom) -> str | None:
    if node.level == 0:
        return node.module
    base = module.split(".") if package else module.split(".")[:-1]
    base = base[: len(base) - (node.level - 1)]
    return ".".join(base + ([node.module] if node.module else []))


def _lazy(module: str, package: bool, tree: ast.AST) -> Iterator[tuple[str, list[str]]]:
    def visit(node: ast.AST, *, inside: bool) -> Iterator[tuple[str, list[str]]]:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.If) and "TYPE_CHECKING" in ast.unparse(child.test):
                for other in child.orelse:
                    yield from visit(ast.Module(body=[other], type_ignores=[]), inside=inside)
                continue
            if inside and isinstance(child, ast.ImportFrom):
                target = _target(module, package, child)
                if target is not None and _heinzel(target):
                    yield target, [alias.name for alias in child.names]
            elif inside and isinstance(child, ast.Import):
                yield from ((alias.name, []) for alias in child.names if _heinzel(alias.name))
            function = isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
            yield from visit(child, inside=inside or function)

    yield from visit(tree, inside=False)


def _pending(module: str, package: bool, tree: ast.Module, resident: object) -> Iterator[tuple[str, list[str]]]:
    """Module-level imports whose names a resident module still holds as lazy bindings: their first use loads them."""
    names = vars(resident)
    asked = [inner for node in tree.body if isinstance(node, ast.If) for inner in node.body]  # `if hasattr(...):`
    for node in tree.body + asked:
        if isinstance(node, ast.ImportFrom):
            target = _target(module, package, node)
            bound = [a.name for a in node.names if type(names.get(a.asname or a.name)).__name__ == "lazy_import"]
            if target is not None and _heinzel(target) and bound:
                yield target, bound
        elif isinstance(node, ast.Import):
            for alias in node.names:
                bound_name = alias.asname or alias.name.partition(".")[0]
                if _heinzel(alias.name) and type(names.get(bound_name)).__name__ == "lazy_import":
                    yield alias.name, []


type _Bound = dict[str, tuple[str, str | None]]
"""A name in a file, and what an import bound it to: a module, or a name of a module."""


def _imported(module: str, package: bool, scope: ast.AST, root: Path) -> _Bound:
    found: _Bound = {}
    for node in ast.walk(scope):
        target = _target(module, package, node) if isinstance(node, ast.ImportFrom) else None
        if isinstance(node, ast.ImportFrom) and target is not None and _heinzel(target):
            for alias in node.names:
                file = root.joinpath(*target.split("."), alias.name)
                whole = file.with_suffix(".py").is_file() or file.is_dir()
                found[alias.asname or alias.name] = (f"{target}.{alias.name}", None) if whole else (target, alias.name)
    return found


def _called(node: ast.Call, bound: _Bound) -> tuple[str, str] | None:
    """The module and the name that a call reaches through an import; None for any other call, or one with `*`."""
    if any(isinstance(a, ast.Starred) for a in node.args) or not all(k.arg for k in node.keywords):
        return None
    match node.func:
        case ast.Name(id=name):
            module, inner = bound.get(name, ("", None))
        case ast.Attribute(value=ast.Name(id=name), attr=inner) if bound.get(name, ("", ""))[1] is None:
            module = bound[name][0]
        case _:
            return None
    return None if inner is None else (module, inner)


def _calls(module: str, package: bool, tree: ast.Module, root: Path) -> Iterator[str]:
    """The calls on what `module` imports from modules that are not in memory yet."""

    def visit(node: ast.AST, bound: _Bound) -> Iterator[str]:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            bound = bound | _imported(module, package, node, root)
        if isinstance(node, ast.Call) and (called := _called(node, bound)) and called[0] not in sys.modules:
            named = ",".join(sorted(str(k.arg) for k in node.keywords))
            yield f"call {module} {called[0]} {called[1]} {len(node.args)} {named}".rstrip()
        for child in ast.iter_child_nodes(node):
            yield from visit(child, bound)

    scopes = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    top = ast.Module([node for node in tree.body if not isinstance(node, scopes)], [])
    yield from visit(tree, _imported(module, package, top, root))


def _defined_class(module: object, name: str) -> bool:
    value = vars(module)[name]
    return isinstance(value, type) and value.__module__ == getattr(module, "__name__", None)


def _model_fields(module: str, classes: list[str]) -> Iterator[str]:
    for name in classes:
        if fields := getattr(vars(sys.modules[module])[name], "model_fields", None):
            yield " ".join(["fields", module, name, *fields])


def _takes() -> Iterator[str]:
    from heinzel import Module

    methods = {name: vars(kind)[name] for kind in reversed(Module.__mro__) for name in vars(kind) if name[0] != "_"}
    for name, method in sorted(({"Module": Module} | methods).items()):
        if callable(method):
            yield f"takes {name} {','.join(p for p in inspect.signature(method).parameters if p != 'self')}".rstrip()


def _serve_a_window(then: Callable[[], None]) -> None:
    """Start `hz ui serve` here, open its page as a window does, then record and end the process."""
    printed = io.StringIO()

    def window() -> None:
        while "#token=" not in printed.getvalue():
            time.sleep(0.05)
        base, _, fragment = printed.getvalue().split()[0].partition("/#token=")
        headers = {"Authorization": f"Bearer {fragment.split('&')[0]}"}
        for path in ("/", "/api/lifecycle", "/api/auto-update", "/api/system/info", "/api/system/config/show"):
            with urllib.request.urlopen(urllib.request.Request(base + path, headers=headers), timeout=60) as answer:  # noqa: S310 - its own loopback URL
                answer.read()
        then()
        sys.__stdout__.flush()
        os._exit(0)

    threading.Thread(target=window, daemon=True).start()
    sys.argv = ["hz", "ui", "serve", "--port", "0", "--no-browser"]
    from heinzel.heads.cli import main as cli

    with contextlib.redirect_stdout(printed):
        cli()


def _serve_the_jobs(then: Callable[[], None]) -> None:
    """Run `hz system daemon serve --foreground` here until its first child has ended, stop it, then record."""
    from heinzel import Settings

    Settings().log_dir.mkdir(parents=True)  # an installation makes it, and a child writes there

    def stop() -> None:
        while not any('"last_end": "' in path.read_text() for path in Path.home().rglob("scheduler.json")):
            time.sleep(0.5)
        os.kill(os.getpid(), signal.SIGTERM)  # it drains, as at the end of a session

    threading.Thread(target=stop, daemon=True).start()
    sys.argv = ["hz", "system", "daemon", "serve", "--foreground"]
    from heinzel.heads.cli import main as cli

    with contextlib.suppress(SystemExit), contextlib.redirect_stdout(io.StringIO()):
        cli()
    then()


def main() -> None:
    if sys.argv[1:] == ["web"]:
        _serve_a_window(_record)
        return
    if sys.argv[1:] == ["daemon"]:
        _serve_the_jobs(_record)
        return
    import heinzel.heads.cli  # noqa: F401 - what `hz` itself loads first
    from heinzel.kernel import boot

    boot()
    _record()


def _record() -> None:
    import heinzel
    from heinzel import __version__

    lines = [f"version {__version__}"]
    resident = sorted(module for module in sys.modules if _heinzel(module))
    for name in resident:
        names = sorted(vars(sys.modules[name]))
        lines.append(" ".join(["resident", name, *names]))
        classes = [n for n in names if _defined_class(sys.modules[name], n)]
        if classes:
            lines.append(" ".join(["define", name, *classes]))
        lines += _model_fields(name, classes)
    lines += _takes()
    calls: list[str] = []
    root = Path(heinzel.__file__).parent.parent
    for path in sorted((root / "heinzel").rglob("*.py")):
        parts = list(path.relative_to(root).with_suffix("").parts)
        package = parts[-1] == "__init__"
        module = ".".join(parts[:-1] if package else parts)
        tree = ast.parse(path.read_text())
        found = list(_lazy(module, package, tree))
        if module in sys.modules:
            found += _pending(module, package, tree, sys.modules[module])
            calls += _calls(module, package, tree, root)
        for target, names in found:
            lines.append(f"lazy {module} {target} {','.join(names)}".rstrip())
    lines += sorted(calls)
    for name in PLANNED:  # last: loading them brings more into memory, which the lines above must not see
        if name not in resident:
            lines.append(" ".join(["planned", name, *sorted(vars(importlib.import_module(name)))]))
    sys.__stdout__.write("\n".join(dict.fromkeys(lines)) + "\n")


if __name__ == "__main__":
    main()
