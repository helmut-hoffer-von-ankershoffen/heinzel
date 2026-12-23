"""No log call of the heads, the daemon or the meetings repeats what an error says: `broke` names its kind and where.

An error's words may be somebody else's: an address, a title, a vendor's whole answer.
"""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SOURCE = Path(__file__).parents[2] / "src/heinzel"
CHECKED = ("heads", "modules/system/daemon", "modules/org")
LEVELS = {"debug", "info", "warning", "error", "critical", "exception", "log", "write"}
"""What a logger, or the daemon's `TickLog`, is called with."""
SAFE = {"broke", "type"}
"""What may be asked about an error for a log."""


def _name(node: ast.expr) -> str:
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def _logs(call: ast.Call) -> bool:
    if _name(call.func) == "log_event":
        return True
    on = _name(call.func.value).lower() if isinstance(call.func, ast.Attribute) else ""
    return _name(call.func) in LEVELS and (on in {"log", "audit"} or "logger" in on or on.endswith("_log"))


def _uses(node: ast.AST, names: set[str]) -> bool:
    """Whether one of `names` is in `node` other than in a call of `SAFE`."""
    if isinstance(node, ast.Call) and _name(node.func) in SAFE:
        return False
    if isinstance(node, ast.Name) and node.id in names:
        return True
    return any(_uses(child, names) for child in ast.iter_child_nodes(node))


def told(tree: ast.AST) -> Iterator[int]:
    """The lines of the log calls that take the words, or the traceback, of a caught error."""
    for call in (node for node in ast.walk(tree) if isinstance(node, ast.Call) and _logs(node)):
        trace = any(k.arg == "exc_info" and not (isinstance(k.value, ast.Constant) and not k.value.value)
                    for k in call.keywords)  # fmt: skip
        if trace or _name(call.func) == "exception":
            yield call.lineno
    for handler in (node for node in ast.walk(tree) if isinstance(node, ast.ExceptHandler) and node.name):
        names = {handler.name or ""}
        for node in (inner for statement in handler.body for inner in ast.walk(statement)):
            if isinstance(node, ast.Assign) and _uses(node.value, names):  # `error = str(exc)`, logged further down
                names |= {target.id for target in node.targets if isinstance(target, ast.Name)}
            elif (
                isinstance(node, ast.Call)
                and _logs(node)
                and any(_uses(value, names) for value in (*node.args, *(k.value for k in node.keywords)))
            ):
                yield node.lineno


def test_no_log_call_repeats_what_an_error_says() -> None:
    files = [path for folder in CHECKED for path in sorted((SOURCE / folder).rglob("*.py"))]
    found = [
        f"{path.relative_to(SOURCE)}:{line}"
        for path in files
        for line in sorted(set(told(ast.parse(path.read_text(encoding="utf-8")))))
    ]
    assert len(files) > 100
    assert found == [], "log `broke(exc)` instead: the kind of error and where in hz, never its words"


@pytest.mark.parametrize(
    ("said", "refused"),
    [
        ("log_event(log, 'a.b', error=str(exc))", True),
        ("log_event(log, 'a.b', error=f'x {exc}')", True),
        ("log_event(log, 'a.b', exc_info=True)", True),
        ("logger.exception('x')", True),
        ("logger.warning('x %s', exc)", True),
        ("self.log.write(1, describe(exc))", True),
        ("why = str(exc); log.write(1, why)", True),
        ("log_event(log, 'a.b', error=broke(exc), kind=type(exc).__name__)", False),
        ("print(str(exc))", False),
        ("path.write(str(exc))", False),
    ],
)
def test_the_check_tells_words_from_a_kind(said: str, refused: bool) -> None:
    assert bool(list(told(ast.parse(f"try:\n    go()\nexcept OSError as exc:\n    {said}")))) == refused
