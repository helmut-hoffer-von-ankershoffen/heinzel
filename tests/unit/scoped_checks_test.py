import ast
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled
from tests._git import git

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]  # the import graph parses the tree: ~1 s idle, more loaded

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("scoped_checks", REPO / "scripts" / "scoped_checks.py")
assert spec
assert spec.loader
scoped = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scoped)
sys.path.insert(0, str(REPO / "scripts"))
import related_tests as scoped_related  # noqa: E402 - needs the scripts path above
import steps as step_runner  # noqa: E402 - the same named-step runner used by the hook

_real_configured_push_check = scoped.configured_push_check
_real_only_main_came_in = scoped.only_main_came_in


@pytest.fixture(autouse=True)
def _without_host_gate(monkeypatch):
    """Keep mocked dispatch independent of the caller's gate and source-bound hook packet."""
    monkeypatch.setattr(scoped.shutil, "which", lambda _: None)
    monkeypatch.setattr(scoped, "configured_push_check", lambda: "")  # the clone's opt-in never decides here
    monkeypatch.setattr(scoped, "only_main_came_in", lambda: False)  # nor what this very checkout merged last
    monkeypatch.delenv("HZ_LOCAL_TEST_SCOPE", raising=False)
    monkeypatch.delenv("HZ_LOCAL_TEST_SCOPE_SHA256", raising=False)
    monkeypatch.delenv("HZ_LOCAL_MIXED_SCOPE", raising=False)
    monkeypatch.delenv("HZ_LOCAL_MIXED_SCOPE_SHA256", raising=False)
    monkeypatch.delenv("HZ_LOCAL_MIXED_BASE_REF", raising=False)
    monkeypatch.delenv("HZ_LOCAL_MIXED_GUARD_BINDING", raising=False)
    monkeypatch.delenv("HZ_DEV_PUSH_REFS_FILE", raising=False)


def test_mocked_dispatch_isolates_an_inherited_source_bound_packet(monkeypatch, tmp_path):
    packet = tmp_path / "caller-scope.json"
    data = json.dumps(
        {
            "schema": 1,
            "base": "a" * 40,
            "head": "b" * 40,
            "tree": "c" * 40,
            "owning": ["tests/unit/caller_test.py"],
            "hosted_only": [],
        }
    ).encode()
    packet.write_bytes(data)
    monkeypatch.setenv("HZ_LOCAL_TEST_SCOPE", str(packet))
    monkeypatch.setenv("HZ_LOCAL_TEST_SCOPE_SHA256", hashlib.sha256(data).hexdigest())
    # Reproduce entering this module from the real pre-push environment.
    _without_host_gate.__wrapped__(monkeypatch)
    assert "HZ_LOCAL_TEST_SCOPE" not in os.environ
    assert "HZ_LOCAL_TEST_SCOPE_SHA256" not in os.environ
    assert scoped.local_python_scope(["docs/guides/install.md"], "d" * 40) is None


@pytest.fixture
def gate_calls(monkeypatch, tmp_path):
    gate = str(tmp_path / "sm")
    monkeypatch.setattr(scoped.shutil, "which", lambda name: gate if name == "sm" else None)
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(scoped.subprocess, "run", run)
    return gate, calls


def gated(gate: str, timeout: int, *command: str, light: bool = False) -> list[str]:
    lane = ["--light"] if light else []
    return [
        gate,
        "gate",
        "run",
        *lane,
        "--timeout",
        str(timeout),
        "--max-wait",
        str(scoped.GATE_MAX_WAIT),
        "--",
        *command,
    ]


@pytest.mark.parametrize(("mode", "timeout"), [("preflight", 1800), ("fast", 300)])
def test_a_full_core_check_passes_the_actual_make_command_to_the_heavy_gate(monkeypatch, gate_calls, mode, timeout):
    gate, calls = gate_calls
    monkeypatch.setattr(sys, "argv", ["scoped_checks.py", mode, "--base", "origin/main"])
    monkeypatch.setattr(scoped, "resolve_base", lambda _: "a" * 40)
    monkeypatch.setattr(scoped, "changed_paths", lambda *_: ["README.md"])

    scoped.main()

    [(command, kwargs)] = calls
    target = ["preflight", "BASE=" + "a" * 40] if mode == "preflight" else ["check-fast"]
    timeout = timeout if mode == "preflight" else scoped.limit(timeout)
    assert command == gated(gate, timeout, "make", *target)
    assert kwargs["timeout"] > scoped.GATE_MAX_WAIT + timeout  # the outer watchdog leaves room for admission and run


def test_only_the_selected_documentation_push_checks_take_the_light_lane(monkeypatch, gate_calls):
    gate, calls = gate_calls
    monkeypatch.setattr(sys, "argv", ["scoped_checks.py", "push"])
    monkeypatch.setattr(scoped, "resolve_base", lambda _: "a" * 40)
    monkeypatch.setattr(scoped, "changed_paths", lambda *_: ["docs/guides/install.md"])

    with pytest.raises(SystemExit) as done:
        scoped.main()

    assert done.value.code == 0
    [(guard, _), (docs, _)] = calls
    assert guard == gated(gate, 180, *scoped.early_guard_commands(["docs/guides/install.md"])[0], light=True)
    assert docs == gated(
        gate, 600, "uv", "run", "--quiet", "--script", "scripts/steps.py", *scoped.DOCS_STEPS, light=True
    )


def test_a_caller_cannot_skip_the_gate_or_raise_its_queue_deadline(monkeypatch, gate_calls):
    gate, calls = gate_calls

    scoped.run_check(["make", "check-fast"], timeout=300)  # unscaled: the limit passed through, asserted

    [(command, kwargs)] = calls
    assert command == gated(gate, 300, "make", "check-fast")
    assert scoped.GATE_MAX_WAIT == 3600
    assert kwargs["timeout"] == scoped.GATE_MAX_WAIT + 300 + 30


@pytest.mark.parametrize("gate_path", [None, "bin/sm"])
def test_checks_run_directly_with_the_same_runtime_limit_without_an_absolute_gate(monkeypatch, gate_calls, gate_path):
    _, calls = gate_calls
    monkeypatch.setattr(scoped.shutil, "which", lambda _: gate_path)
    monkeypatch.delenv("HZ_REQUIRE_GATE", raising=False)

    scoped.run_check(["make", "check-fast"], timeout=300)  # unscaled: the limit passed through

    [(command, kwargs)] = calls
    assert command == ["make", "check-fast"]
    assert kwargs["timeout"] == 300


@pytest.mark.parametrize("gate_path", [None, "absolute"])
def test_no_check_inherits_the_git_variables_of_the_pre_push_hook(monkeypatch, gate_calls, gate_path):
    """A test in a check must not reach the pushing worktree's index through the hook's GIT_DIR (bead 70clb)."""
    gate, calls = gate_calls
    monkeypatch.setattr(scoped.shutil, "which", lambda _: gate if gate_path else None)
    monkeypatch.delenv("HZ_REQUIRE_GATE", raising=False)
    for key in ("HZ_LOCAL_MIXED_SCOPE", "HZ_LOCAL_MIXED_SCOPE_SHA256", "HZ_LOCAL_MIXED_GUARD_BINDING"):
        monkeypatch.delenv(key, raising=False)
    for key in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY", "GIT_PREFIX"):
        monkeypatch.setenv(key, "the-pushing-worktree")
    monkeypatch.setenv("CHECK_KEPT_VARIABLE", "1")

    scoped.run_check(["make", "check-fast"], timeout=scaled(300))

    [(_, kwargs)] = calls
    assert [key for key in kwargs["env"] if key.startswith("GIT_")] == []
    assert kwargs["env"]["CHECK_KEPT_VARIABLE"] == "1"
    assert os.environ["GIT_DIR"] == "the-pushing-worktree"  # the runner's own git calls keep the hook's view


CHECK_TIMEOUT = 300  # an argument the refusal never reaches, not a wait of this test


