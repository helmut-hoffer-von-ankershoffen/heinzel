"""A pull request's focused selection narrows only what it can prove and answers the full run otherwise."""

import importlib.util
import subprocess
from pathlib import Path

import pytest
import yaml

from heinzel.testing import scaled

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("ci_focus", ROOT / "scripts" / "ci_focus.py")
assert spec
assert spec.loader
ci_focus = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci_focus)

pytestmark = [pytest.mark.unit, pytest.mark.timeout(120)]  # the import graph parses the whole tree


def select(monkeypatch, changed):
    monkeypatch.setattr(ci_focus, "changed_paths", lambda _root, _base: changed)
    return ci_focus.selection(ROOT, "HEAD^1")


@pytest.mark.parametrize(
    "path",
    [
        ".github/workflows/ci.yml",
        "Makefile",
        "pyproject.toml",
        "uv.lock",
        "scripts/affected.py",
        "src/heinzel/kernel/__init__.py",
        "tests/conftest.py",
        "web/package.json",
        "something/nobody/knows.bin",
    ],
)
def test_shared_build_dependency_and_unknown_paths_run_everything(monkeypatch, path):
    with pytest.raises(LookupError):
        select(monkeypatch, [path])


@pytest.mark.parametrize("changed", [None, [], [f"docs/{i}.md" for i in range(ci_focus.MAX_FILES)]])
def test_deletions_renames_empty_and_large_changes_run_everything(monkeypatch, changed):
    with pytest.raises(LookupError):
        select(monkeypatch, changed)


def test_a_web_change_runs_the_browser_lanes_and_the_repository_guards(monkeypatch):
    tests, lanes, _ = select(monkeypatch, ["web/src/layout/SearchPalette.tsx"])
    assert set(ci_focus.GUARDS) <= set(tests)
    assert {"web-1", "web-2", "web-3", "web-4", "web-5", "web-6", "web-7", "web-8", "web-9"} <= set(lanes)
    assert "cli" not in lanes


def test_a_module_change_runs_its_own_tests(monkeypatch):
    tests, _, _ = select(monkeypatch, ["src/heinzel/modules/system/notify/_store.py"])
    assert "tests/unit/modules/notify_service_test.py" in tests


def test_a_changed_test_file_runs_the_tests_that_import_it(monkeypatch):
    shared = "tests/unit/modules/user_chat_test.py"  # other tests take its fake_claude fixture
    tests, _, _ = select(monkeypatch, [shared])
    assert {shared, "tests/unit/modules/dummy_model_test.py", "tests/unit/modules/reply_stream_test.py"} <= set(tests)


def test_a_changed_test_runs_the_rules_over_test_files(monkeypatch):
    tests, _, _ = select(monkeypatch, ["tests/unit/modules/notify_service_test.py"])
    assert {f"tests/unit/{name}_test.py" for name in ("deadline_lint", "real_system", "testing")} <= set(tests)


def test_the_compared_base_never_comes_from_the_command_line(monkeypatch):
    seen = []
    monkeypatch.setattr(ci_focus, "select", lambda base: seen.append(base) or 0)
    monkeypatch.setattr("sys.argv", ["ci_focus.py", "select"])
    assert ci_focus.main() == 0
    assert seen == ["HEAD^1"]
    monkeypatch.setattr("sys.argv", ["ci_focus.py", "select", "--base", "other"])
    with pytest.raises(SystemExit):
        ci_focus.main()


def test_a_changed_e2e_test_runs_the_rule_over_e2e_files(monkeypatch):
    tests, _, _ = select(monkeypatch, ["tests/e2e/docs_test.py"])
    assert "tests/unit/modules/claude_switch_test.py" in tests


def test_an_error_is_the_full_run(monkeypatch, tmp_path):
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setattr(ci_focus, "selection", lambda *_: 1 / 0)
    assert ci_focus.select("HEAD^1") == 0
    assert output.read_text() == ("affected=false\naffected_tests=\naffected_lanes=\nmac_affected=false\nmac_tests=\n")


