"""The workflow's change selector and the CI OK aggregate, run against the real scripts for each changed-path set.

Split from ci_test.py: every case starts the real selector, so these cases get a test session of their own.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
from functools import cache
from pathlib import Path
from typing import NamedTuple

import pytest

from heinzel.testing import scaled
from tests.unit.ci_test import (
    MAC_JOBS,
    REPO,
    SITE_ONLY_PATHS,
    _ci_jobs,
    _evaluate_job_if,
    _mac_flag,
    _mac_runs,
    _oses,
)

pytestmark = pytest.mark.unit


@pytest.fixture(scope="module")
def ci_paths(tmp_path_factory):
    """One immutable workflow/script fixture per worker; every case still executes it with distinct data."""
    return _make_ci_paths(tmp_path_factory, with_contexts=False)


@pytest.fixture(scope="module")
def ci_contexts_paths(tmp_path_factory):
    """The same fixture with the repository's scripts/contexts.py, so the Apple-only and prose-only level L0 applies."""
    return _make_ci_paths(tmp_path_factory, with_contexts=True)


@pytest.fixture(scope="module")
def ci_selection(tmp_path_factory, ci_contexts_paths):
    """Run the real selector once per distinct selector input in this session, shared by the xdist workers.

    The workers of one session share their base directory's parent; a run alone keeps the answers in its own base.
    Each answer is written whole (a rename), so a worker reads a complete one or runs the selector itself.
    """
    base = tmp_path_factory.getbasetemp()
    shared = (base.parent if os.environ.get("PYTEST_XDIST_WORKER") else base) / "ci-selection-answers"
    shared.mkdir(exist_ok=True)

    @cache
    def select(event: str, changed: str, *, release: bool) -> frozenset[str]:
        key = hashlib.sha256(json.dumps([event, changed, release]).encode()).hexdigest()
        answer = shared / key
        if answer.is_file():
            return frozenset(json.loads(answer.read_text(encoding="utf-8")))
        directory = tmp_path_factory.mktemp("ci-selection")
        found = _changes_outputs(directory, ci_contexts_paths, event, changed, release=release)
        partial = directory / "answer.json"
        partial.write_text(json.dumps(sorted(found)), encoding="utf-8")
        partial.replace(answer)
        return frozenset(found)

    yield select
    _ci_ok.cache_clear()


def _make_ci_paths(tmp_path_factory, *, with_contexts):
    jobs = _ci_jobs()
    script = next(step["run"] for step in jobs["changes"]["steps"] if step.get("id") == "paths")
    directory = tmp_path_factory.mktemp("ci-paths")
    if with_contexts:
        (directory / "scripts").symlink_to(REPO / "scripts", target_is_directory=True)
    else:
        (directory / "scripts").mkdir()
        (directory / "scripts" / "ci_changed_paths.py").symlink_to(REPO / "scripts" / "ci_changed_paths.py")
    stubs = directory / "bin"
    stubs.mkdir()
    git = stubs / "git"
    git.write_text(
        "#!/bin/sh\n"
        '[ "$1" = diff ] && [ "$2" = --name-only ] && [ "$3" = --no-renames ] '
        '&& [ "$4" = -z ] && [ "$5" = --end-of-options ] || exit 2\n'
        'if [ -n "$CHANGED_PATHS_FILE" ]; then cat "$CHANGED_PATHS_FILE"; '
        # Direct shell callers below supply simple line-separated names only.
        'else printf "%s" "$CHANGED_PATHS" | tr "\\n" "\\000"; fi\n'
        'exit "$DIFF_EXIT"\n'
    )
    git.chmod(0o700)
    (directory / "desktop").mkdir()
    (directory / "desktop" / "package.json").write_text("{}")
    return script, directory


def _changes_outputs(  # noqa: PLR0913 - independent changed-path, event and release-selection fixture inputs
    tmp_path,
    ci_paths,
    event: str,
    changed: str | list[str],
    git_exit: int = 0,
    *,
    release: bool = False,
    integration: bool = False,
) -> set[str]:
    script, directory = ci_paths
    output = tmp_path / "output"
    listing = tmp_path / "changed.bin"
    paths = changed.splitlines() if isinstance(changed, str) else changed
    listing.write_bytes(b"".join(path.encode("utf-8") + b"\0" for path in paths))
    subprocess.run(
        ["bash", "-c", script],
        env={
            "PATH": f"{directory / 'bin'}:{Path(sys.executable).parent}:/usr/bin:/bin",
            "EVENT": event,
            "FULL_RELEASE": str(release).lower(),
            "RELEASE_FULL": str(release).lower(),
            "FULL_MATRIX": str(release or integration).lower(),
            "BASE": "a" * 40,
            "GITHUB_OUTPUT": str(output),
            "CHANGED_PATHS_FILE": str(listing),
            "DIFF_EXIT": str(git_exit),
        },
        cwd=directory,
        check=True,
        timeout=scaled(30),
    )
    return set(output.read_text().splitlines())


@pytest.mark.parametrize(
    ("event", "changed", "core"),
    [
        ("push", "docs/guides/install.md\nREADME.md\n", "false"),
        ("push", "docs/assets/shot.png\n", "false"),
        ("push", "docs/guides/install.md\nCHANGELOG.md\n", "true"),
        ("push", "docs/install.sh\n", "true"),
        ("push", "docs/guides/install.md\nsrc/heinzel/__init__.py\n", "true"),
        ("push", "", "true"),
        ("pull_request", "docs/guides/install.md\n", "true"),
        ("schedule", "docs/guides/install.md\n", "true"),
    ],
)
def test_only_a_prose_push_to_main_skips_the_core_jobs(tmp_path, ci_paths, event, changed, core):
    assert f"core={core}" in _changes_outputs(tmp_path, ci_paths, event, changed)