def test_a_host_that_requires_the_gate_refuses_to_run_checks_unqueued(monkeypatch, gate_calls, capsys):
    _, calls = gate_calls
    monkeypatch.setattr(scoped.shutil, "which", lambda _: None)
    monkeypatch.setenv("HZ_REQUIRE_GATE", "1")

    with pytest.raises(SystemExit) as stopped:
        scoped.run_check(["make", "check-fast"], timeout=CHECK_TIMEOUT)

    assert stopped.value.code == 2
    assert calls == []
    assert len(capsys.readouterr().err.strip().splitlines()) == 1


def names(steps: list[str]) -> list[str]:
    return [step.lstrip("&").split("=", 1)[0] for step in steps]


def test_documents_alone_run_the_documentation_checks_and_no_web_or_unit_suite():
    steps = scoped.scoped_steps(["docs/guides/install.md", "README.md", "docs/overrides/home.html"])
    assert names(steps) == ["template", "docs", "demo", "typos", "tests"]


def test_site_assets_and_configuration_run_only_the_documentation_checks():
    steps = scoped.scoped_steps(["docs/assets/website/site.css", "mkdocs.yml"])
    assert names(steps) == ["template", "docs", "demo", "typos", "tests"]


def test_web_files_alone_run_the_web_checks_without_python_unit_tests_or_the_managed_backend():
    steps = scoped.scoped_steps(["web/src/components/ErrorScreen.tsx"])
    assert names(steps) == ["web-prepare", "web-lint", "web-client", "web-types", "web-tests"]


@pytest.mark.parametrize(
    ("selection", "arguments"),
    [
        (None, ""),
        (
            "web/src/sound/StreamPlayer.test.tsx web/src/sound/stream.test.ts",
            " --maxWorkers=2 ./src/sound/StreamPlayer.test.tsx ./src/sound/stream.test.ts",
        ),
    ],
)
def test_web_push_keeps_all_guards_and_only_changes_the_vitest_step(monkeypatch, gate_calls, selection, arguments):
    gate, calls = gate_calls
    changed = ["docs/guides/install.md", "web/src/sound/PlayerCard.tsx"]
    monkeypatch.setattr(sys, "argv", ["scoped_checks.py", "push"])
    monkeypatch.setattr(scoped, "resolve_base", lambda _: "a" * 40)
    monkeypatch.setattr(scoped, "changed_paths", lambda *_: changed)
    monkeypatch.setenv("WEB_TESTS", "")  # The scoped path does not accept a Make command override.
    monkeypatch.delenv("WEB_TEST_FILES", raising=False)
    if selection is not None:
        monkeypatch.setenv("WEB_TEST_FILES", selection)

    with pytest.raises(SystemExit) as done:
        scoped.main()

    assert done.value.code == 0
    [(guard, _), (command, _)] = calls
    assert guard == gated(gate, 180, *scoped.early_guard_commands(changed)[0])
    assert command == gated(
        gate,
        600,
        "uv",
        "run",
        "--quiet",
        "--script",
        "scripts/steps.py",
        *scoped.DOCS_STEPS,
        f"web-prepare={scoped.WEB} prepare",
        *scoped.WEB_STEPS[:-1],
        f"&web-tests={scoped.WEB} exec vitest run{arguments}",
    )


@pytest.mark.parametrize(
    "selection",
    [
        "",
        " \t ",
        "--passWithNoTests",
        "web/src/sound/StreamPlayer.test.tsx;whoami",
        "web/src/sound/$(whoami).test.ts",
        "web/src/sound/../sound/StreamPlayer.test.tsx",
        "/web/src/sound/StreamPlayer.test.tsx",
        "web/src/sound/*.test.ts",
        "web/src/sound/PlayerCard.tsx",
        "web/src/sound/StreamPlayer.test.tsx web/src/missing.test.ts",
    ],
)
def test_invalid_web_push_selection_fails_before_launching_vitest(monkeypatch, gate_calls, capsys, selection):
    _, calls = gate_calls
    monkeypatch.setattr(sys, "argv", ["scoped_checks.py", "push"])
    monkeypatch.setattr(scoped, "resolve_base", lambda _: "a" * 40)
    monkeypatch.setattr(scoped, "changed_paths", lambda *_: ["web/src/sound/PlayerCard.tsx"])
    monkeypatch.setenv("WEB_TEST_FILES", selection)

    with pytest.raises(SystemExit) as done:
        scoped.main()

    assert done.value.code == 2
    assert "WEB_TEST_FILES" in capsys.readouterr().err
    assert calls == []


def test_web_push_does_not_accept_a_symlink_as_a_test_file(monkeypatch, tmp_path):
    monkeypatch.setattr(scoped, "ROOT", tmp_path)
    outside = tmp_path / "outside.test.ts"
    outside.touch()
    alias = tmp_path / "web" / "src" / "alias.test.ts"
    alias.parent.mkdir(parents=True)
    alias.symlink_to(outside)

    with pytest.raises(ValueError, match="existing web test file"):
        scoped.scoped_steps(["web/src/feature.ts"], web_test_files="web/src/alias.test.ts")


@pytest.fixture
def pushed(tmp_path, monkeypatch):
    """A branch whose head is on GitHub, and a main that has moved on since."""

    def commit(name, text):
        (tmp_path / name).write_text(text)
        git(tmp_path, "add", name)
        git(tmp_path, "commit", "-q", "-m", f"feat: {name}")

    git(tmp_path, "init", "-q", "-b", "main")
    commit("shared", "one\n")
    git(tmp_path, "switch", "-q", "-c", "feat/x")
    commit("own", "mine\n")
    git(tmp_path, "update-ref", "refs/remotes/origin/feat/x", "HEAD")
    git(tmp_path, "switch", "-q", "main")
    commit("shared", "two\n")
    git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(tmp_path, "switch", "-q", "feat/x")
    for name in [name for name in os.environ if name.startswith("GIT_") and name != "GIT_TEMPLATE_DIR"]:
        monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)
    return commit


def merge(*options):
    git(Path.cwd(), "merge", "-q", "--no-edit", *options)


def test_a_clean_merge_of_main_onto_a_pushed_head_adds_nothing_of_the_branch(pushed):
    assert not _real_only_main_came_in()  # nothing new at all: nobody asks for the short run
    merge("origin/main")
    assert _real_only_main_came_in()
    git(Path.cwd(), "switch", "-q", "main")
    pushed("later", "three\n")
    git(Path.cwd(), "update-ref", "refs/remotes/origin/main", "HEAD")
    git(Path.cwd(), "switch", "-q", "feat/x")
    merge("origin/main")  # twice before one push
    assert _real_only_main_came_in()


def test_a_commit_of_the_branches_own_after_the_last_push_is_tested(pushed):
    pushed("own", "changed\n")
    merge("origin/main")
    assert not _real_only_main_came_in()


def test_a_commit_on_top_of_the_merge_is_tested(pushed):
    merge("origin/main")
    pushed("own", "changed\n")
    assert not _real_only_main_came_in()


def test_a_merge_that_changed_something_by_itself_is_tested(pushed):
    merge("--no-commit", "--no-ff", "origin/main")
    pushed("own", "slipped in\n")
    assert git(Path.cwd(), "rev-list", "--parents", "-n", "1", "HEAD").stdout.count(" ") == 2
    assert not _real_only_main_came_in()


def test_a_merge_of_another_branch_is_tested(pushed):
    git(Path.cwd(), "switch", "-q", "-c", "other", "main")
    pushed("other", "not on main\n")
    git(Path.cwd(), "switch", "-q", "feat/x")
    merge("other")
    assert not _real_only_main_came_in()


def test_a_checkout_git_cannot_read_is_tested(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "nowhere"))
    assert not _real_only_main_came_in()


