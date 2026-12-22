"""A read that fails must never turn into "empty" in a file that is written back later.

The pattern: a `try` that reads a file (or parses its text), an `except` of `OSError`, `ValueError`, a JSON or
validation error, and an empty list, dict, set or default object as the answer. When the list is saved after that, one
failed read (no free file handles, a half file) wipes it. Lists that are written back read through
`heinzel.services.core._durable_state`. Every place below keeps the old pattern on purpose: it is a read that is never
written back, a cache that is fetched again, or a record that is replaced whole. A new place fails this test until it
uses the shared helper or is listed here with its reason.
"""

import ast
import pathlib

import pytest

pytestmark = pytest.mark.unit

SOURCE = pathlib.Path(__file__).resolve().parents[2] / "src" / "heinzel"
DAMAGE = {
    "OSError", "ValueError", "JSONDecodeError", "ValidationError", "UnicodeDecodeError", "UnicodeError",
    "IOError", "TOMLDecodeError", "Exception", "EnvironmentError",
}  # fmt: skip
READS = {
    "read_text", "read_bytes", "load", "loads", "open", "validate_json", "model_validate_json", "read", "safe_load",
}  # fmt: skip

NEVER_WRITTEN_BACK = "a read that is never written back"
CACHE = "a cache; fetched again when it is missing"
PURE_READ = "the pure-read branch: every change reads through `_durable_state` (`for_change=True`)"
STRICT_SIDE = "a gate: unreadable means off or nothing allowed, never more"

ALLOWED: dict[tuple[str, str], str] = {
    ("heads/_harness_install.py", "_receipts"): PURE_READ,
    ("heads/web/_resume.py", "_drain"): "a pipe the parent filled; nothing on disk",
    ("modules/ai/_usage.py", "entries"): PURE_READ + "; the cut (`_prune`) reads through `read_text`",
    ("modules/ai/access/_discovery.py", "keep"): CACHE + " (the model lists of a provider)",
    ("modules/ai/access/_discovery.py", "load"): CACHE,
    ("modules/ai/access/_engine_history.py", "load"): "starts again from the chat's own transcript, by design",
    ("modules/ai/access/_gateway.py", "_json"): NEVER_WRITTEN_BACK + " (a reply's text)",
    ("modules/ai/access/_service.py", "load"): CACHE + " (the last live check of each AI option)",
    ("modules/heinzel/_measure.py", "_json"): NEVER_WRITTEN_BACK + " (measuring a listing)",
    ("modules/org/_attention_store.py", "_facts_of"): "a copy of a file that does not fit is kept first"
    " (`keep_damaged`); entries are judged one by one",
    ("modules/org/_extend_settings.py", "meeting_settings"): STRICT_SIDE + " (the meeting switches are off)",
    ("modules/org/_selection.py", "excluded"): PURE_READ,
    ("modules/system/_release_index.py", "_read"): CACHE,
    ("modules/system/_startup_adoption.py", "_history"): NEVER_WRITTEN_BACK,
    ("modules/system/_startup_adoption.py", "_note"): "the note of a look is redone when missing; replaced whole",
    ("modules/system/claude/_scan.py", "_frontmatter"): NEVER_WRITTEN_BACK + " (text of a skill file)",
    ("modules/system/client/_mcp_tokens.py", "tokens"): STRICT_SIDE + "; every change reads through `load`",
    ("modules/system/daemon/_mutation_scope.py", "added_by"): NEVER_WRITTEN_BACK,
    ("modules/system/daemon/_scheduler.py", "__post_init__"): "the daemon must start; the schedule begins from"
    " its defaults, a quarantine of an older version is lifted anyway",
    ("modules/system/daemon/_service.py", "_read_state"): "install, heartbeat and handover records are replaced"
    " whole by their writer, never read-changed-written",
    ("modules/system/doctor/_self_heal.py", "_load"): "only the counters of repair tries; a new look begins at once",
    ("modules/system/plugin/_documents.py", "toml"): NEVER_WRITTEN_BACK + " (text of a plugin's file)",
    ("modules/system/plugin/_feed.py", "load_feed"): CACHE,
    ("modules/system/plugin/_needs.py", "__init__"): CACHE + " (read from the catalog again)",
    ("modules/system/plugin/_provenance.py", "source_of"): NEVER_WRITTEN_BACK,
    ("modules/system/plugin/_setup.py", "_state"): PURE_READ,
    ("modules/system/skill/_export.py", "_table"): PURE_READ,
    ("modules/system/ui/_service.py", "_selected"): NEVER_WRITTEN_BACK + "; the change reads inside the lock",
    ("modules/system/ui/_service.py", "chosen"): NEVER_WRITTEN_BACK + "; the change reads inside the lock",
    ("modules/system/updater/_unreadable.py", "_requirement"): NEVER_WRITTEN_BACK,
    ("modules/system/updater/_update_report.py", "_plugin_versions"): "a command's answer; strict where it matters",
    ("modules/system/write/_service.py", "_allowances"): STRICT_SIDE + "; every change reads through `load`",
    ("services/ai/_models.py", "_kept"): CACHE,
    ("services/ai/_models.py", "_unanswered"): CACHE,
    ("services/core/_desktop_app.py", "read_bundle"): NEVER_WRITTEN_BACK + " (an app's Info.plist)",
    ("services/install/_chosen_wheel.py", "_read"): PURE_READ,
    ("services/install/_release.py", "_read"): CACHE,
    ("services/install/_trusted_profile.py", "local_profile"): NEVER_WRITTEN_BACK,
}  # fmt: skip


