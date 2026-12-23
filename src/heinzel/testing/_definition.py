"""What a test runs of its own file, so that `_limits` can tell an edited test from one that only stands beside an edit.

Like `_limits`, this module imports nothing of Heinzelmännchen.
"""

import ast

__all__ = ["definition"]

_NAMED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _parts(tree: ast.Module) -> list[tuple[str, ast.stmt]]:
    """Every function, class and constant the file defines at its top level, by name."""
    parts: list[tuple[str, ast.stmt]] = []
    for node in tree.body:
        if isinstance(node, _NAMED):
            parts.append((node.name, node))
        elif isinstance(node, ast.Assign | ast.AnnAssign | ast.AugAssign):
            stored = (word for word in ast.walk(node) if isinstance(word, ast.Name) and isinstance(word.ctx, ast.Store))
            parts += [(word.id, node) for word in stored]
    return parts


def _autouse(node: ast.stmt) -> bool:
    """Whether it is a fixture that every test of the file gets without asking."""
    return isinstance(node, _NAMED) and any(
        isinstance(word, ast.keyword) and word.arg == "autouse" for word in ast.walk(node)
    )


def _names(node: ast.stmt) -> set[str]:
    """The names a definition uses: a variable, a fixture asked for as a parameter, or one named in a string."""
    words = (getattr(inner, field, None) for inner in ast.walk(node) for field in ("id", "arg", "value"))
    return {word for word in words if isinstance(word, str)}


def _plain(node: ast.stmt) -> str:
    """The definition without comments, layout and docstrings."""
    for inner in ast.walk(node):
        if isinstance(inner, _NAMED) and ast.get_docstring(inner, clean=False) is not None:
            inner.body = inner.body[1:]
    return ast.dump(node)


def definition(source: str, name: str) -> frozenset[str]:
    """What the test function (or test class) `name` runs of its own file; empty when the file doesn't define it.

    That is the function with its decorators, the fixtures, helpers and constants it names, and what those name in turn.
    """
    try:
        found = _parts(ast.parse(source))
    except (SyntaxError, ValueError):
        return frozenset()
    parts: dict[str, list[ast.stmt]] = {}
    for part, node in found:
        parts.setdefault(part, []).append(node)
    if name not in parts:
        return frozenset()
    used: set[str] = set()
    todo = {name, *(part for part, node in found if _autouse(node))}
    while todo:
        used |= todo
        todo = {word for part in todo for node in parts[part] for word in _names(node) & parts.keys()} - used
    return frozenset(_plain(node) for part in used for node in parts[part])