@pytest.mark.parametrize("changed", [["web/src/app/App.tsx"], ["src/heinzel/kernel/_kernel.py"], ["docs/README.md"]])
def test_an_update_with_main_checks_the_generated_files_and_nothing_twice(monkeypatch, gate_calls, changed):
    gate, calls = gate_calls
    monkeypatch.setattr(sys, "argv", ["scoped_checks.py", "push"])
    monkeypatch.setattr(scoped, "resolve_base", lambda _: "a" * 40)
    monkeypatch.setattr(scoped, "changed_paths", lambda *_: changed)
    monkeypatch.setattr(scoped, "only_main_came_in", lambda: True)
    with pytest.raises(SystemExit) as done:
        scoped.main()
    assert done.value.code == 0
    [(command, _)] = calls
    assert command == gated(gate, 180, *scoped.GENERATED_COMMAND, light=True)


def test_documents_and_web_files_run_both():
    steps = scoped.scoped_steps(["docs/TEAMS.md", "web/src/index.css"])
    assert "docs" in names(steps)
    assert "web-lint" in names(steps)


@pytest.mark.parametrize(
    "changed",
    [
        [],
        ["src/heinzel/modules/system/updates.py"],
        ["docs/TEAMS.md", "Makefile"],
        ["web/package.json", "scripts/ship.py"],
        ["tests/unit/x_test.py"],
        ["docs/install.sh"],
    ],
)
def test_anything_else_runs_the_full_fast_gate(changed):
    assert scoped.scoped_steps(changed) is None


def test_the_scoped_commands_are_the_ones_make_check_fast_runs():
    """A scoped step that drifts from the Makefile would check something else than the full gate does."""
    makefile = (REPO / "Makefile").read_text(encoding="utf-8")
    for step in scoped.DOCS_STEPS[:3]:
        assert step.split("=", 1)[1] in makefile
    for fragment in ("exec biome ci .", "client --check", "tsc --noEmit -p .", "exec vitest run"):
        assert fragment in makefile
        assert any(fragment in step for step in scoped.WEB_STEPS)


def test_the_document_tests_exist():
    assert [path for path in scoped.MARKDOWN_TESTS if not (REPO / path).is_file()] == []


@pytest.mark.parametrize(
    ("changed", "web"),
    [
        (["src/heinzel/kernel/_kernel.py", "tests/unit/x_test.py", "scripts/ship.py", "AGENTS.md"], False),
        (["web/src/components/A.tsx"], True),
        (["desktop/main.ts", "scripts/x.py"], True),
        (["pyproject.toml"], True),
        (["uv.lock", "src/heinzel/a.py"], True),
    ],
)
def test_only_changes_that_touch_the_web_app_run_its_tests(changed, web):
    assert scoped.touches_web(changed) is web


def test_docs_tooling_and_its_tests_run_the_documentation_checks_not_the_full_gate():
    changed = [
        "docs/TEAMS.md",
        "scripts/site_pages.py",
        "scripts/sync_template.py",
        "tests/unit/site_catalog_test.py",
        "tests/unit/documentation_test.py",
    ]
    steps = scoped.scoped_steps(changed)
    assert names(steps)[:7] == ["format", "ruff", "template", "docs", "demo", "typos", "tests"]
    assert steps[6] == scoped.DOCS_STEPS[-1]
    expected = [
        "tests/unit/ci_test.py",
        "tests/unit/ci_selection_test.py",
        *sorted(str(path.relative_to(REPO)) for path in (REPO / "tests/unit").glob("site_*_test.py")),
    ]
    assert [step.split()[3] for step in steps[7:]] == expected
    assert len(names(steps)) == len(set(names(steps)))
    assert all(step.split()[-5:] == steps[6].split()[-5:] for step in steps[7:])
    assert all(not step.startswith("&") for step in steps[7:])  # no parallel test sessions
    groups = step_runner.groups(steps)
    try:
        assert all(len(group) == 1 for group in groups[-len(expected) :])
        assert [group[0].name for group in groups[-len(expected) :]] == names(steps)[7:]
    finally:
        for group in groups:
            for step in group:
                step.output.close()
    assert "scripts/site_pages.py" in steps[0]
    assert "--check" in steps[0]


def test_docs_tooling_alone_is_enough_for_the_scope():
    assert scoped.scoped_steps(["scripts/check_docs.py"]) is not None
    assert scoped.scoped_steps(["tests/unit/sync_template_test.py"]) is not None
    steps = scoped.scoped_steps(["tests/unit/sync_template_test.py"])
    assert sum("tests/unit/ci_test.py" in step for step in steps[7:]) == 1
    assert sum("tests/unit/sync_template_test.py" in step for step in steps[7:]) == 1


@pytest.mark.parametrize(
    "changed",
    [
        ["docs/TEAMS.md", "Makefile"],
        ["scripts/site_pages.py", "scripts/pr.sh"],
        ["scripts/site_pages.py", "scripts/steps.py"],
        ["scripts/site_pages.py", "src/heinzel/kernel/_kernel.py"],
        ["scripts/sitemap.py"],
        ["tests/unit/site_catalog_test.py", "tests/unit/ship_test.py"],
    ],
)
def test_anything_beyond_docs_and_their_tooling_runs_the_full_gate(changed):
    assert scoped.scoped_steps(changed) is None


def overrides(changed):
    return dict(item.split("=", 1) for item in scoped.python_overrides(changed))


def test_the_push_hook_runs_the_types_and_only_the_unit_tests_related_to_the_change():
    given = overrides(["src/heinzel/modules/system/updater/_update.py"])
    targets = given["UNIT_TARGETS"].split()
    assert "tests/unit/runtime/updater/system_update_test.py" in targets
    every = list((REPO / "tests/unit").rglob("*_test.py"))
    assert 0 < 17 * len(targets) < len(every)  # a few, not the full run: 20 of 340 when this was written
    assert "mypy" in given["FAST_TYPES"]
    assert "pyright" in given["FAST_TYPES"]
    assert given["WEB_TESTS"] == given["MANAGED_CHECK"] == ""


def test_a_changed_test_file_runs_itself_and_a_changed_script_runs_the_tests_that_name_it():
    assert overrides(["tests/unit/ship_test.py"])["UNIT_TARGETS"] == "tests/unit/ship_test.py"
    assert "tests/unit/ship_test.py" in overrides(["scripts/ship.py"])["UNIT_TARGETS"].split()


@pytest.mark.parametrize(
    "changed", ["src/heinzel/__init__.py", "src/heinzel/kernel/__init__.py", "src/heinzel/ports.py"]
)
def test_a_change_to_the_public_api_selects_its_snapshot_test(changed):
    """Bead ashf: a head that changed a public package passed review with public_api_test.py failing on it."""
    assert "tests/unit/public_api_test.py" in (scoped_related.related_tests([changed]) or [])


@pytest.mark.parametrize(
    "changed",
    [
        ["pyproject.toml"],
        ["tests/conftest.py"],
        ["src/heinzel/modules/system/updater/_update.py", "src/heinzel/x.json"],
    ],
)
def test_changes_that_cannot_be_mapped_to_tests_never_run_the_whole_unit_suite(changed):
    assert scoped_related.related_tests(changed) is None
    assert overrides(changed)["UNIT_TARGETS"] == "tests/unit/scoped_checks_test.py"  # CI runs the full suite


def test_a_change_no_test_reaches_still_runs_the_hooks_own_test():
    assert overrides(["docs/TEAMS.md", "scripts/__nothing_mentions_this__.py"])["UNIT_TARGETS"] == (
        "tests/unit/scoped_checks_test.py"
    )


def test_imports_follow_the_defining_module_not_the_package_that_re_exports_it():
    """`from heinzel import Config` must not make every test depend on everything `heinzel` imports."""
    graph = scoped_related.graph()
    assert "src/heinzel/modules/system/updater/_update.py" not in graph.imports["tests/conftest.py"]
    assert "tests/unit/runtime/updater/system_update_test.py" in graph.dependents(
        {"src/heinzel/modules/system/updater/_update.py"}
    )