@pytest.mark.parametrize(
    ("path", "full"),
    [
        ("src/heinzel/modules/team/_render.py\n", "false"),
        ("web/src/components/Footer.tsx\n", "false"),
        ("scripts/main_batch.py\nscripts/sync_template.py\ntests/unit/main_batch_test.py\n", "false"),
        ("src/heinzel/kernel/_exposure.py\n", "false"),
        ("src/heinzel/kernel/look/_contributions.py\n", "false"),
        ("src/heinzel/heads/_tool_install.py\n", "true"),
        ("src/heinzel/heads/web/__init__.py\n", "true"),
        ("src/heinzel/kernel/session/_session_io.py\n", "true"),
        ("src/heinzel/kernel/_new_platform_boundary.py\n", "true"),
        ("src/heinzel/modules/system/config/_reveal.py\n", "true"),
        ("src/heinzel/modules/system/state/_service.py\n", "true"),
        ("scripts/acceptance/run_acceptance.py\n", "true"),
        ("scripts/web_build.py\n", "true"),
        ("scripts/new_tool.py\n", "true"),
        ("template/Makefile\n", "true"),
        ("template/pyproject.toml.jinja\n", "true"),
        ("web/pnpm-lock.yaml\n", "true"),
        ("web/e2e/daemon-install.mjs\n", "true"),
        ("web/package.json\n", "true"),
        ("web/tsconfig.json\n", "true"),
        ("web/src/components/Footer.tsx\nweb/pnpm-lock.yaml\n", "true"),
        (".github/workflows/ci.yml\nweb/package.json\n", "true"),
        ("src/heinzel/heads/web/_supervision.py\n", "true"),
        ("src/heinzel/kernel/install/_installation_mutations.py\n", "true"),
        ("src/heinzel/modules/system/lifecycle/_service.py\n", "true"),
        ("scripts/notifier.py\n", "true"),
        ("scripts/tools.toml\n", "true"),
        ("pyproject.toml\n", "true"),
        ("uv.lock\n", "true"),
        ("web/src/components/Footer.tsx\nuv.lock\n", "true"),
        ("src/heinzel/modules/system/daemon/_service.py\n", "true"),
        ("src/heinzel/modules/system/runner/chat/_policy.py\n", "true"),
        ("src/heinzel/modules/system/notify/macos/app.swift\n", "true"),
        ("desktop/src/main.js\n", "true"),
        ("scripts/install.sh\n", "true"),
        ("src/heinzel/modules/system/update/_update.py\n", "true"),
        ("tests/e2e/uninstall_test.py\n", "true"),
        (".github/workflows/ci.yml\n", "false"),
        ("Makefile\n", "true"),
        ("new/unclassified/path.py\n", "true"),
        ("src/heinzel/modules/team/_render.py\ndesktop/src/main.js\n", "true"),
        ("", "true"),
    ],
)
def test_macos_native_jobs_are_retained_for_platform_and_unknown_paths(tmp_path, ci_paths, path, full):
    outputs = _changes_outputs(tmp_path, ci_paths, "pull_request", path)
    assert f"macos_full={full}" in outputs
    if full == "true":
        assert "electron=true" in outputs


@pytest.mark.parametrize("event", ["push", "schedule", "workflow_dispatch"])
@pytest.mark.parametrize("changed", [".github/workflows/ci.yml\n", "web/src/Footer.tsx\n", "", "new/path.py\n"])
def test_non_pr_runs_retain_native_macos_jobs_for_every_scope(tmp_path, ci_paths, event, changed):
    assert "macos_full=true" in _changes_outputs(tmp_path, ci_paths, event, changed)


def test_failed_diff_with_partial_output_still_runs_full_macos(tmp_path, ci_paths):
    outputs = _changes_outputs(tmp_path, ci_paths, "pull_request", "src/heinzel/modules/team/_render.py\n", git_exit=1)
    assert {"macos_full=true", "electron=true", "core=true"} <= outputs


@pytest.mark.parametrize(
    ("event", "changed", "electron"),
    [
        ("push", "src/heinzel/__init__.py\n", "true"),
        ("push", "web/src/components/Footer.tsx\n", "true"),
        ("push", "desktop/src/main.js\n", "true"),
        ("push", "Makefile\n", "true"),
        ("push", "scripts/sync_template.py\n", "true"),
        ("push", ".github/workflows/ci.yml\n", "true"),
        ("push", "", "true"),  # a diff git could not compute
        ("pull_request", "src/heinzel/__init__.py\n", "true"),
        ("pull_request", "desktop/src/main.js\n", "true"),
        ("schedule", "src/heinzel/__init__.py\n", "true"),
        ("workflow_dispatch", "src/heinzel/__init__.py\n", "true"),
    ],
)
def test_electron_runs_on_every_event_but_a_pull_request_and_for_its_paths_there(
    tmp_path, ci_paths, event, changed, electron
):
    assert f"electron={electron}" in _changes_outputs(tmp_path, ci_paths, event, changed)


@pytest.mark.parametrize("event", ["push", "schedule", "workflow_dispatch"])
@pytest.mark.parametrize(
    "changed", ["web/src/components/Footer.tsx\n", "plugins/heinzel-x/src/plugin.py\n", "tests/unit/a_test.py\n"]
)
def test_every_selector_key_stays_on_outside_a_pull_request(tmp_path, ci_paths, event, changed):
    """CI OK requires these jobs on push, schedule and dispatch; a skipped one fails the run (main run 45072787338)."""
    outputs = _changes_outputs(tmp_path, ci_paths, event, changed)
    assert {
        "core=true",
        "notifier=true",
        "contracts=true",
        "electron=true",
        "upgrade=true",
        "macos_full=true",
        "site_only=false",
    } <= outputs


@pytest.mark.parametrize("path", SITE_ONLY_PATHS)
def test_a_site_pull_request_skips_the_app_jobs(tmp_path, ci_paths, path):
    outputs = _changes_outputs(tmp_path, ci_paths, "pull_request", f"{path}\n")
    assert "site_only=true" in outputs
    assert "electron=false" in outputs


@pytest.mark.parametrize(
    ("event", "changed"),
    [
        ("pull_request", "README.md\n"),  # the end-to-end suite runs its commands
        ("pull_request", "CHANGELOG.md\n"),
        ("pull_request", "docs/install.sh\n"),
        ("pull_request", ".github/workflows/docs.yml\n"),
        ("pull_request", "template/README.md\n"),
        ("pull_request", "docs/TEAMS.md\nsrc/heinzel/__init__.py\n"),
        ("pull_request", ""),
        ("push", "mkdocs.yml\n"),
        ("schedule", "docs/TEAMS.md\n"),
        ("workflow_dispatch", "docs/TEAMS.md\n"),
    ],
)
def test_everything_else_runs_the_app_jobs(tmp_path, ci_paths, event, changed):
    assert "site_only=false" in _changes_outputs(tmp_path, ci_paths, event, changed)