def test_a_deletion_is_read_from_git(tmp_path):
    def git(*args):
        identity = ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.com", "-c", "core.hooksPath=/dev/null"]
        subprocess.run(["git", *identity, *args], cwd=tmp_path, check=True, timeout=scaled(30), capture_output=True)

    git("init", "--quiet")
    (tmp_path / "kept.py").write_text("a = 1\n")
    (tmp_path / "gone.py").write_text("b = 1\n")
    git("add", ".")
    git("commit", "--quiet", "-m", "chore: init")
    (tmp_path / "kept.py").write_text("a = 2\n")
    git("commit", "--quiet", "-am", "fix: edit")
    assert ci_focus.changed_paths(tmp_path, "HEAD^1") == ["kept.py"]
    git("rm", "--quiet", "gone.py")
    git("commit", "--quiet", "-m", "fix: remove")
    assert ci_focus.changed_paths(tmp_path, "HEAD^1") is None


def test_only_the_changed_executable_lines_are_judged():
    diff = "+++ b/src/heinzel/a.py\n@@ -1 +1,3 @@\n@@ -9,2 +11,0 @@\n+++ b/src/heinzel/b.py\n@@ -0,0 +5 @@\n"
    changed = ci_focus.added_lines(diff)
    assert changed == {"src/heinzel/a.py": {1, 2, 3}, "src/heinzel/b.py": {5}}
    measured = {"src/heinzel/a.py": ([1, 2, 9], [2, 9]), "src/heinzel/b.py": ([5], [])}
    percent, rows = ci_focus.judge(changed, measured.__getitem__)
    assert round(percent, 2) == 66.67
    assert rows == ["src/heinzel/a.py: changed lines not run: 2"]
    assert ci_focus.judge({}, measured.__getitem__) == (100.0, [])


def test_only_a_pull_request_can_be_focused_and_the_full_run_is_the_default():
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]
    [step] = [s for s in jobs["changes"]["steps"] if s.get("id") == "affected"]
    for guard in ("github.event_name == 'pull_request'", "full_release != 'true'", "full_matrix != 'true'"):
        assert guard in step["if"]
    assert "release/" in step["if"]
    assert "integrate/" in step["if"]
    # Every step a focused run drops is dropped only on the literal `true`: no output, a skipped or a failed
    # selection keep it.
    for job, run in (("coverage-tests", "make test-cover"), ("coverage", "make coverage-combine")):
        [suite] = [s for s in jobs[job]["steps"] if s.get("run") == run]
        assert suite["if"] == "needs.changes.outputs.affected != 'true'"
    assert jobs["e2e"]["env"]["SELECTED"].startswith("${{ needs.changes.outputs.affected != 'true' || ")


def mac_select(monkeypatch, changed):
    monkeypatch.setattr(ci_focus, "changed_paths", lambda _root, _base: changed)
    return ci_focus.selection(ROOT, "HEAD^1", mac=True)[0]


@pytest.mark.parametrize(
    "path",
    [
        "apple/App/IntegratedBrowser.swift",
        "desktop/src/main.js",
        "desktop/package-lock.json",
        "uv.lock",
        "scripts/focused_gate.py.lock",
        "pyproject.toml",
        "Makefile",
        ".github/workflows/ci.yml",
        ".github/actions/setup-uv/action.yml",
        "src/_heinzel_launcher.py",
        "src/heinzel/_lifecycle_control.py",
        "src/heinzel/services/install/_release.py",
        "src/heinzel/modules/system/updater/_schedule.py",
        "src/heinzel/modules/system/daemon/_handover_files.py",
        "src/heinzel/heads/daemon/__init__.py",
        "src/heinzel/heads/_desktop_release.py",
        "tests/unit/runtime/updater/system_update_test.py",
        "tests/conftest.py",
        "something/nobody/knows.bin",
        "src/heinzel/does_not_exist_yet.py",
        "tests/unit/ci_focus_test.py",  # names subprocess, branches on no platform
    ],
)
def test_installer_updater_daemon_apps_build_lock_and_unknown_paths_are_mac_relevant(path):
    assert ci_focus.mac_relevant(ROOT, [path]) == [path]