@pytest.mark.parametrize(
    "statement",
    [
        "if True: import heinzel.kernel\n",
        "value = 1; import heinzel.kernel\n",
        "import \\\n    heinzel.kernel\n",
        "from heinzel.kernel import (  # factory )\n    Config,  # a (comment)\n)\n",
    ],
)
def test_valid_import_syntax_keeps_its_dependents_in_the_graph(tmp_path, monkeypatch, statement):
    monkeypatch.setattr(scoped_related, "ROOT", tmp_path)
    package = tmp_path / "src/heinzel/kernel/__init__.py"
    package.parent.mkdir(parents=True)
    package.write_text("class Config: pass\n", encoding="utf-8")
    test = tmp_path / "tests/unit/example_test.py"
    test.parent.mkdir(parents=True)
    test.write_text(statement, encoding="utf-8")
    graph = scoped_related.Graph()
    assert "tests/unit/example_test.py" in graph.dependents({"src/heinzel/kernel/__init__.py"})


def test_reading_imports_walks_only_statement_blocks_so_a_cold_graph_stays_cheap(monkeypatch):
    """The first test per worker builds the whole-tree graph inside the unit limit; expressions hold no imports."""
    walked = []
    every_node = scoped_related.ast.iter_child_nodes

    def counted(node):
        walked.append(type(node).__name__)
        return every_node(node)

    text = "import a\nx = [f(y) for y in z]\ntry:\n    import b\nexcept E:\n    import c\nelse:\n    import d\n"
    text += "match v:\n    case 1:\n        import e\nclass K:\n    def m(self):\n        from f import g\n"
    # A local context: undo() would also undo the shared isolation of HOME and the HZ directories.
    with monkeypatch.context() as patch:
        patch.setattr(scoped_related.ast, "iter_child_nodes", counted)
        found = [(top, node.names[0].name) for top, node in scoped_related.import_statements(text)]
    assert walked == []  # walking every node of every expression doubled the cost of a cold graph
    assert sorted(found) == [(False, "b"), (False, "c"), (False, "d"), (False, "e"), (False, "g"), (True, "a")]


def test_an_import_only_type_checkers_read_is_no_dependency_but_its_else_branch_is():
    text = "if TYPE_CHECKING:\n    import a\nelse:\n    import b\nif typing.TYPE_CHECKING:\n    import c\n"
    text += "if not TYPE_CHECKING:\n    import d\n"
    found = sorted(node.names[0].name for _, node in scoped_related.import_statements(text))
    assert found == ["b", "d"]


def test_a_leaf_service_change_selects_its_own_tests_not_the_whole_unit_suite():
    """Bead ytb6d: an annotation-only import and `scaled` from the fixture plugin selected 380 of 591 test files for
    a change to `_attention.py`, so the push ran nearly the whole unit suite into its 120 s session limit."""
    related = scoped_related.related_tests(["src/heinzel/services/core/_attention.py"]) or []
    assert "tests/unit/modules/attention_plan_test.py" in related
    assert 0 < len(related) < 40
    assert "tests/unit/ci_test.py" not in (scoped_related.related_tests(["src/heinzel/kernel/_kernel.py"]) or [])


def test_a_test_asking_for_a_plugin_fixture_depends_on_the_plugin_and_a_plugin_change_runs_everything():
    graph = scoped_related.graph()
    assert scoped_related.TESTING_PLUGIN in graph.imports["tests/unit/conformance_test.py"]
    assert scoped_related.TESTING_PLUGIN not in graph.imports["tests/unit/ci_test.py"]
    assert scoped_related.related_tests([scoped_related.TESTING_PLUGIN]) is None


@pytest.fixture
def small_tree(tmp_path, monkeypatch):
    """A checkout of a few files: `kernel` is used by `service`, `service` by `head`; each has tests."""
    files = {
        "src/heinzel/kernel.py": "",
        "src/heinzel/service.py": "from heinzel.kernel import x\n",
        "src/heinzel/head.py": "from heinzel.service import x\n",
        "tests/unit/kernel_test.py": "",
        "tests/unit/zone_test.py": "import heinzel.kernel\n",
        "tests/unit/alarm_test.py": "import heinzel.kernel\n",
        "tests/unit/service_test.py": "import heinzel.service\n",
        "tests/unit/head_test.py": "import heinzel.head\n",
        "tests/unit/icons_test.py": 'ICON = "web/public/icon.svg"\n',
        "tests/integration/start_test.py": "import heinzel.kernel\n",
        "tests/integration/head_flow_test.py": "import heinzel.head\n",
        "tests/e2e/page_test.py": "import heinzel.kernel\n",
        "scripts/tool.py": "",
        "tests/unit/runs_test.py": 'SCRIPT = "scripts/tool.py"\n',
        "tests/unit/lane_costs.toml": '[linux]\n"unit/zone_test.py" = 0.2\n"unit/alarm_test.py" = 40.0\n',
    }
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(scoped_related, "ROOT", tmp_path)
    scoped_related.graph.cache_clear()
    yield tmp_path
    scoped_related.graph.cache_clear()


def test_the_closest_tests_come_first_and_the_quicker_among_equals(small_tree):
    tests, missed = scoped_related.closest_tests(["src/heinzel/kernel.py"])
    assert tests == [
        "tests/unit/kernel_test.py",  # named after it
        "tests/unit/zone_test.py",  # 0.2 s
        "tests/integration/start_test.py",  # no number yet: counts as 1 s
        "tests/unit/alarm_test.py",  # 40 s
        "tests/unit/service_test.py",
        "tests/unit/head_test.py",
    ]
    assert missed == (
        "1 integration test file(s) that reach the change only through other modules; every end-to-end test"
    )


def test_a_file_that_cannot_be_mapped_no_longer_hides_the_tests_of_the_others(small_tree):
    """22 of 37 faults had passed a check that ran no related test, because of one such file in the change."""
    data = ["pyproject.toml", "web/src/app.tsx", "web/src/b.tsx", ".github/workflows/ci.yml", "tests/conftest.py"]
    changed = ["src/heinzel/head.py", *data]
    assert scoped_related.related_tests(changed) is None  # the push hook keeps its own answer
    tests, missed = scoped_related.closest_tests(changed)
    assert tests == ["tests/unit/head_test.py", "tests/integration/head_flow_test.py"]
    assert missed == (
        "4 changed file(s) that no test names (web/ 2, pyproject.toml, .github/ 1); "
        "tests/conftest.py, which every test loads; every end-to-end test"
    )


@pytest.mark.parametrize(
    ("changed", "test"),
    [("web/public/icon.svg", "tests/unit/icons_test.py"), ("scripts/tool.py", "tests/unit/runs_test.py")],
)
def test_a_test_that_names_a_changed_file_is_close_to_it(small_tree, changed, test):
    assert scoped_related.closest_tests([changed]) == ([test], "every end-to-end test")


def test_the_command_prints_the_closest_tests_and_then_what_they_do_not_cover():
    run = [sys.executable, str(REPO / "scripts/related_tests.py")]
    done = subprocess.run(
        [*run, "--closest", "src/heinzel/services/core/_attention.py", "pyproject.toml"],
        capture_output=True,
        text=True,
        check=True,
        timeout=process_hang(),
    )
    *tests, last = done.stdout.splitlines()
    assert "tests/unit/modules/attention_plan_test.py" in tests
    assert all(re.fullmatch(r"tests/(unit|integration)/.+_test\.py", test) for test in tests)
    assert last.startswith("not covered: ")


def test_every_import_resolves_to_a_file_of_the_tree_even_on_a_case_insensitive_disk():
    """`from heinzel import Kernel` once resolved to a `heinzel/Kernel` package only a macOS disk claims."""
    graph = scoped_related.graph()
    assert {target for targets in graph.imports.values() for target in targets} <= graph.known
    assert "src/heinzel/kernel/_kernel.py" in graph.imports["tests/unit/kernel/kernel_test.py"]