def test_nightly_uses_the_normal_full_workload_with_separate_maintenance(ci_selection):
    selected = dict(line.split("=", 1) for line in ci_selection("schedule", "", release=False))
    assert selected["homepage_only"] == selected["site_only"] == "false"
    assert selected["core"] == selected["upgrade"] == "true"
    outputs = {"changes": {**selected, "scheduled_maintenance": "true", "full_ci": "true", "lane": "all"}}
    jobs = _ci_jobs()
    for name in ("lint", "web-tests", "audit", "template", "build", "core-wheel"):
        assert _evaluate_job_if(jobs[name]["if"], "schedule", outputs, lambda _: "success"), name
    for name in ("macos-main", "site-tests"):
        assert not _evaluate_job_if(jobs[name]["if"], "schedule", outputs, lambda _: "success"), name


@pytest.mark.parametrize(
    "changed", ["CHANGELOG.md\npyproject.toml\n", "docs/guides/install.md\n", "plugins/example/file.py\n"]
)
def test_release_candidates_force_the_whole_matrix_for_every_changed_scope(ci_selection, changed):
    outputs = ci_selection("pull_request", changed, release=True)
    assert {
        "upgrade=true",
        "macos_full=true",
        "site_only=false",
        "core=true",
        "notifier=true",
        "contracts=true",
        "electron=true",
    } <= outputs
    jobs = _ci_jobs()
    assert _oses(jobs["test"]["strategy"]["matrix"]["python"], "pull_request", release=True) == [
        "3.15",
    ]
    release_run = {"full_matrix": "true", "macos_full": "true", "upgrade": "true"}
    for name in MAC_JOBS:
        assert _mac_runs(name, "pull_request", release_run), name
    for name, job in ((name, jobs[name]) for name in MAC_JOBS):
        for flag in (key for key in job["env"] if key.startswith("MAC_")):
            assert _mac_flag(name, flag, "pull_request", release_run), flag
    suites = ["cli", "supervised", "web-1", "web-2", "web-3", "web-4", "web-5", "web-6", "web-7", "web-8", "web-9"]
    assert jobs["e2e"]["strategy"]["matrix"]["suite"] == suites
    for name in MAC_JOBS:
        assert "needs.changes.outputs.full_ci == 'true'" in jobs[name]["if"]
    assert "needs.changes.outputs.full_ci != 'true'" in jobs["macos-smoke"]["if"]
    assert "release-candidate-source" in jobs["ci-ok"]["needs"]


@pytest.mark.parametrize("event", ["pull_request", "push", "workflow_dispatch"])
@pytest.mark.parametrize("path", ["README.md", "docs/guide.md", "plugins/example/config.py"])
def test_direct_full_workload_includes_core_for_every_change(tmp_path, ci_paths, event, path):
    outputs = _changes_outputs(tmp_path, ci_paths, event, path + "\n", release=True)
    assert {"core=true", "site_only=false", "macos_full=true", "contracts=true", "notifier=true"} <= outputs


_IF_TERM = re.compile(r"needs\.changes\.outputs\.(\w+)|github\.event_name|'[^']*'|==|!=|&&|\|\||[()]|\s+")


def _evaluate_if(condition: str, event: str, outputs: dict[str, str]) -> bool:
    """Evaluate the plain `&&`, `||`, `==` and `!=` conditions of a job against computed `changes` outputs."""
    pieces = []
    for match in _IF_TERM.finditer(condition):
        token = match[0]
        if match[1]:
            pieces.append(repr(outputs.get(match[1], "")))
        elif token == "github.event_name":
            pieces.append(repr(event))
        else:
            pieces.append({"&&": " and ", "||": " or "}.get(token, token))
    assert "".join(match[0] for match in _IF_TERM.finditer(condition)) == condition, condition
    return bool(eval("".join(pieces)))  # noqa: S307 - only repo-owned workflow conditions, no builtins  # nosec B307


def test_the_nightly_selects_and_runs_the_full_macos_matrix_end_to_end(tmp_path, ci_paths):
    """Compute what the `changes` job selects on `schedule`, then which jobs start and on which operating systems."""
    jobs = _ci_jobs()
    # the steps themselves are pinned by test_changed_paths_event_policy; here the selection is computed
    raw = _changes_outputs(tmp_path, ci_paths, "schedule", "", release=True)  # `full` selects true, as in the workflow
    outputs = dict(line.split("=", 1) for line in raw)
    outputs["full_ci"] = "true"
    outputs["scheduled_maintenance"] = "true"
    outputs["lane"] = "all"
    required = ("setup", "test", "e2e", "electron", "coverage", "template", *MAC_JOBS)
    for name in required:
        assert _evaluate_job_if(jobs[name]["if"], "schedule", {"changes": outputs}, None), name
    for name in MAC_JOBS:
        for flag in (key for key in jobs[name]["env"] if key.startswith("MAC_")):
            assert _mac_flag(name, flag, "schedule", outputs), flag
    complete = next(step for step in jobs["ci-ok"]["steps"] if step.get("name", "").startswith("Require the complete"))
    assert "if" not in complete  # the nightly requires the whole direct workload, macOS lanes included
    for name in ("setup", "test", "e2e", "electron", *MAC_JOBS):
        assert name in complete["run"]


def _lane_outputs(tmp_path, event: str, lane: str = "", ref: str = "refs/heads/main") -> dict[str, str] | None:
    step = next(step for step in _ci_jobs()["changes"]["steps"] if step.get("id") == "lane")
    output = tmp_path / "lane-output"
    result = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        env={
            "EVENT": event,
            "LANE": lane,
            "GITHUB_REPOSITORY": "helmut-hoffer-von-ankershoffen/heinzel",
            "GITHUB_REF": ref,
            "GITHUB_OUTPUT": str(output),
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(30),
    )
    if result.returncode:
        return None
    return dict(line.split("=", 1) for line in output.read_text().splitlines())