@pytest.mark.parametrize(
    "path",
    ["docs/guide/start.md", "web/src/App.tsx", "web/e2e/mobile-responsive.mjs", "src/heinzel/modules/ai/__init__.py"],
)
def test_clearly_platform_neutral_paths_are_not_mac_relevant(path):
    assert ci_focus.mac_relevant(ROOT, [path]) == []


def test_a_change_of_only_neutral_paths_runs_no_mac_python_test(monkeypatch):
    assert mac_select(monkeypatch, ["web/src/layout/SearchPalette.tsx", "docs/guide/start.md"]) == []


def test_the_mac_runs_the_tests_of_only_its_relevant_paths_and_no_repository_guard(monkeypatch):
    neutral, mac = "web/src/layout/SearchPalette.tsx", "src/heinzel/modules/system/notify/_store.py"
    linux, _, _ = select(monkeypatch, [neutral, mac])
    tests = mac_select(monkeypatch, [neutral, mac])
    assert "tests/unit/modules/notify_service_test.py" in tests
    assert set(tests) < set(linux)
    assert not set(ci_focus.GUARDS) & set(tests)


@pytest.mark.parametrize(
    "path", [".github/workflows/ci.yml", "uv.lock", "pyproject.toml", "something/nobody/knows.bin"]
)
def test_shared_build_lock_and_unknown_paths_run_the_full_mac_suite(monkeypatch, path):
    with pytest.raises(LookupError):
        mac_select(monkeypatch, ["web/src/App.tsx", path])


@pytest.mark.parametrize("changed", [None, [], [f"docs/{i}.md" for i in range(ci_focus.MAX_FILES)]])
def test_deletions_renames_empty_and_large_changes_run_the_full_mac_suite(monkeypatch, changed):
    with pytest.raises(LookupError):
        mac_select(monkeypatch, changed)


def test_the_mac_selection_is_published_next_to_the_linux_one(monkeypatch, tmp_path):
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    picks = {False: (["tests/unit/a_test.py"], ["cli"], "1"), True: ([], [], "none")}
    monkeypatch.setattr(ci_focus, "selection", lambda _root, _base, *, mac=False: picks[mac])
    assert ci_focus.select("HEAD^1") == 0
    assert output.read_text() == (
        'affected=true\naffected_tests=tests/unit/a_test.py\naffected_lanes=["cli"]\nsplit_coverage=false\nmac_affected=true\nmac_tests=\n'
    )


@pytest.mark.parametrize("narrowed", [True, False])
def test_the_log_says_that_the_mac_run_is_focused_as_the_merge_gate_reads_it(monkeypatch, capsys, narrowed):
    """The gate derives a run's jobs from this line: a focused Mac run has no `macos-units`, a full one prints none."""

    def pick(_root, _base, *, mac=False):
        if mac and not narrowed:
            raise LookupError
        return [], [], "none"

    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setattr(ci_focus, "selection", pick)
    assert ci_focus.select("HEAD^1") == 0
    assert ("selector-output: mac_affected=true" in capsys.readouterr().out.splitlines()) is narrowed