def test_make_check_fast_by_hand_is_the_full_unit_run():
    makefile = (REPO / "Makefile").read_text(encoding="utf-8")
    assert "UNIT_TARGETS ?=\n" in makefile
    assert "FAST_TYPES ?=\n" in makefile
    assert (
        "uv run pytest $(UNIT_TARGETS) -m 'unit and not perf' -n $(PARALLEL_WORKERS) $(UNIT_STOP) -q "
        "--session-timeout=120" in makefile
    )
    assert "UNIT_STOP ?= -x\n" in makefile


def test_the_pre_push_hook_keeps_the_confidentiality_and_commit_checks():
    config = (REPO / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    assert "id: confidentiality-branch" in config
    assert "id: check-fast" in config
    assert "scoped_checks.py push" in config


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("docs/guides/install.md", {"guides", "hints"}),
        ("docs/guides/install.md.bak", set()),
        ("docs/ARCHITECTURE.md", set()),
        ("web/src/main.tsx", set()),
        ("plugins/example/module.py", set()),
        ("tests/fixtures/example_test.py", {"standards"}),
        ("template/tests/conftest.py", {"standards"}),
        (
            "tests/integration/managed_backend_broker_test.py",
            {"deadline_lint", "standards", "lane_costs", "integration_halves"},
        ),
        ("tests/integration/lane_costs.toml", {"standards", "lane_costs", "integration_halves"}),
        ("tests/integration_lanes.py", {"standards", "lane_costs", "integration_halves"}),
        ("tests/support/conftest.py", {"deadline_lint", "standards"}),
        ("src/heinzel/modules/system/lifecycle/_service.py", {"standards", "guides", "hints", "ui_control_startup"}),
        ("src/heinzel/modules/system/__init__.py", {"standards", "guides", "hints"}),
        (
            ".github/workflows/ci.yml",
            {"browser_runtime_setup", "ci_supervised", "ci", "ci_selection", "web_build", "e2e_lane_partition"},
        ),
        (
            "tests/e2e/offline_uninstall_test.py",
            {
                "standards",
                "deadline_lint",
                "browser_runtime_setup",
                "ci_supervised",
                "ci",
                "ci_selection",
                "web_build",
                "e2e_lane_partition",
            },
        ),
        (
            "Makefile",
            {"browser_runtime_setup", "ci_supervised", "ci", "ci_selection", "web_build", "e2e_lane_partition"},
        ),
        (
            "tests/e2e/new_test.py",
            {
                "standards",
                "deadline_lint",
                "browser_runtime_setup",
                "ci_supervised",
                "ci",
                "ci_selection",
                "web_build",
                "e2e_lane_partition",
            },
        ),
        (
            "tests/e2e/_ui_service.py",
            {
                "standards",
                "ui_service_fixture",
                "browser_runtime_setup",
                "ci_supervised",
                "ci",
                "ci_selection",
                "web_build",
                "e2e_lane_partition",
            },
        ),
        (
            "tests/unit/web_build_test.py",
            {
                "standards",
                "deadline_lint",
                "browser_runtime_setup",
                "ci_supervised",
                "ci",
                "ci_selection",
                "web_build",
                "e2e_lane_partition",
            },
        ),
    ],
)
def test_early_guards_select_only_owning_inputs(path, expected):
    commands = scoped.early_guard_commands([path])
    actual = {
        Path(argument.split("::")[0]).stem.removesuffix("_test")
        for command in commands
        for argument in command
        if argument.startswith("tests/") and (argument.endswith(".py") or "::" in argument)
    }
    assert actual == expected
    for command in commands:
        if "tests/e2e" in command:
            assert command[command.index("-m") + 1] == "integration"
            assert "tests/integration/e2e_lane_partition_test.py" in command


@pytest.mark.parametrize("path", ["tests/fixtures/example.py", "docs/guides/install.md", ".github/workflows/ci.yml"])
def test_push_stops_at_failing_existing_guard_before_any_full_or_scoped_commands(monkeypatch, path):
    monkeypatch.setattr(sys, "argv", ["scoped_checks.py", "push"])
    monkeypatch.setattr(scoped, "resolve_base", lambda _: "a" * 40)
    monkeypatch.setattr(scoped, "changed_paths", lambda *_: [path])
    calls = []

    def fail(command, **kwargs):
        calls.append(command)
        assert kwargs["check"] is True
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(scoped.subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        scoped.main()
    assert calls == scoped.early_guard_commands([path])[:1]


@pytest.mark.parametrize("target", ["check-fast", "preflight"])
def test_direct_make_stops_before_web_preparation_or_full_checks_when_early_guard_fails(tmp_path, target):
    """Execute the real Make recipe with a failing guard runner; no product command can run."""
    executable = tmp_path / "uv"
    record = tmp_path / "commands"
    executable.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$EARLY_GUARD_RECORD"\nexit 23\n')
    executable.chmod(0o700)
    result = subprocess.run(
        ["make", "--no-print-directory", target],
        cwd=REPO,
        env={**os.environ, "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"], "EARLY_GUARD_RECORD": str(record)},
        capture_output=True,
        text=True,
        check=False,
        timeout=process_hang(),
    )
    assert result.returncode != 0
    commands = record.read_text().splitlines()
    assert len(commands) == 1
    assert "scripts/scoped_checks.py early-" in commands[0]
    assert ("early-preflight --base" in commands[0]) is (target == "preflight")


def test_core_early_guards_are_not_copied_into_the_plugin_template():
    spec = importlib.util.spec_from_file_location("sync_template_early", REPO / "scripts/sync_template.py")
    assert spec
    assert spec.loader
    sync = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sync)
    assert "scoped_checks.py early-" not in sync.makefile()


@pytest.mark.parametrize("mode", ["early-fast", "early-preflight"])
def test_direct_make_guards_include_branch_and_uncommitted_inputs(monkeypatch, mode):
    monkeypatch.setattr(sys, "argv", ["scoped_checks.py", mode, "--base", "HEAD~1"])
    monkeypatch.setattr(scoped, "resolve_base", lambda base: "a" * 40 if base == "HEAD~1" else None)
    calls = []

    def changed(mode, base):
        assert base == "a" * 40
        return ["docs/guides/install.md"] if mode == "preflight" else ["tests/fixtures/example.py"]

    monkeypatch.setattr(scoped, "changed_paths", changed)
    monkeypatch.setattr(scoped, "run_early_guards", calls.append)
    scoped.main()
    assert calls == [["docs/guides/install.md", "tests/fixtures/example.py"]]


def test_early_ci_guards_use_whole_owning_files_so_test_renames_do_not_break_preflight():
    *commands, generated = scoped.early_guard_commands([".github/workflows/ci.yml", "src/heinzel/kernel/example.py"])
    assert generated[4:5] == ["scripts/steps.py"]
    assert [command[3:-5] for command in commands] == [
        ["tests/unit/ci_test.py"],
        ["tests/unit/ci_selection_test.py"],
        [
            "tests/unit/standards_test.py::test_documented_setting_variables_equal_the_registered_kernel_and_module_settings",
            "tests/unit/standards_test.py::test_tests_and_template_use_only_variables_something_reads",
        ],
        ["tests/integration/guides_test.py", "tests/integration/hints_test.py"],
        [
            "tests/unit/browser_runtime_setup_test.py",
            "tests/unit/ci_supervised_test.py",
            "tests/unit/web_build_test.py",
        ],
        ["tests/integration/e2e_lane_partition_test.py", "tests/e2e", "-m", "integration"],
    ]
    assert all(command[-5:] == ["-n", "auto", "-x", "-q", "--session-timeout=120"] for command in commands)


@pytest.mark.parametrize("failed_group", [0, 1, 2, 3])
def test_early_ci_guard_propagates_failure_from_any_group(monkeypatch, failed_group):
    changed = [".github/workflows/ci.yml"]
    commands = scoped.early_guard_commands(changed)
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        assert kwargs == {"timeout": 180, "light": False}
        if command == commands[failed_group]:
            raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(scoped, "run_check", run)
    with pytest.raises(subprocess.CalledProcessError):
        scoped.run_early_guards(changed)
    assert calls == commands[: failed_group + 1]