@pytest.mark.parametrize(
    ("event", "lane", "selected", "excluded"),
    [
        ("push", "", "linux", ["macos-latest"]),
        ("workflow_dispatch", "macos", "macos", ["ubuntu-24.04", "ubuntu-24.04-arm"]),
        ("workflow_dispatch", "all", "all", []),
        ("workflow_dispatch", "", "all", []),
        ("pull_request", "", "all", []),  # release/* candidates included: they keep the whole matrix
        ("schedule", "", "all", []),
    ],
)
def test_main_lanes_split_linux_pushes_from_the_dispatched_macos_run(tmp_path, event, lane, selected, excluded):
    outputs = _lane_outputs(tmp_path, event, lane)
    assert outputs is not None
    assert outputs["lane"] == selected
    assert [row["os"] for row in json.loads(outputs["exclude"])] == excluded


def test_the_macos_lane_refuses_any_ref_but_main(tmp_path):
    assert _lane_outputs(tmp_path, "workflow_dispatch", "macos", ref="refs/heads/release/v1.2.3") is None


# Path selection on pull requests (the paths step reads the real release flag, not an always-true one).
_NATIVE_OFF = {"notifier=false", "contracts=false", "plugins_browser=false", "electron=false", "macos_full=false"}


@pytest.mark.parametrize(
    ("changed", "expected"),
    [
        ("docs/guides/install.md\n", {"site_only=true", "core=true"} | _NATIVE_OFF),  # prose: site-tests only
        ("web/src/components/Footer.tsx\n", {"site_only=false", "macos_full=false", "contracts=false"}),
        # The plugins' browser tests: the web app itself, the web server and the plugin interface, never a test alone.
        ("web/src/layout/PhoneNavigation.tsx\n", {"contracts=false", "plugins_browser=true"}),
        ("web/src/index.css\nweb/src/layout/Shell.test.tsx\n", {"contracts=false", "plugins_browser=true"}),
        ("web/src/layout/Shell.test.tsx\n", {"contracts=false", "plugins_browser=false"}),
        ("web/e2e/ui.mjs\ntests/e2e/web_ui_test.py\n", {"contracts=false", "plugins_browser=false"}),
        ("src/heinzel/heads/web/_app.py\n", {"contracts=true", "plugins_browser=true"}),
        ("src/heinzel/modules/system/ui/_service.py\n", {"plugins_browser=true"}),
        ("src/heinzel/kernel/_exposure_x.py\n", {"macos_full=true", "contracts=true"}),
        ("src/heinzel/testing.py\n", {"contracts=true"}),
        ("src/heinzel/testing/heads.py\n", {"contracts=true"}),
        ("src/heinzel/conformance.py\n", {"contracts=true"}),
        ("src/heinzel/modules/team/_x.py\n", {"contracts=true"}),
        ("pyproject.toml\n", {"contracts=true", "notifier=true"}),
        ("uv.lock\n", {"contracts=true"}),
        ("weird/unknown.bin\n", {"contracts=true"}),
        ("docs/a.md\nweird/unknown.bin\n", {"contracts=true"}),
        ("web/src/plugins/x.tsx\n", {"contracts=true"}),
        ("", {"contracts=true", "plugins_browser=true", "notifier=true", "core=true"}),
        ("plugins/example/file.py\n", {"core=false", "plugins=true", "contracts=false", "plugins_browser=false"}),
    ],
)
def test_an_ordinary_pull_request_selects_only_what_its_paths_need(tmp_path, ci_paths, changed, expected):
    assert expected <= _changes_outputs(tmp_path, ci_paths, "pull_request", changed, release=False)


ORDINARY_PR_PATHS = [
    "src/heinzel/modules/team/_render.py",
    "src/heinzel/modules/system/updater/_adapter_state.py",
    "web/src/App.tsx",
    "tests/integration/update_test.py",
    "tests/integration/supervised_update_recovery_test.py",
    "tests/fixtures/state_folder_0_9_66/interrupted/before-update/pyvenv.cfg",
    "tests/unit/heads/golden/app_install/update.txt",
    "tests/integration/chat_test.py",
]


# The ordinary-PR paths that select neither the upgrade job nor the macOS cells.
UPGRADE_SKIPPED_PATHS = frozenset(
    {"src/heinzel/modules/team/_render.py", "web/src/App.tsx", "tests/integration/chat_test.py"}
)


@pytest.mark.parametrize(
    "path",
    ORDINARY_PR_PATHS,
)
@pytest.mark.timeout(10)  # bash subprocesses with their own budget
def test_an_ordinary_pr_selects_upgrade_and_macos_cells(ci_selection, path):
    jobs = _ci_jobs()
    changed = path + "\n"
    outputs = dict(line.split("=", 1) for line in ci_selection("pull_request", changed, release=False))
    selected = path not in UPGRADE_SKIPPED_PATHS
    assert outputs["upgrade"] == str(selected).lower()
    outputs.update(full_ci="true", lane="all")
    assert _evaluate_if(jobs["test"]["if"], "pull_request", outputs)
    assert _evaluate_if(jobs["upgrade"]["if"], "pull_request", outputs) == selected
    assert _mac_flag("macos-tests", "MAC_PYTHON", "pull_request", outputs) is selected
    assert _mac_runs("macos-units", "pull_request", outputs) is selected
    assert _mac_runs("macos-units-second", "pull_request", outputs) is selected
    matrix = jobs["test"]["strategy"]["matrix"]
    assert matrix["os"] == ["ubuntu-24.04"]
    assert matrix["levels"] == [
        *(f"unit-{lane}" for lane in range(1, 7)),
        *(f"integration-{lane}" for lane in range(1, 7)),
    ]


@pytest.mark.parametrize(
    "path",
    ORDINARY_PR_PATHS,
)
@pytest.mark.timeout(15)  # bash subprocesses with their own budget
def test_ci_ok_replays_the_selected_and_skipped_inventory_of_an_ordinary_pr(ci_selection, path):
    """Replay CI OK with the workflow's actual selected/skipped inventory."""
    selected = path not in UPGRADE_SKIPPED_PATHS
    changed = path + "\n"
    run = _selection_run(ci_selection, "pull_request", changed)
    assert run.returncode == 0, run.stdout + run.stderr
    if selected:
        missing = _selection_run(ci_selection, "pull_request", changed, skipped_job="upgrade")
        assert missing.returncode == 1
        assert "did not pass: upgrade" in missing.stdout
    else:
        # Unrelated PRs still require their core wheel while upgrade is naturally skipped.
        missing = _selection_run(ci_selection, "pull_request", changed, skipped_job="core-wheel")
        assert missing.returncode == 1
        assert "did not pass: core-wheel" in missing.stdout