def test_the_mac_suite_is_narrowed_only_on_the_literal_true():
    """Main, the nightly, candidates and integration PRs never run the selector: no output is the full Mac suite."""
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]
    assert jobs["changes"]["outputs"]["mac_affected"] == "${{ steps.affected.outputs.mac_affected }}"
    steps = {s.get("name"): s for s in jobs["macos-tests"]["steps"]}
    whole = steps["Integration tests, sessions 1, 3, 5 and 7 (4 workers, stop at the first failure)"]
    assert whole["if"].endswith("needs.changes.outputs.mac_affected != 'true' }}")
    for name in ("macos-units", "macos-units-second"):  # the unit tests, 2 and 4
        assert "&& needs.changes.outputs.mac_affected != 'true')" in jobs[name]["if"]
    focused = steps["Selected unit and integration tests (focused pull request run)"]
    assert focused["if"].endswith("needs.changes.outputs.mac_affected == 'true' }}")
    assert focused["env"]["AFFECTED_TESTS"] == "${{ needs.changes.outputs.mac_tests }}"


def test_a_changed_repository_guard_still_runs_on_the_mac(monkeypatch):
    guard = "tests/unit/real_system_test.py"
    monkeypatch.setattr(ci_focus, "mac_relevant", lambda _root, changed: changed)
    assert guard in mac_select(monkeypatch, [guard])


def test_mac_relevant_paths_that_select_no_test_run_the_full_mac_suite():
    with pytest.raises(LookupError):
        ci_focus.verify(ROOT, set(), ["src/heinzel/heads/_desktop_archive.py"], mac=True)
    ci_focus.verify(ROOT, set(), ["web/src/App.tsx"], mac=False)  # Linux: an empty selection is judged elsewhere


@pytest.mark.parametrize(("count", "split"), [(349, "false"), (350, "true"), (415, "true")])
def test_linux_selection_routes_large_measured_runs(monkeypatch, tmp_path, count, split):
    output = tmp_path / "output"
    picks = [f"tests/unit/{n}_test.py" for n in range(count)]
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setattr(ci_focus, "selection", lambda _root, _base, *, mac=False: (picks, [], "selected"))
    ci_focus.select("HEAD^1")
    assert f"split_coverage={split}" in output.read_text().splitlines()


def test_four_parts_run_the_exact_selected_files_once_and_combine_their_arcs(tmp_path, monkeypatch):
    from coverage import CoverageData

    picks = [f"tests/unit/file_{n:03}_test.py" for n in range(415)]
    monkeypatch.setattr(ci_focus, "ROOT", tmp_path)
    monkeypatch.setenv("AFFECTED_TESTS", " ".join(picks))
    calls = []

    def measure(tests):
        calls.append(tests)
        data = CoverageData(basename=str(tmp_path / ".coverage"))
        data.add_arcs({"src/heinzel/a.py": [(len(calls), len(calls) + 1)]})
        data.write()
        return 0

    monkeypatch.setattr(ci_focus, "run_tests", measure)
    parts = tmp_path / "focused-parts"
    parts.mkdir()
    for part in ("unit-1", "unit-2", "integration-1", "integration-2"):
        monkeypatch.setenv("COVERAGE_PART", part)
        assert ci_focus.test_part() == 0
        (tmp_path / "focused-part").rename(parts / f"coverage-data-{part}")
    assert sorted(test for call in calls for test in call) == picks
    assert [len(call) for call in calls] == [104, 104, 104, 103]
    ci_focus.combine_parts()
    data = CoverageData(basename=str(tmp_path / ".coverage"))
    data.read()
    assert set(data.arcs("src/heinzel/a.py")) == {(1, 2), (2, 3), (3, 4), (4, 5)}

    # Even a change outside this part's own slice invalidates the combined measurement.
    monkeypatch.setenv("AFFECTED_TESTS", " ".join([*picks[:-1], "tests/unit/new_test.py"]))
    with pytest.raises(ValueError, match="selection"):
        ci_focus.combine_parts()
    monkeypatch.setenv("AFFECTED_TESTS", " ".join(picks))
    artifact = parts / "coverage-data-integration-2"
    (artifact / ".coverage").unlink()
    with pytest.raises(ValueError, match="missing coverage data for integration-2"):
        ci_focus.combine_parts()
    (artifact / ".coverage").touch()
    with pytest.raises(ValueError, match="missing branch coverage"):
        ci_focus.combine_parts()
    (artifact / "selection.json").unlink()
    with pytest.raises(FileNotFoundError):
        ci_focus.combine_parts()


