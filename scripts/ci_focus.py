#!/usr/bin/env python3
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Focused test selection for an ordinary pull request's CI run (scripts/affected.py plus safety nets).

  ci_focus.py select                 write affected, affected_tests and affected_lanes to $GITHUB_OUTPUT
  uv run --no-sync python scripts/ci_focus.py test      run the selected tests under coverage
  ci_focus.py test-part                                measure one slice of a large selection
  uv run --no-sync python scripts/ci_focus.py coverage  judge the coverage of the changed source lines

`select` is fail-safe: it answers the full run for a deleted or renamed path, a large change, any path that
affected.py calls shared or does not know (CI, build, dependency, kernel, scripts, fixtures), a file the import graph
cannot parse, and any error. Main, the nightly, release candidates and integration pull requests never call it.
The Mac unit and integration cells get their own selection (`mac_affected`, `mac_tests`): the tests of only the changed
paths that can behave differently on a Mac (`mac_relevant`), even when Linux runs everything; the same doubts answer
the full Mac suite.
The whole-project coverage floor is judged on those full runs; a focused run requires THRESHOLD percent of the
source lines it changes to be run by the selected tests.
"""

from __future__ import annotations

import argparse
import ast
import functools
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
BASE = "HEAD^1"  # the base of the test merge a pull request run checks out; never read from the command line
THRESHOLD = 90
COVERAGE_PARTS = ("unit-1", "unit-2", "integration-1", "integration-2")
SPLIT_COVERAGE_FILES = 350
MAX_FILES = 200
MAX_REPORTED = 12
ALL_LANES = ["cli", "supervised", "web-1", "web-2", "web-3", "web-4", "web-5", "web-6", "web-7", "web-8", "web-9"]
# Repository-wide rules: they read the tree, not an import of the changed file, so the graph cannot find them.
GUARDS = (
    "tests/unit/standards_test.py",
    "tests/unit/repository_test.py",
    "tests/unit/contexts_test.py",
    "tests/unit/deadline_lint_test.py",  # these three judge the test files themselves
    "tests/unit/real_system_test.py",
    "tests/unit/testing_test.py",
    "tests/unit/modules/claude_switch_test.py",  # judges every E2E test file
)
TREE_SCAN = re.compile(r"\.r?glob\(")
SOURCE_DIRS = re.compile(r"[\"'](?:src|web|apple|desktop|heinzel)[\"'/]")
MODULE = re.compile(r"src/heinzel/modules/[^/]+/([^/]+)/")
HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")


def git(root: Path, *args: str) -> str:
    """One git command in the checkout; a failure raises."""
    command = ["git", "-C", str(root), "-c", "core.quotepath=off", *args]
    return subprocess.run(command, capture_output=True, text=True, check=True, timeout=120).stdout  # noqa: S603


def changed_paths(root: Path, base: str) -> list[str] | None:
    """The added and modified paths against BASE, or None when the change also deletes, renames or retypes one."""
    diff = git(root, "diff", "--name-status", "--no-renames", base, "HEAD")
    rows = [line.split("\t", 1) for line in diff.splitlines()]
    if any(status not in {"A", "M"} for status, _ in rows):
        return None
    return sorted(path for _, path in rows)


def extra_tests(graph_files: list[str], root: Path, changed: list[str]) -> set[str]:
    """Tests no import leads to: repository guards, tree scans, and tests that name a changed file or module."""
    tests = [f for f in graph_files if re.fullmatch(r"tests/(?:unit|integration)/.*_test\.py", f)]
    named = {path for path in changed if not path.startswith("tests/")}
    named |= {Path(path).name for path in named if not path.endswith(".py")}
    modules = {match[1] for path in changed if (match := MODULE.match(path))}
    found = {guard for guard in GUARDS if (root / guard).is_file()}
    for test in tests:
        stem = Path(test).stem
        if any(stem.startswith(f"{module}_") or f"_{module}_" in stem for module in modules):
            found.add(test)
            continue
        text = (root / test).read_text(encoding="utf-8", errors="replace")
        if any(name in text for name in named) or (TREE_SCAN.search(text) and SOURCE_DIRS.search(text)):
            found.add(test)
    return found


def _scripts(root: Path) -> None:
    """Make the checkout's own scripts importable (affected.py, contexts.py)."""
    if str(root / "scripts") not in sys.path:
        sys.path.insert(0, str(root / "scripts"))