@pytest.mark.timeout(15)  # bash subprocesses with their own budget
def test_a_change_to_the_web_app_alone_needs_the_plugins_browser_tests_and_no_consumers(ci_selection):
    changed = "web/src/layout/PhoneNavigation.tsx\n"
    missing = _selection_run(ci_selection, "pull_request", changed, skipped_job="plugins-browser")
    assert missing.returncode == 1
    assert "did not pass: plugins-browser" in missing.stdout
    prose = _selection_run(ci_selection, "pull_request", "docs/guides/install.md\n")
    assert prose.returncode == 0, prose.stdout + prose.stderr


@pytest.mark.parametrize(
    ("answer", "code", "skip"),
    [
        ("python=false upgrade=false macos=false apple=false", 0, True),
        ("python=false upgrade=false macos=false", 0, False),
        ("python=false upgrade=false macos=unknown apple=false", 0, False),
        ("python=false upgrade=false macos=false apple=false", 1, False),
    ],
)
def test_one_complete_successful_context_lookup_may_skip_the_requested_jobs(
    tmp_path, tmp_path_factory, answer, code, skip
):
    script, directory = _make_ci_paths(tmp_path_factory, with_contexts=False)
    calls = directory / "calls"
    (directory / "scripts" / "contexts.py").write_text(
        "import sys\nfrom pathlib import Path\n"
        "assert sys.flags.isolated\n"
        "assert sys.stdin.read() == 'unknown/path\\n'\n"
        "with Path('calls').open('a') as calls: calls.write(' '.join(sys.argv[1:]) + '\\n')\n"
        f"print({answer!r})\nsys.exit({code})\n"
    )
    outputs = _changes_outputs(tmp_path, (script, directory), "pull_request", "unknown/path")
    assert calls.read_text().splitlines() == ["ci --checks apple macos upgrade python"]
    assert {f"{key}={str(not skip).lower()}" for key in ("upgrade", "macos_full", "apple_build")} <= outputs
    assert f"surface_only={str(skip).lower()}" in outputs


def test_a_malformed_context_map_retains_all_four_jobs(tmp_path, tmp_path_factory):
    script, directory = _make_ci_paths(tmp_path_factory, with_contexts=False)
    # Copy the real script: its own resolved location selects this fixture's contexts.toml.
    (directory / "scripts" / "contexts.py").write_bytes((REPO / "scripts" / "contexts.py").read_bytes())
    (directory / "contexts.toml").write_text("[select")
    outputs = _changes_outputs(tmp_path, (script, directory), "pull_request", "unknown/path")
    assert {"core=true", "surface_only=false", "upgrade=true", "macos_full=true", "apple_build=true"} <= outputs


def test_a_valid_context_reply_cannot_skip_a_job_the_workflow_did_not_ask_about(tmp_path, tmp_path_factory):
    script, directory = _make_ci_paths(tmp_path_factory, with_contexts=False)
    (directory / "scripts" / "contexts.py").write_text(
        "import sys\n"
        "assert 'python' not in sys.argv and 'upgrade' in sys.argv\n"
        "print('python=false upgrade=false macos=false apple=false')\n"
    )
    # At 200 changed paths the workflow never delegates the decision about Python jobs.
    outputs = _changes_outputs(tmp_path, (script, directory), "pull_request", [f"unknown/{i}" for i in range(200)])
    assert {"surface_only=false", "core=true", "upgrade=false"} <= outputs


def test_a_failed_diff_keeps_the_consumers_and_notifier_on(tmp_path, ci_contexts_paths):
    outputs = _changes_outputs(tmp_path, ci_contexts_paths, "pull_request", "", git_exit=1)
    assert {"contracts=true", "notifier=true", "core=true"} <= outputs


def test_a_release_branch_that_is_not_the_candidate_runs_everything(tmp_path, ci_paths, monkeypatch):
    script, directory = ci_paths
    output = tmp_path / "release-output"
    subprocess.run(
        ["bash", "-c", script],
        env={
            "PATH": f"{directory / 'bin'}:/usr/bin:/bin", "EVENT": "pull_request", "FULL_RELEASE": "false",
            "FULL_MATRIX": "false", "HEAD_REF": "release/foo", "BASE": "a" * 40, "GITHUB_OUTPUT": str(output),
            "CHANGED_PATHS": "docs/guides/install.md\n", "DIFF_EXIT": "0",
        },
        cwd=directory, check=True, timeout=scaled(30),
    )  # fmt: skip
    assert {"site_only=false", "macos_full=true", "contracts=true", "notifier=true"} <= set(
        output.read_text().splitlines()
    )


@pytest.mark.parametrize("changed", ["docs/guides/install.md\n", "apple/App.swift\n", "web/src/App.tsx\n"])
def test_an_integration_pr_selects_the_full_candidate_matrix_for_any_paths(tmp_path, ci_contexts_paths, changed):
    """L10: an integrate/* PR runs what the candidate runs, so a green integration PR predicts a green candidate."""
    outputs = _changes_outputs(tmp_path, ci_contexts_paths, "pull_request", changed, integration=True)
    assert {
        "upgrade=true",
        "macos_full=true",
        "site_only=false",
        "surface_only=false",
        "core=true",
        "notifier=true",
        "contracts=true",
        "electron=true",
    } <= outputs
    jobs = _ci_jobs()
    selected = {line.split("=", 1)[0]: line.split("=", 1)[1] for line in outputs if "=" in line}
    changes = {**selected, "full_ci": "true", "full_release": "false", "full_matrix": "true", "lane": "all"}
    for name in ("browser-journey", "template", *MAC_JOBS):
        assert _evaluate_job_if(jobs[name]["if"], "pull_request", {"changes": changes}, None), name
    assert not _evaluate_job_if(jobs["release-candidate-source"]["if"], "pull_request", {"changes": changes}, None)
    for name in MAC_JOBS:
        for flag in (key for key in jobs[name]["env"] if key.startswith("MAC_")):
            assert _mac_flag(name, flag, "pull_request", changes), flag
    archive = [step for step in jobs["macos-apps"]["steps"] if "full_matrix" in str(step.get("if", ""))]
    assert [step["id"] for step in archive] == ["archive"]  # the candidate's app build runs on the integration PR too