def test_a_failed_part_cannot_publish_passing_coverage(monkeypatch, tmp_path):
    monkeypatch.setattr(ci_focus, "ROOT", tmp_path)
    monkeypatch.setenv("AFFECTED_TESTS", " ".join(f"tests/unit/{n}_test.py" for n in range(350)))
    monkeypatch.setenv("COVERAGE_PART", "unit-1")
    monkeypatch.setattr(ci_focus, "run_tests", lambda tests: 7)
    assert ci_focus.test_part() == 7
    assert not (tmp_path / "focused-part").exists()


def test_heavy_linux_integration_files_reach_different_parts(monkeypatch, tmp_path):
    picks = [f"tests/integration/file_{n:03}_test.py" for n in range(350)]
    heavy = picks[:16:4]
    table = tmp_path / "tests/integration/lane_costs.toml"
    table.parent.mkdir(parents=True)
    table.write_text(
        "[linux]\n" + "".join(f'"{p.removeprefix("tests/")}" = {100 if p in heavy else 1}\n' for p in picks)
    )
    monkeypatch.setattr(ci_focus, "ROOT", tmp_path)
    monkeypatch.setenv("AFFECTED_TESTS", " ".join(picks))
    for part in ci_focus.COVERAGE_PARTS:
        files = ci_focus.part_selection(part)["files"]
        assert len(set(files) & set(heavy)) == 1


@pytest.mark.parametrize(
    ("affected", "split", "result", "expected"),
    [
        ("", "", "success", (False, False, False, True)),
        ("true", "false", "success", (False, True, True, False)),
        ("true", "true", "success", (True, False, True, True)),
        ("true", "true", "failure", (True, False, False, True)),
        ("true", "true", "skipped", (True, False, False, True)),
        ("true", "true", "cancelled", (True, False, False, True)),
    ],
)
def test_focused_workflow_runs_once_and_requires_all_split_parts(monkeypatch, affected, split, result, expected):
    monkeypatch.syspath_prepend(str(ROOT))
    from scripts.main_schedule_policy import expression

    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]
    assert jobs["changes"]["outputs"]["split_coverage"] == "${{ steps.affected.outputs.split_coverage }}"
    parts, verdict = jobs["coverage-tests"], jobs["coverage"]
    context = {
        "needs.changes.outputs.affected": affected,
        "needs.changes.outputs.split_coverage": split,
        "needs.coverage-tests.result": result,
    }

    def active(job, name):
        step = next(s for s in job["steps"] if s.get("name") == name)
        return expression(step["if"], context)

    workers, direct, judge, require_parts = expected
    assert active(parts, "Unit and integration tests selected for this coverage part") is workers
    assert active(parts, "Upload this part's coverage data") is require_parts
    assert active(verdict, "Run the tests this pull request selects, under coverage") is direct
    assert active(verdict, "Download the focused coverage parts with their selections") is workers
    assert active(verdict, "Judge the coverage of the changed source lines") is judge
    assert active(verdict, "Require every measured part to have passed") is require_parts


@pytest.mark.parametrize("split", ["true", "false"])
def test_split_data_is_combined_before_the_same_changed_line_judge(monkeypatch, split):
    monkeypatch.setenv("SPLIT_COVERAGE", split)
    monkeypatch.setattr("sys.argv", ["ci_focus.py", "coverage"])
    calls = []
    monkeypatch.setattr(ci_focus, "combine_parts", lambda: calls.append("combined"))
    monkeypatch.setattr(ci_focus, "coverage_of_change", lambda base: calls.append(base) or 1)
    assert ci_focus.main() == 1
    assert calls == (["combined", "HEAD^1"] if split == "true" else ["HEAD^1"])