@pytest.fixture
def local_scope_packet(monkeypatch, tmp_path):
    """Only disposable files are inspected; no desktop module is imported or collected."""
    own = "tests/unit/owned_test.py"
    hosted = "tests/unit/heads/desktop_installation_test.py"
    for name in (own, hosted):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# selection fixture only\n")
    monkeypatch.setattr(scoped, "ROOT", tmp_path)
    monkeypatch.setattr(scoped, "resolve_base", lambda _: "b" * 40)
    monkeypatch.setattr(scoped, "resolve_tree", lambda: "c" * 40)
    monkeypatch.setattr(scoped.subprocess, "check_output", lambda *_, **__: "")
    monkeypatch.setattr(scoped_related, "related_tests", lambda _: [own, hosted])
    packet = {
        "schema": 1,
        "base": "a" * 40,
        "head": "b" * 40,
        "tree": "c" * 40,
        "owning": [own, hosted + "::test_safe"],
        "hosted_only": [hosted + "::test_safe"],
    }
    path = tmp_path / "scope.json"

    def bind(value=packet, raw=None):
        data = raw if raw is not None else json.dumps(value).encode()
        path.write_bytes(data)
        monkeypatch.setenv("HZ_LOCAL_TEST_SCOPE", str(path))
        monkeypatch.setenv("HZ_LOCAL_TEST_SCOPE_SHA256", hashlib.sha256(data).hexdigest())

    bind()
    return packet, bind, own, hosted


def test_explicit_scope_keeps_all_local_owning_checks_and_only_declared_hosted_obligations(local_scope_packet):
    packet, _, own, _ = local_scope_packet
    assert scoped.local_python_scope([own], "a" * 40) == ([own], packet["hosted_only"])
    assert scoped.python_overrides([own], [own]) == [
        "WEB_TESTS=",
        "MANAGED_CHECK=",
        f"FAST_TYPES={scoped.TYPES}",
        "UNIT_STOP=",
        "STEPS_KEEP_GOING=1",
        f"UNIT_TARGETS={own}",
    ]


@pytest.mark.parametrize("field", ["base", "head", "tree", "schema"])
def test_explicit_scope_rejects_stale_source_and_boolean_schema(local_scope_packet, field):
    packet, bind, own, _ = local_scope_packet
    packet[field] = True if field == "schema" else "d" * 40
    bind()
    with pytest.raises(ValueError, match="exact base/head/tree"):
        scoped.local_python_scope([own], "a" * 40)


@pytest.mark.parametrize(
    "selector",
    [
        "",
        "--help",
        "tests/unit/../bad_test.py",
        "tests/unit/owned_test.py;id",
        "tests/unit/owned_test.py --timeout=0",
        "tests/e2e/owned_test.py",
        4,
    ],
)
def test_explicit_scope_rejects_options_commands_traversal_and_nonunit_selectors(local_scope_packet, selector):
    packet, bind, own, _ = local_scope_packet
    packet["owning"] = [selector]
    packet["hosted_only"] = []
    bind()
    with pytest.raises(ValueError, match="invalid selector"):
        scoped.local_python_scope([own], "a" * 40)


@pytest.mark.parametrize(
    "problem",
    [
        "duplicate",
        "empty",
        "too-many",
        "omitted-hosted",
        "false-hosted",
        "only-hosted",
        "foreign",
        "omitted-changed",
        "unknown-field",
    ],
)
def test_explicit_scope_rejects_incomplete_or_unbounded_owning_scope(local_scope_packet, problem):
    packet, bind, own, _ = local_scope_packet
    changed = [own]
    if problem == "duplicate":
        packet["owning"].append(own)
    elif problem == "empty":
        packet["owning"] = []
    elif problem == "too-many":
        packet["owning"] = [own] * 65
    elif problem == "omitted-hosted":
        packet["hosted_only"] = []
    elif problem == "false-hosted":
        packet["hosted_only"].append(own)
    elif problem == "only-hosted":
        packet["owning"] = packet["hosted_only"]
    elif problem == "foreign":
        packet["owning"].append("tests/unit/foreign_test.py")
    elif problem == "omitted-changed":
        changed.append("tests/unit/missing_test.py")
    elif problem == "unknown-field":
        packet["command"] = "anything"
    bind()
    with pytest.raises(ValueError, match="local scope"):
        scoped.local_python_scope(changed, "a" * 40)


@pytest.mark.parametrize(
    "problem",
    [
        "digest",
        "missing-path",
        "missing-digest",
        "oversize",
        "duplicate-json",
        "dirty",
        "missing-file",
        "symlink",
        "unmapped",
    ],
)
def test_explicit_scope_rejects_unreviewed_bytes_or_unsafe_checkout(local_scope_packet, monkeypatch, tmp_path, problem):
    _, bind, own, _ = local_scope_packet
    changed = [own]
    if problem == "digest":
        monkeypatch.setenv("HZ_LOCAL_TEST_SCOPE_SHA256", "0" * 64)
    elif problem == "missing-path":
        monkeypatch.delenv("HZ_LOCAL_TEST_SCOPE")
    elif problem == "missing-digest":
        monkeypatch.delenv("HZ_LOCAL_TEST_SCOPE_SHA256")
    elif problem == "oversize":
        bind(raw=b" " * (scoped.LOCAL_SCOPE_MAX + 1))
    elif problem == "duplicate-json":
        bind(raw=b'{"schema":1,"schema":1}')
    elif problem == "dirty":
        monkeypatch.setattr(scoped.subprocess, "check_output", lambda *_, **__: own)
    elif problem == "missing-file":
        (tmp_path / own).unlink()
    elif problem == "symlink":
        (tmp_path / own).unlink()
        (tmp_path / own).symlink_to(tmp_path / "scope.json")
    elif problem == "unmapped":
        monkeypatch.setattr(scoped_related, "related_tests", lambda _: None)
    with pytest.raises(ValueError, match="local scope"):
        scoped.local_python_scope(changed, "a" * 40)


def test_explicit_scope_is_opt_in_and_does_not_change_legacy_selection(monkeypatch):
    monkeypatch.delenv("HZ_LOCAL_TEST_SCOPE", raising=False)
    monkeypatch.delenv("HZ_LOCAL_TEST_SCOPE_SHA256", raising=False)
    assert scoped.local_python_scope(["scripts/scoped_checks.py"], "a" * 40) is None
    monkeypatch.setattr(scoped_related, "related_tests", lambda _: ["tests/unit/scoped_checks_test.py"])
    assert scoped.python_overrides(["scripts/scoped_checks.py"])[-1] == "UNIT_TARGETS=tests/unit/scoped_checks_test.py"


def test_readonly_preview_matches_actual_normal_hook_commands(local_scope_packet, monkeypatch, capsys):
    packet, _, own, _ = local_scope_packet
    # main resolves the base independently; the packet still binds HEAD separately.
    monkeypatch.setattr(scoped, "resolve_base", lambda ref: "b" * 40 if ref == "HEAD" else "a" * 40)
    monkeypatch.setattr(scoped, "changed_paths", lambda *_: [own])
    monkeypatch.setattr(sys, "argv", ["scoped_checks.py", "push", "--show-python-push-plan"])
    calls = []
    monkeypatch.setattr(
        scoped, "run_check", lambda command, **kwargs: calls.append(command) or subprocess.CompletedProcess(command, 0)
    )
    with pytest.raises(SystemExit) as preview:
        scoped.main()
    assert preview.value.code == 0
    assert calls == []
    plan = json.loads(capsys.readouterr().out)
    monkeypatch.setattr(sys, "argv", ["scoped_checks.py", "push"])
    with pytest.raises(SystemExit) as executed:
        scoped.main()
    assert executed.value.code == 0
    assert calls == [*plan["early_guards"], plan["check"]]
    assert plan["early_guards"] == scoped.early_guard_commands([own])
    assert plan["hosted_only"] == packet["hosted_only"]
    assert plan["check"] == [
        "make",
        "check-push",
        "WEB_TESTS=",
        "MANAGED_CHECK=",
        f"FAST_TYPES={scoped.TYPES}",
        "UNIT_STOP=",
        "STEPS_KEEP_GOING=1",
        f"UNIT_TARGETS={own}",
    ]