def _selection_run(  # noqa: PLR0913 - independent event, path and job fixture inputs
    ci_selection, event, changed, *, release=False, plugins="True", skipped_job=None
):
    """Evaluate every job `if` on the real selector output, then check the resulting CI OK inputs."""
    jobs = _ci_jobs()
    selected = dict(line.split("=", 1) for line in ci_selection(event, changed, release=release) if "=" in line)
    lane = "linux" if event == "push" else "all"
    outputs = {
        "changes": {
            **selected,
            "lane": lane,
            "full_ci": str(selected["homepage_only"] != "true").lower(),
            "full_release": str(release).lower(),
            "full_matrix": str(release).lower(),
            "focused_mode": "",
            "scheduled_maintenance": "true" if event == "schedule" else "",
        },
        "admission": {"full": "true", "base": ""},
        "local-plugin-plan": {"selected": plugins},
        "consumer-plan": {"selected": "True"},
        "quarantine-plan": {"selected": "true"},
    }
    cache: dict[str, str] = {}

    def result(job):
        if job not in cache:
            cache[job] = (
                "success"
                if job not in jobs or "if" not in jobs[job] or _evaluate_job_if(jobs[job]["if"], event, outputs, result)
                else "skipped"
            )
        return cache[job]

    needs = {job: {"result": result(job), "outputs": outputs.get(job, {})} for job in jobs["ci-ok"]["needs"]}
    if skipped_job is not None:
        assert needs[skipped_job]["result"] == "success"
        needs[skipped_job]["result"] = "skipped"
    step = next(
        s for s in jobs["ci-ok"]["steps"] if s.get("name", "").startswith("Require the complete direct CI workload")
    )
    changes = outputs["changes"]
    env = {
        "PATH": os.environ["PATH"],
        "RESULTS": json.dumps(needs),
        "EVENT": event,
        "SURFACE_ONLY": changes["surface_only"],
        "PLUGINS": plugins,
        "FULL_RELEASE": changes["full_release"],
        "FULL_MATRIX": changes["full_matrix"],
        "HEAD_REF": "docs/x",
        "SITE_ONLY": changes["site_only"],
        "HOMEPAGE_ONLY": changes["homepage_only"],
        "CORE": changes["core"],
        "NOTIFIER": changes["notifier"],
        "ELECTRON": changes["electron"],
        "MACOS_FULL": changes["macos_full"],
        "APPLE_BUILD": changes["apple_build"],
        "UPGRADE": changes["upgrade"],
        "CONTRACTS": changes["contracts"],
        "PLUGINS_BROWSER": changes["plugins_browser"],
        "PLUGIN_PATHS": changes["plugins"],
        "LANE": lane,
    }
    return _ci_ok(step["run"], tuple(env.items()), Path.cwd())


class _Verdict(NamedTuple):
    returncode: int
    stdout: str
    stderr: str


@cache
def _ci_ok(script: str, environment: tuple[tuple[str, str], ...], cwd: Path) -> _Verdict:
    """Different paths often produce the same inventory. Replay the real script once per exact input per worker."""
    run = subprocess.run(
        ["bash", "-c", script],
        env=dict(environment),
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=scaled(30),
        check=False,
    )
    return _Verdict(run.returncode, run.stdout, run.stderr)


SELECTION_PATHS = [
    "docs/assets/website/album-ticket.css\ndocs/overrides/partials/album-ticket.html\n",
    "AGENTS.md\n",  # a docs-only change: site_only and surface_only together (PR 955)
    "docs/guides/install.md\nREADME.md\n",
    "docs/install.sh\n",
    "web/src/components/Footer.tsx\n",
    "src/heinzel/__init__.py\n",
    "src/heinzel/modules/team/_render.py\n",
    "plugins/heinzel-x/src/plugin.py\n",
    "desktop/src/main.js\n",
    ".github/workflows/ci.yml\n",
    "apple/App/Info.plist\n",
    "tests/unit/a_test.py\n",
    "CHANGELOG.md\n",
    "",
]


@pytest.mark.parametrize("release", [False, True])
@pytest.mark.parametrize("changed", SELECTION_PATHS)
@pytest.mark.parametrize("event", ["pull_request", "push", "schedule", "workflow_dispatch"])
@pytest.mark.timeout(10)
def test_ci_ok_requires_only_jobs_the_selection_runs(ci_selection, event, changed, release):
    """CI OK and the job conditions can never disagree: every job it requires is one this selection ran.

    Both plugin plans in one case: they share the selector run, the expensive part.
    """
    for plugins in ("True", "False"):
        run = _selection_run(ci_selection, event, changed, release=release, plugins=plugins)
        assert run.returncode == 0, f"plugins={plugins}: {run.stderr}{run.stdout}"


@pytest.mark.parametrize(
    "case",
    [
        ("pull_request", False, "src/heinzel/modules/system/updater/_adapter_state.py\n"),
        ("pull_request", False, "src/heinzel/modules/team/_render.py\n"),
        ("pull_request", False, "AGENTS.md\n"),
        ("pull_request", False, ".github/workflows/ci.yml\n"),
        ("pull_request", True, "CHANGELOG.md\n"),
        ("push", False, "README.md\n"),
        ("push", False, "src/heinzel/runtime/updater/system_update.py\n"),
        ("schedule", False, ""),
        ("workflow_dispatch", False, ""),
    ],
)
@pytest.mark.parametrize("job", ["upgrade", "core-wheel"])
def test_ci_ok_requires_linux_upgrade_and_its_wheel(ci_selection, case, job):
    event, release, changed = case
    if (
        job == "upgrade"
        and event == "pull_request"
        and not release
        and changed
        in (
            "src/heinzel/modules/team/_render.py\n",
            "AGENTS.md\n",
        )
    ):
        run = _selection_run(ci_selection, event, changed)
        assert run.returncode == 0, run.stdout
        return
    run = _selection_run(ci_selection, event, changed, release=release, skipped_job=job)
    assert run.returncode != 0
    assert f"did not pass: {job}" in run.stdout