def mac_relevant(root: Path, changed: list[str]) -> list[str]:
    """The changed paths that can behave differently on a Mac. Fail safe: a path not clearly neutral is relevant.

    Relevant are the paths of `[select] mac_python_paths`, `macos_paths` and `apple_paths` (installer, updater,
    daemon and launchd, lifecycle, launcher, the Apple and desktop apps, build, CI and lock files), the source and the
    tests of a context in `[select] mac_python`, and every path that is not clearly platform neutral (contexts.py
    `platform_neutral`: unknown, new and removed paths, and Python that names subprocess, signals, sockets, os.kill,
    home or temp paths and the like).
    """
    _scripts(root)
    import contexts  # noqa: PLC0415 - reads the checkout it selects for

    config = contexts.load(root)
    select = config["select"]
    names = select["mac_python"]
    tests = [glob for name in names for glob in config["context"][name].get("tests", [])]
    paths = select["mac_python_paths"] + select["macos_paths"] + select["apple_paths"] + tests
    return [
        path
        for path in changed
        if contexts.matches(path, paths)
        or any(name in names for name in contexts.owners(config, [path])[path])
        or not contexts.platform_neutral(config, path, root)
        or names_platform(root, path, contexts.PLATFORM)
    ]


def names_platform(root: Path, path: str, pattern: re.Pattern[str]) -> bool:
    """Whether a changed test file names something platform-bound (subprocess, signals, sockets, temp paths ...).

    `platform_neutral` judges a test only by a platform branch, which is right for the macOS-specific job; a test that
    starts a process or opens a socket can still fail only on a Mac, so the Mac cells run it.
    """
    file = root / path
    if not path.startswith("tests/") or not path.endswith(".py") or not file.is_file():
        return False
    return bool(pattern.search(file.read_text(encoding="utf-8", errors="replace")))


def checked_changes(root: Path, base: str) -> list[str]:
    """The changed paths a focused run can handle.

    Raises:
        LookupError: An empty, large, deleting or renaming change.
    """
    changed = changed_paths(root, base)
    if not changed or len(changed) >= MAX_FILES:
        msg = "an empty, large, deleting or renaming change"
        raise LookupError(msg)
    return changed


def verify(root: Path, tests: set[str], changed: list[str], *, mac: bool) -> None:
    """Refuse a selection that cannot be run as it stands.

    Raises:
        LookupError: A selected test is absent, or Mac-relevant paths select no test (the full Mac suite then).
    """
    if mac and not tests:
        msg = f"Mac-relevant paths select no test file: {changed[:3]}"
        raise LookupError(msg)
    missing = [t for t in tests if not (root / t).exists()]
    if missing:
        msg = f"selected tests are absent: {missing[:3]}"
        raise LookupError(msg)


@functools.cache
def parse_all(root: Path, files: tuple[str, ...]) -> None:
    """Refuse a tree with a file the import graph cannot parse: it reads one as importing nothing.

    Once per process, as the graph itself: this is half the cost of a selection, and CI selects twice.
    """
    for file in files:
        ast.parse((root / file).read_bytes(), file)


def selection(root: Path, base: str, *, mac: bool = False) -> tuple[list[str], list[str], str]:
    """(pytest files, E2E lanes, reason); with `mac`, the tests of only the Mac-relevant changed paths.

    Raises:
        LookupError: Only the full run is safe; the message says why.
    """
    changed = checked_changes(root, base)
    if mac and not (changed := mac_relevant(root, changed)):
        return [], [], "no changed path can behave differently on a Mac"
    _scripts(root)
    import affected  # noqa: PLC0415 - reads the checkout it selects for

    repo = affected.Repo(root)
    graph = repo.related.graph()
    parse_all(root, tuple(graph.files))
    # The Apple sources reach no Linux job; the Mac selectors (contexts.toml) still see them.
    relevant = [p for p in changed if not p.startswith("apple/")] or changed
    result = affected.classify(repo, relevant)
    if result["full"]:
        msg = "; ".join(r for r in result["reasons"] if "full set" in r)[:300] or "affected.py selects the full set"
        raise LookupError(msg)
    tests = {t for t in result["pytest"] if t != "ALL"} | extra_tests(graph.files, root, changed)
    if mac:  # the repository guards read the tree, which is the same on every platform; Linux runs them
        tests -= set(GUARDS) - set(changed)
    lanes = set(result["e2e_lanes"])
    # A test or helper is also imported by other tests: run every test file that reaches a changed file.
    for test in graph.dependents({p for p in changed if p in graph.files}):
        if not test.startswith("tests/") or not test.endswith("_test.py"):
            continue
        if not test.startswith("tests/e2e/"):
            tests.add(test)
        else:
            lanes.update(repo.lanes_of(test))
    verify(root, tests, changed, mac=mac)
    return sorted(tests), [lane for lane in ALL_LANES if lane in lanes], f"{len(changed)} changed file(s)"