def _names(node: ast.expr | None) -> set[str]:
    if node is None:
        return {"Exception"}
    return {
        n.id if isinstance(n, ast.Name) else n.attr for n in ast.walk(node) if isinstance(n, (ast.Name, ast.Attribute))
    }


def _calls(nodes: list[ast.stmt]) -> set[str]:
    found: set[str] = set()
    for statement in nodes:
        for node in ast.walk(statement):
            if isinstance(node, ast.Call):
                function = node.func
                found.add(function.attr if isinstance(function, ast.Attribute) else getattr(function, "id", ""))
    return found


def _empty(value: ast.expr | None) -> bool:
    if value is None:
        return False
    if isinstance(value, (ast.List, ast.Dict, ast.Set, ast.Tuple)):
        return not (getattr(value, "elts", None) or getattr(value, "keys", None))
    if isinstance(value, ast.Call):
        return (not value.args and not value.keywords) or (
            isinstance(value.func, ast.Name) and value.func.id in {"set", "frozenset", "dict", "list"}
        )
    return False


def _empty_or_none(value: ast.expr) -> bool:
    return _empty(value) or (isinstance(value, ast.Constant) and value.value is None)


def _answers_empty(statements: list[ast.stmt]) -> bool:
    for statement in statements:
        if isinstance(statement, ast.Return):
            value = statement.value
            if _empty(value):
                return True
            if isinstance(value, ast.Tuple) and value.elts and all(_empty_or_none(x) for x in value.elts):
                return True
        if isinstance(statement, ast.Assign) and _empty(statement.value):
            return True
    return False


class _Places(ast.NodeVisitor):
    def __init__(self, relative: str) -> None:
        self.relative = relative
        self.functions: list[str] = []
        self.places: set[tuple[str, str]] = set()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.functions.append(node.name)
        self.generic_visit(node)
        self.functions.pop()

    visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]  # noqa: N815

    def visit_Try(self, node: ast.Try) -> None:
        if self.functions and _calls(node.body) & READS:
            for handler in node.handlers:
                if _names(handler.type) & DAMAGE and _answers_empty(handler.body):
                    self.places.add((self.relative, self.functions[-1]))
        self.generic_visit(node)


def found_places() -> set[tuple[str, str]]:
    """Every (file, function) whose failed read becomes an empty answer."""
    places: set[tuple[str, str]] = set()
    for path in sorted(SOURCE.rglob("*.py")):
        places |= places_in(path.read_text(encoding="utf-8"), path.relative_to(SOURCE).as_posix())
    return places


def places_in(text: str, relative: str) -> set[tuple[str, str]]:
    """The places in one file's `text`."""
    visitor = _Places(relative)
    visitor.visit(ast.parse(text))
    return visitor.places


def test_a_failed_read_is_not_an_empty_list_unless_it_is_listed_with_its_reason():
    places = found_places()
    assert sorted(places - ALLOWED.keys()) == [], (
        "a failed read answers 'empty' here; if the list is written back later, read it with "
        "heinzel.services.core._durable_state.load, else list the place in ALLOWED with the reason"
    )


def test_every_listed_place_still_exists():
    assert sorted(ALLOWED.keys() - found_places()) == [], "remove the places that no longer hold the pattern"


def test_every_reason_is_given():
    assert all(len(reason) > 10 for reason in ALLOWED.values())


BAD = """
def tokens(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return []
"""
GOOD = """
def tokens(path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return []
"""


def test_the_guard_sees_the_pattern_when_it_comes_back():
    assert places_in(BAD, "x.py") == {("x.py", "tokens")}
    assert places_in(GOOD, "x.py") == set()