def test_ci_ok_requires_macos_dispatch_on_prose_only_main_push(ci_selection):
    run = _selection_run(ci_selection, "push", "README.md\n", plugins="False", skipped_job="macos-main")
    assert run.returncode == 1
    assert "Required full CI job did not pass: macos-main" in run.stdout


HOMEPAGE_PATHS = "docs/assets/website/album-ticket.css\ndocs/overrides/partials/album-ticket.html\n"


@pytest.mark.parametrize("event", ["pull_request", "push"])
def test_real_homepage_paths_select_site_and_require_its_build(ci_selection, event):
    outputs = ci_selection(event, HOMEPAGE_PATHS, release=False)
    assert {"homepage_only=true", "site_only=true"} <= outputs
    selection = dict(line.split("=", 1) for line in outputs)
    selection.update(full_ci="false", lane="linux" if event == "push" else "all")
    for job in (
        "setup",
        "test",
        "coverage",
        "perf",
        "e2e",
        "template",
        *MAC_JOBS,
        "macos-main",
        "electron",
        "build",
        "core-wheel",
        "upgrade",
        "local-plugin-plan",
        "consumer-plan",
        "coverage-floor",
    ):
        assert not _evaluate_job_if(_ci_jobs()[job]["if"], event, {"changes": selection}, lambda _: "success"), job
    run = _selection_run(ci_selection, event, HOMEPAGE_PATHS, plugins="False")
    assert run.returncode == 0, run.stdout + run.stderr
    run = _selection_run(ci_selection, event, HOMEPAGE_PATHS, plugins="False", skipped_job="site-tests")
    assert run.returncode != 0
    assert "site-tests" in run.stdout
    assert any(s.get("run", "").startswith("make docs-site") for s in _ci_jobs()["site-tests"]["steps"])


@pytest.mark.parametrize("event", ["pull_request", "push", "workflow_dispatch", "schedule"])
@pytest.mark.parametrize("extra", ["src/heinzel/__init__.py\n", "docs/install.sh\n", "unknown/file\n", ""])
def test_homepage_lane_preserves_mixed_and_full_events(tmp_path, ci_paths, event, extra):
    outputs = _changes_outputs(tmp_path, ci_paths, event, HOMEPAGE_PATHS + extra, release=True)
    assert "homepage_only=false" in outputs
    if extra or event in {"workflow_dispatch", "schedule"}:
        assert "homepage_only=false" in _changes_outputs(tmp_path, ci_paths, event, HOMEPAGE_PATHS + extra)


@pytest.mark.parametrize("event", ["pull_request", "push"])
@pytest.mark.parametrize(("changed", "exit_code"), [("", 0), (HOMEPAGE_PATHS, 1), ("unknown/file\n", 0)])
def test_homepage_diff_fallbacks_keep_app_coverage(tmp_path, ci_paths, event, changed, exit_code):
    assert {"homepage_only=false", "site_only=false", "core=true"} <= _changes_outputs(
        tmp_path, ci_paths, event, changed, git_exit=exit_code
    )


@pytest.mark.parametrize("event", ["pull_request", "push"])
@pytest.mark.parametrize("job", ["lint", "secrets", "audit", "quarantine-registry"])
def test_homepage_ci_ok_keeps_security_and_policy_guards(ci_selection, event, job):
    run = _selection_run(ci_selection, event, HOMEPAGE_PATHS, plugins="False", skipped_job=job)
    assert run.returncode != 0
    assert job in run.stdout


HOME_INPUTS = [
    "docs/assets/hero-dark.svg",
    "docs/assets/hero-light.svg",
    "docs/README.md",
    "docs/overrides/home.html",
    "docs/assets/website/album-ticket.css",
    "docs/overrides/partials/album-ticket.html",
    "docs/assets/website/album/ARTWORK.txt",
    *[str(path.relative_to(REPO)) for path in (REPO / "docs/assets/website/album").glob("*.webp")],
    "docs/assets/website/cover.webp",
]


@pytest.mark.parametrize("event", ["pull_request", "push"])
@pytest.mark.parametrize("paths", [[path] for path in HOME_INPUTS] + [HOME_INPUTS])
def test_all_owned_homepage_inputs_select_bounded_site_work(tmp_path, ci_paths, event, paths):
    assert "homepage_only=true" in _changes_outputs(tmp_path, ci_paths, event, "\n".join(paths))


@pytest.mark.parametrize("event", ["pull_request", "push"])
@pytest.mark.parametrize(
    "extra",
    [
        "docs/assets/website/ARTWORK.txt",
        "docs/assets/website/album/run.py",
        "docs/assets/website/album/nested/cover.webp",
        "docs/OTHER.md",
    ],
)
def test_homepage_scope_rejects_unowned_paths(tmp_path, ci_paths, event, extra):
    assert "homepage_only=false" in _changes_outputs(tmp_path, ci_paths, event, HOMEPAGE_PATHS + extra)


@pytest.mark.parametrize("event", ["pull_request", "push"])
def test_homepage_scope_rejects_large_changes_and_batches(tmp_path, ci_paths, event):
    paths = "\n".join(f"docs/assets/website/image-{number}.webp" for number in range(200))
    assert "homepage_only=false" in _changes_outputs(tmp_path, ci_paths, event, paths)
    script, directory = ci_paths
    output = tmp_path / "batch-output"
    subprocess.run(
        ["bash", "-c", script],
        cwd=directory,
        check=True,
        timeout=scaled(30),
        env={
            "PATH": f"{directory / 'bin'}:{Path(sys.executable).parent}:/usr/bin:/bin",
            "EVENT": event,
            "BASE": "a" * 40,
            "BATCH_BASE": "a" * 40,
            "CHANGED_PATHS": HOMEPAGE_PATHS,
            "DIFF_EXIT": "0",
            "GITHUB_OUTPUT": str(output),
        },
    )
    assert "homepage_only=false" in output.read_text().splitlines()


@pytest.mark.parametrize("job", ["commits", "dependency-review", "sonar-ratings"])
def test_homepage_pull_request_requires_remaining_policy(ci_selection, job):
    run = _selection_run(ci_selection, "pull_request", HOMEPAGE_PATHS, plugins="False", skipped_job=job)
    assert run.returncode != 0
    assert job in run.stdout