def select(base: str) -> int:
    """Publish the selection and the Mac selection; every doubt is the full run."""
    try:
        tests, lanes, reason = selection(ROOT, base)
        outputs = {"affected": "true", "affected_tests": " ".join(tests), "affected_lanes": json.dumps(lanes)}
        outputs["split_coverage"] = str(len(tests) >= SPLIT_COVERAGE_FILES).lower()
        print(f"focused run for {reason}: {len(tests)} test file(s), E2E lanes {lanes or 'none'}")
        print("\n".join(tests))
    except Exception as error:  # noqa: BLE001 - whatever went wrong, the answer is the full run
        outputs = {"affected": "false", "affected_tests": "", "affected_lanes": ""}
        print(f"full run: {type(error).__name__}: {error}")
    try:
        tests, _, reason = selection(ROOT, base, mac=True)
        outputs |= {"mac_affected": "true", "mac_tests": " ".join(tests)}
        print("selector-output: mac_affected=true")  # the merge gate's evidence; a full Mac run prints none
        print(f"focused Mac run ({reason}): {len(tests)} test file(s)")
        print("\n".join(tests))
    except Exception as error:  # noqa: BLE001 - whatever went wrong, the answer is the full Mac suite
        outputs |= {"mac_affected": "false", "mac_tests": ""}
        print(f"full Mac run: {type(error).__name__}: {error}")
    if path := os.environ.get("GITHUB_OUTPUT"):
        with Path(path).open("a", encoding="utf-8") as output:
            output.write("".join(f"{key}={value}\n" for key, value in outputs.items()))
    return 0


def run_tests(tests: list[str]) -> int:
    """Run the selected tests under coverage and combine the workers' data."""
    if not tests:
        print("no selected tests")
        return 1
    workers = min(6, max(2, os.cpu_count() or 2))
    subprocess.run(["coverage", "erase"], check=True, cwd=ROOT, timeout=120)  # noqa: S607
    marker = "(unit or integration) and not perf"
    command = ["coverage", "run", "-m", "pytest", "-m", marker, "-n", str(workers), "--maxfail=25", "-q"]
    status = subprocess.run(  # noqa: S603 - the selected test files of this checkout
        [*command, "--session-timeout=1200", "--durations=20", *tests], check=False, cwd=ROOT, timeout=1320
    )
    subprocess.run(["coverage", "combine", "--quiet"], check=True, cwd=ROOT, timeout=300)  # noqa: S607
    return status.returncode


def part_selection(part: str) -> dict[str, list[str]]:
    """Bind this part's pytest arguments to the complete, ordered Linux selection.

    Raises:
        ValueError: The plan is too small to split, repeats a file, or names an unknown part.
    """
    from tests import integration_lanes  # noqa: PLC0415 - only split runs need the lane cost tables

    tests = os.environ["AFFECTED_TESTS"].split()
    if len(tests) < SPLIT_COVERAGE_FILES or len(set(tests)) != len(tests):
        message = "invalid focused coverage selection"
        raise ValueError(message)
    costs = {
        f"tests/{name}": cost
        for level in ("unit", "integration")
        for name, cost in integration_lanes.read_costs(ROOT / "tests" / level / "lane_costs.toml")["linux"].items()
    }
    assigned = integration_lanes.lanes(tests, costs, len(COVERAGE_PARTS))
    lane = COVERAGE_PARTS.index(part) + 1
    return {"selection": tests, "files": [path for path in tests if assigned[path] == lane]}


def test_part() -> int:
    """Run this slice once and publish its selection alongside its successful measurement."""
    plan = part_selection(os.environ["COVERAGE_PART"])
    if status := run_tests(plan["files"]):
        return status
    artifact = ROOT / "focused-part"
    artifact.mkdir()
    (ROOT / ".coverage").rename(artifact / ".coverage")
    (artifact / "selection.json").write_text(json.dumps(plan), encoding="utf-8")
    return 0