def test_explicit_local_python_scope_cannot_trim_web_checks(local_scope_packet):
    _, _, own, _ = local_scope_packet
    with pytest.raises(ValueError, match="only supported for the owning Python"):
        scoped.local_python_scope([own, "web/src/changed.ts"], "a" * 40)


@pytest.mark.parametrize("path", ["Makefile", "pyproject.toml", "web/src/app.tsx", "src/heinzel/x.py"])
def test_every_push_check_is_capped_at_related_tests_even_when_web_or_build_files_change(monkeypatch, path):
    """The push check never runs the whole unit suite and never stops at the first failure."""
    monkeypatch.setattr(sys, "argv", ["scoped_checks.py", "push"])
    monkeypatch.setattr(scoped, "resolve_base", lambda _: "a" * 40)
    monkeypatch.setattr(scoped, "changed_paths", lambda *_: [path])
    monkeypatch.setattr(scoped, "configured_mixed_plan", lambda *_, **__: False)
    monkeypatch.setattr(scoped, "run_scoped_push", lambda *_: None)
    calls = []

    def record(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(scoped, "run_check", record)
    with pytest.raises(SystemExit):
        scoped.main()
    [(command, kwargs)] = calls
    assert command[:2] == ["make", "check-push"]
    assert "WEB_TESTS=" in command
    assert "MANAGED_CHECK=" in command
    assert "UNIT_STOP=" in command
    assert "STEPS_KEEP_GOING=1" in command
    assert any(item.startswith("UNIT_TARGETS=tests/unit/") for item in command)
    assert kwargs["timeout"] == scoped.limit(scoped.PUSH_TIMEOUT)


@pytest.mark.parametrize(
    ("load", "runner", "seconds"), [(0.9, None, 300), (1.1, None, 900), (1.1, "true", 300)], ids=["calm", "busy", "CI"]
)
def test_a_busy_machine_gives_the_push_check_room_and_a_runner_never(monkeypatch, load, runner, seconds):
    """A green check was ended at its cap while other work held the CPUs, and the push was refused."""
    cpus = scoped.os.cpu_count() or 1
    monkeypatch.setattr(scoped.os, "getloadavg", lambda: (load * cpus, 0.0, 0.0))
    monkeypatch.delenv("CI", raising=False)
    if runner:
        monkeypatch.setenv("CI", runner)
    assert scoped.limit(scoped.PUSH_TIMEOUT) == seconds


def run_push(monkeypatch, changed):
    monkeypatch.setattr(sys, "argv", ["scoped_checks.py", "push"])
    monkeypatch.setattr(scoped, "resolve_base", lambda _: "a" * 40)
    monkeypatch.setattr(scoped, "changed_paths", lambda *_: changed)
    monkeypatch.setattr(scoped, "configured_mixed_plan", lambda *_, **__: False)
    monkeypatch.setattr(scoped, "run_scoped_push", lambda *_: None)
    calls = []
    monkeypatch.setattr(
        scoped, "run_check", lambda command, **kw: calls.append(command) or subprocess.CompletedProcess(command, 0)
    )
    with pytest.raises(SystemExit):
        scoped.main()
    return calls


@pytest.mark.parametrize(
    "changed",
    [[], ["uv.lock"], ["web/src/a.ts", "src/heinzel/x.py"], ["Makefile", "tests/unit/ship_test.py"], ["unknown.bin"]],
)
def test_push_unknown_mixed_or_empty_runs_only_the_hooks_own_test(monkeypatch, changed):
    [command] = run_push(monkeypatch, changed)
    assert command[:2] == ["make", "check-push"]
    assert command[-1] == "UNIT_TARGETS=tests/unit/scoped_checks_test.py"
    assert "check-fast" not in command


def test_push_runs_unit_tests_of_the_changed_context_only(monkeypatch):
    [command] = run_push(monkeypatch, ["tests/unit/ship_test.py"])
    assert command[-1] == "UNIT_TARGETS=tests/unit/ship_test.py"


def test_check_push_target_refuses_the_whole_suite_and_keeps_check_fast_for_humans():
    makefile = (REPO / "Makefile").read_text()
    assert "check-push: " in makefile
    assert "check-push needs UNIT_TARGETS" in makefile
    assert "WEB_TESTS= MANAGED_CHECK= UNIT_STOP=" in makefile
    assert "\ncheck-fast: " in "\n" + makefile


@pytest.mark.parametrize(
    "path",
    [
        "docs/README.md",
        "docs/overrides/home.html",
        "docs/assets/website/cover.webp",
        "docs/assets/website/album/berlin.webp",
        "docs/assets/website/album/ARTWORK.txt",
    ],
)
def test_owned_homepage_inputs_keep_existing_document_push_plan(path):
    assert scoped.scoped_steps([path]) == scoped.DOCS_STEPS


def test_every_push_check_also_runs_the_structure_ratchets_and_sm_check_lists_them():
    """The import graph relates no change to a whole-tree ratchet, so they failed only in CI."""
    dry = subprocess.run(
        ["make", "--no-print-directory", "-n", "check-push", "UNIT_TARGETS=tests/unit/ship_test.py"],
        cwd=REPO,
        env=scoped.hook_free_environment(),
        capture_output=True,
        text=True,
        check=True,
        timeout=process_hang(),
    ).stdout
    [unit] = [line for line in dry.splitlines() if "unit=uv run pytest " in line]
    listed = (REPO / "scripts/preflight_standards.txt").read_text().splitlines()
    patterns = [line for line in listed if line and not line.startswith("#")]
    assert all(list(REPO.glob(pattern)) for pattern in patterns)
    covered = {path.relative_to(REPO).as_posix() for pattern in patterns for path in REPO.glob(pattern)}
    assert {
        "tests/unit/settings_restart_test.py",
        "tests/unit/settings_ux_test.py",
        "tests/unit/local_http_test.py",
    } <= covered, "sm check must catch missing restart rows, invalid setting descriptions and test servers that use DNS"
    for name in ("file_size_test", "kernel/lazy_modules_test", "modules/deferred_render_test", "testing_test"):
        path = f"tests/unit/{name}.py"
        assert path in unit.split()
        assert path in covered
    ratchets = (REPO / "Makefile").read_text().split("PUSH_RATCHETS := ", 1)[1].split("\ncheck-push", 1)[0]
    for path in ratchets.replace("\\", " ").split():
        assert path in unit.split()
        assert path in covered
    assert "PUSH_RATCHETS" not in (REPO / "template/Makefile").read_text()


@pytest.mark.parametrize(
    ("platform", "actions", "skipped"), [("darwin", None, True), ("darwin", "true", False), ("linux", None, False)]
)
def test_the_desktop_installation_cases_never_run_on_a_local_mac(monkeypatch, platform, actions, skipped):
    """They can raise a macOS dialog on the screen; hosted CI keeps running every one of them."""
    monkeypatch.setattr(sys, "platform", platform)
    if actions is None:
        monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    else:
        monkeypatch.setenv("GITHUB_ACTIONS", actions)
    source = (REPO / "tests/unit/heads/desktop_installation_test.py").read_text()
    [marks] = [node for node in ast.parse(source).body if isinstance(node, ast.Assign) and _names(node, "pytestmark")]
    found = eval(  # noqa: S307 - the repository's own marker expression, without importing the desktop test module
        compile(ast.Expression(marks.value), "pytestmark", "eval"), {"os": os, "sys": sys, "pytest": pytest}
    )
    assert [mark.args[0] for mark in found if mark.name == "skipif"] == [skipped]


def test_sm_check_runs_every_test_that_only_reads_the_repository():
    """No import leads to such a test, so no selection names it: a change that broke one failed only in CI."""
    listed = (REPO / "scripts/preflight_standards.txt").read_text(encoding="utf-8").splitlines()
    covered = {path for line in listed if line and not line.startswith("#") for path in REPO.glob(line)}
    reads = re.compile(r"parents\[\d\]|\bROOT\b|\bREPO\b")
    product = re.compile(r"^\s*(?:from|import) heinzel\b", re.MULTILINE)
    costly = {  # left to CI: together a third of the seconds of all the others
        "tests/integration/e2e_diagnostics_test.py": "starts test sessions of its own",
        "tests/unit/sonar_gate_test.py": "waits for real seconds",
    }
    assert not {REPO / path for path in costly} & covered
    missing = []
    for level in ("unit", "integration"):
        for path in sorted((REPO / "tests" / level).rglob("*_test.py")):
            text = path.read_text(encoding="utf-8")
            if (
                path not in covered
                and path.relative_to(REPO).as_posix() not in costly
                and reads.search(text)
                and not product.search(text)
            ):
                missing.append(path.relative_to(REPO).as_posix())
    assert not missing, f"add to scripts/preflight_standards.txt, `sm check` runs those before a push: {missing}"


def _names(node, name):
    return any(isinstance(target, ast.Name) and target.id == name for target in node.targets)


def test_sm_check_and_the_push_hook_run_the_same_generated_file_checks():
    """`sm check` runs the early guards and the standards list: `make check-push` holds no other generated check."""
    recipe = (REPO / "Makefile").read_text(encoding="utf-8").split("\ncheck-fast:", 1)[1].split("\n\n", 1)[0]
    checks = [step for step in re.findall(r'"(&[^"]+ --check)"', recipe) if not step.startswith("&template=")]
    assert [step.lstrip("&") for step in checks] == [step.lstrip("&") for step in scoped.GENERATED_CHECKS]
    [guard] = scoped.generated_check_commands([".github/workflows/ci.yml"])
    assert guard[-len(scoped.GENERATED_CHECKS) :] == scoped.GENERATED_CHECKS
    assert guard in scoped.early_guard_commands([".github/workflows/ci.yml"])
    listed = (REPO / "scripts/preflight_standards.txt").read_text(encoding="utf-8").splitlines()
    [fallback] = [
        arg for arg in scoped.python_overrides([".github/workflows/ci.yml"]) if arg.startswith("UNIT_TARGETS=")
    ]
    assert fallback.removeprefix("UNIT_TARGETS=") in listed


@pytest.mark.parametrize("changed", [[], ["README.md"], ["web/src/app.tsx"], ["plugins/demo/x.py"]])
def test_the_generated_file_checks_stay_out_of_other_lanes(changed):
    assert not any("scripts/steps.py" in command for command in scoped.early_guard_commands(changed))


@pytest.fixture
def push_config(monkeypatch, tmp_path):
    """A clone whose git config names a push-check value, and an absolute `sm` on PATH."""
    sm = str(tmp_path / "sm")
    monkeypatch.setattr(scoped.shutil, "which", lambda name: sm if name == "sm" else None)
    monkeypatch.delenv(scoped.DELEGATED, raising=False)
    value = {"config": "sm"}
    monkeypatch.setattr(scoped, "configured_push_check", lambda: value["config"])
    return sm, value


def test_the_push_check_setting_is_read_from_git_config_without_the_hooks_git_variables(monkeypatch):
    seen = []

    def run(command, **kwargs):
        seen.append((command, kwargs["env"]))
        return subprocess.CompletedProcess(command, 0, " sm\n", "")

    monkeypatch.setattr(scoped.subprocess, "run", run)
    monkeypatch.setenv("GIT_DIR", "/elsewhere")
    assert _real_configured_push_check() == "sm"
    ((command, env),) = seen
    assert command == ["git", "config", "--get", "hz.pushCheck"]
    assert "GIT_DIR" not in env
    unset = subprocess.CompletedProcess(["git"], 1, None, "")
    monkeypatch.setattr(scoped.subprocess, "run", lambda *_, **__: unset)
    assert _real_configured_push_check() == ""


def push_args(*extra: str):
    return scoped.argparse.Namespace(
        mode="push",
        base="origin/main",
        show_python_push_plan="--show-python-push-plan" in extra,
        show_mixed_push_plan=False,
    )


def test_the_push_check_is_handed_to_sm_once_when_the_clone_opts_in(push_config, monkeypatch):
    sm, _ = push_config
    sha = "a" * 40
    monkeypatch.setattr(scoped, "resolve_base", lambda base: sha)
    parser = scoped.argparse.ArgumentParser()
    assert scoped.delegated_push(parser, push_args()) == [sm, "check", "--push-hook", "--base", sha]


def test_the_handed_over_base_must_be_a_real_revision(push_config, monkeypatch):
    def refuse(base):
        raise ValueError(base)

    monkeypatch.setattr(scoped, "resolve_base", refuse)
    with pytest.raises(SystemExit):
        scoped.delegated_push(scoped.argparse.ArgumentParser(), push_args())


@pytest.mark.parametrize("config", ["", "local"])
def test_without_the_opt_in_the_push_check_runs_here(push_config, config):
    _, value = push_config
    value["config"] = config
    assert scoped.delegated_push(scoped.argparse.ArgumentParser(), push_args()) is None


def test_the_handed_over_run_previews_and_reviewed_scopes_never_hand_over_again(push_config, monkeypatch):
    parser = scoped.argparse.ArgumentParser()
    assert scoped.delegated_push(parser, push_args("--show-python-push-plan")) is None
    other = push_args()
    other.mode = "fast"
    assert scoped.delegated_push(parser, other) is None
    monkeypatch.setenv("HZ_LOCAL_TEST_SCOPE", "packet.json")
    assert scoped.delegated_push(parser, push_args()) is None
    monkeypatch.delenv("HZ_LOCAL_TEST_SCOPE")
    monkeypatch.setenv(scoped.DELEGATED, "1")
    assert scoped.delegated_push(parser, push_args()) is None


def test_an_unknown_push_check_value_is_a_usage_error(push_config):
    _, value = push_config
    value["config"] = "elsewhere"
    with pytest.raises(SystemExit) as stopped:
        scoped.delegated_push(scoped.argparse.ArgumentParser(), push_args())
    assert stopped.value.code == 2


def test_without_sm_on_path_the_opted_in_push_check_runs_here_and_says_so(push_config, monkeypatch, capsys):
    monkeypatch.setattr(scoped.shutil, "which", lambda _: None)
    assert scoped.delegated_push(scoped.argparse.ArgumentParser(), push_args()) is None
    assert "runs here" in capsys.readouterr().err


def test_main_exits_with_the_handed_over_runs_code_and_marks_it_delegated(push_config, monkeypatch):
    sm, _ = push_config
    calls = []
    configured = scoped.subprocess.run

    def run(command, **kwargs):
        if command[0] == sm:
            calls.append((command, kwargs["env"]))
            assert (
                kwargs["timeout"]
                == scoped.GATE_MAX_WAIT + scoped.BUSY_ROOM * scoped.PUSH_TIMEOUT + scoped.HANDOVER_SETUP
            )
            return subprocess.CompletedProcess(command, 7)
        return configured(command, **kwargs)

    monkeypatch.setattr(scoped.subprocess, "run", run)
    monkeypatch.setattr(scoped, "resolve_base", lambda base: "b" * 40)
    monkeypatch.setattr(sys, "argv", ["scoped_checks.py", "push"])
    with pytest.raises(SystemExit) as stopped:
        scoped.main()
    assert stopped.value.code == 7
    ((command, env),) = calls
    assert command == [sm, "check", "--push-hook", "--base", "b" * 40]
    assert env[scoped.DELEGATED] == "1"