@pytest.mark.parametrize("event", ["pull_request", "push"])
@pytest.mark.parametrize("separator", ["\n", "\r"])
def test_shared_selector_rejects_ambiguous_homepage_filename(tmp_path, ci_paths, event, separator):
    paths = [f"docs/assets/website/a{separator}docs/assets/website/b.webp"]
    assert {"homepage_only=false", "site_only=false", "core=true"} <= _changes_outputs(tmp_path, ci_paths, event, paths)


@pytest.mark.parametrize(
    ("event", "changed", "release", "expected"),
    [
        ("pull_request", "apple/App/Info.plist\n", False, False),
        ("pull_request", "apple/App/Info.plist\ndocs/help.md\n", False, True),
        ("pull_request", "apple/App/Info.plist\ndocs/CODING_STANDARDS.md\n", False, True),
        ("pull_request", "apple/App/Info.plist\ndocs/adr/0000-template.md\n", False, True),
        ("pull_request", "apple/App/Info.plist\nPYPI.md\n", False, True),
        ("pull_request", "apple/App/Info.plist\nATTRIBUTIONS.md\n", False, True),
        ("pull_request", "docs/help.md\n", False, False),
        ("pull_request", "apple/App/Info.plist\npyproject.toml\n", False, True),
        ("pull_request", "plugins/heinzel-x/src/plugin.py\n", False, True),
        ("pull_request", "template/Makefile\n", False, True),
        ("pull_request", "scripts/template-test.sh\n", False, True),
        ("pull_request", "unknown.file\n", False, True),
        ("pull_request", "", False, True),
        ("pull_request", "apple/App/Info.plist\n", True, True),
        ("push", "apple/App/Info.plist\n", False, True),
        ("schedule", "apple/App/Info.plist\n", False, True),
        ("workflow_dispatch", "apple/App/Info.plist\n", False, True),
    ],
)
def test_template_runs_when_the_change_can_affect_its_inputs(ci_selection, event, changed, release, expected):
    selected = dict(line.split("=", 1) for line in ci_selection(event, changed, release=release) if "=" in line)
    outputs = {
        "changes": {
            **selected,
            "full_ci": "true",
            "full_release": str(release).lower(),
            "full_matrix": str(release).lower(),
            "lane": "linux" if event == "push" else "all",
        }
    }
    assert _evaluate_job_if(_ci_jobs()["template"]["if"], event, outputs, None) is expected


# PR #1148 changed an attention service and its test only, yet ran every macOS job: the services context was in the
# macOS and upgrade lists whole. The Apple build answers to its own selector (contexts.toml [select] apple_paths).
PR_1148 = "src/heinzel/services/core/_attention.py\ntests/unit/modules/attention_plan_test.py\n"


@pytest.mark.parametrize(
    ("path", "native", "apple"),
    [
        ("src/heinzel/modules/ai/__init__.py\n", False, False),
        ("src/heinzel/modules/heinzel/_activity.py\n", False, False),
        (PR_1148, False, False),
        ("src/heinzel/modules/system/notify/_native.py\n", True, False),
        ("src/heinzel/modules/system/daemon/_service.py\n", True, False),
        ("src/heinzel/services/core/_desktop_app.py\n", True, False),
        ("apple/App/HeinzelApp.swift\nsrc/heinzel/modules/ai/__init__.py\n", True, True),
        ("src/heinzel/modules/system/notify/macos/Info.plist\n", True, True),
        ("desktop/src/album-audio.js\n", False, True),
        ("Makefile\n", True, True),
    ],
)
@pytest.mark.timeout(10)  # bash subprocesses with their own budget
def test_an_ordinary_pr_runs_the_macos_jobs_only_for_native_paths(ci_selection, path, native, apple):
    """Hosted macOS runners are scarce: an app PR that cannot reach macOS behaviour skips macOS-specific, a PR outside
    the native apps skips the Apple build, the Linux Electron lane stays, and a release candidate or integration PR
    keeps everything."""
    outputs = dict(line.split("=", 1) for line in ci_selection("pull_request", path, release=False))
    assert outputs["macos_full"] == str(native).lower()
    assert outputs["apple_build"] == str(apple).lower()
    assert outputs["electron"] == "true"
    outputs.update(full_ci="true", lane="all", full_matrix="false")
    assert _mac_flag("macos-tests", "MAC_SPECIFIC", "pull_request", outputs) is native
    assert _mac_flag("macos-apps", "MAC_APPLE", "pull_request", outputs) is apple
    release = dict(line.split("=", 1) for line in ci_selection("pull_request", path, release=True))
    assert release["macos_full"] == "true"
    assert release["apple_build"] == "true"


@pytest.mark.timeout(15)  # bash subprocesses with their own budget
def test_pr_1148_runs_no_macos_job_and_ci_ok_accepts_the_skips(ci_selection):
    outputs = dict(line.split("=", 1) for line in ci_selection("pull_request", PR_1148, release=False))
    assert (outputs["macos_full"], outputs["apple_build"], outputs["upgrade"]) == ("false", "false", "false")
    jobs = _ci_jobs()
    outputs.update(full_ci="true", lane="all", full_matrix="false")
    assert not _evaluate_if(jobs["macos-smoke"]["if"], "pull_request", outputs)
    for name in MAC_JOBS:
        assert not _mac_runs(name, "pull_request", outputs), name
    run = _selection_run(ci_selection, "pull_request", PR_1148)
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.parametrize(
    "changed",
    [
        "scripts/check_docs.py\n",
        "scripts/site_catalog.py\ndocs/guides/install.md\n",
        "scripts/site_removed.py\n",
    ],
)
@pytest.mark.timeout(15)  # bash subprocesses with their own budget
def test_a_site_only_change_passes_ci_ok_without_the_mac_jobs_it_cannot_start(ci_selection, changed):
    """The Mac selectors answer yes for site scripts, but every Mac job's `if` excludes a site-only change."""
    selection = dict(line.split("=", 1) for line in ci_selection("pull_request", changed, release=False))
    assert (selection["site_only"], selection["macos_full"]) == ("true", "true")
    run = _selection_run(ci_selection, "pull_request", changed)
    assert run.returncode == 0, run.stdout + run.stderr
    missing = _selection_run(ci_selection, "pull_request", changed, skipped_job="site-tests")
    assert missing.returncode != 0