def combine_parts() -> None:
    """Combine exactly the four matching measurements before the usual changed-line judge.

    Raises:
        ValueError: A part has a different selection or lacks branch measurements.
    """
    from coverage import CoverageData  # noqa: PLC0415 - installed in the coverage job

    with tempfile.TemporaryDirectory(dir=ROOT) as scratch:
        output = Path(scratch) / ".coverage"
        combined = CoverageData(basename=str(output))
        for part in COVERAGE_PARTS:
            artifact = ROOT / "focused-parts" / f"coverage-data-{part}"
            if json.loads((artifact / "selection.json").read_text(encoding="utf-8")) != part_selection(part):
                message = f"focused coverage selection differs for {part}"
                raise ValueError(message)
            datafile = artifact / ".coverage"
            if not datafile.is_file():
                message = f"missing coverage data for {part}"
                raise ValueError(message)
            data = CoverageData(basename=str(datafile))
            data.read()
            if not data.has_arcs() or not data.measured_files():
                message = f"missing branch coverage for {part}"
                raise ValueError(message)
            combined.update(data)
        combined.write()
        output.replace(ROOT / ".coverage")


def added_lines(diff: str) -> dict[str, set[int]]:
    """File -> the line numbers a `git diff -U0` adds or replaces."""
    found: dict[str, set[int]] = {}
    current = ""
    for line in diff.splitlines():
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else ""
        elif current and (hunk := HUNK.match(line)):
            start, count = int(hunk[1]), int(1 if hunk[2] is None else hunk[2])
            found.setdefault(current, set()).update(range(start, start + count))
    return found


def judge(changed: dict[str, set[int]], analyse) -> tuple[float, list[str]]:  # noqa: ANN001
    """(percent of the changed executable lines that ran, one row per file with misses).

    `analyse(path)` returns the file's (executable lines, lines that never ran).
    """
    total = hit = 0
    rows = []
    for path, lines in sorted(changed.items()):
        statements, missing = analyse(path)
        executable = lines & set(statements)
        missed = sorted(executable & set(missing))
        total += len(executable)
        hit += len(executable) - len(missed)
        if missed:
            rows.append(f"{path}: changed lines not run: {','.join(map(str, missed[:30]))}")
    return (100.0 if not total else 100 * hit / total), rows


def coverage_of_change(base: str) -> int:
    """Write coverage-total.txt for the floor job and fail below THRESHOLD."""
    import coverage  # noqa: PLC0415 - only this command runs in the project environment

    measured = coverage.Coverage()
    measured.load()

    def analyse(path: str) -> tuple[list[int], list[int]]:
        _, statements, _, missing, _ = measured.analysis2(str(ROOT / path))
        return statements, missing

    changed = added_lines(git(ROOT, "diff", "-U0", "--no-renames", base, "HEAD", "--", "src/heinzel/*.py"))
    percent, rows = judge(changed, analyse)
    percent = int(percent * 100) / 100  # never round a miss up to the threshold
    Path(ROOT / "coverage-total.txt").write_text(f"{percent:.2f}\n", encoding="utf-8")
    print(f"changed source lines run by the selected tests: {percent:.2f}% (required {THRESHOLD}%)")
    print("\n".join(rows))
    if path := os.environ.get("GITHUB_OUTPUT"):
        with Path(path).open("a", encoding="utf-8") as output:
            output.write("\n".join(["files<<COVERAGE_EOF", *rows[:MAX_REPORTED], "COVERAGE_EOF", ""]))
    return 0 if percent >= THRESHOLD else 1


def main() -> int:
    """Dispatch the selection, measurement and coverage commands."""
    parser = argparse.ArgumentParser(description="Focused test selection for pull request CI.")
    parser.add_argument("command", choices=("select", "test", "test-part", "coverage"))
    args = parser.parse_args()
    if args.command == "test":
        return run_tests(os.environ["AFFECTED_TESTS"].split())
    if args.command == "test-part":
        return test_part()
    if args.command == "select":
        return select(BASE)
    if os.environ.get("SPLIT_COVERAGE") == "true":
        combine_parts()
    return coverage_of_change(BASE)


if __name__ == "__main__":
    sys.exit(main())
