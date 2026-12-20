"""`contexts.toml` is the one map: every file has one owner, the import contracts follow from it, allowlists shrink."""

import importlib.util
import re
import subprocess
import sys
import tomllib
from collections import Counter
from pathlib import Path, PurePosixPath

import pytest

from heinzel.testing import scaled

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("contexts", ROOT / "scripts" / "contexts.py")
assert spec
assert spec.loader
contexts = importlib.util.module_from_spec(spec)
sys.modules["contexts"] = contexts
spec.loader.exec_module(contexts)

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]

CONFIG = contexts.load(ROOT)
FILES = contexts.tracked(ROOT)
OWNERS = contexts.owners(CONFIG, FILES)
WORLD = re.compile(
    r"\bsubprocess\.(?:run|Popen|check_output|check_call|call)\b|\btime\.(?:sleep|monotonic)\b|\blaunchctl\b|\bdatetime\.now\("
)
CONTEXT_EXCEPTIONS = {
    "heinzel.modules.system.updater._plugin_releases -> heinzel.modules.system.plugin._models",
    "heinzel.modules.system.updater._plugin_releases -> heinzel.modules.system.plugin._sources",
    "heinzel.modules.system.updater._update_install -> heinzel.modules.system.plugin._sources",
}
HEAD_EXCEPTIONS = {
    "heinzel.heads._served_tools -> heinzel.heads.mcp",
    "heinzel.heads.cli -> heinzel.heads._compose",
    "heinzel.heads.cli._serve -> heinzel.heads._compose",
    "heinzel.heads.web -> heinzel.heads.api",
    "heinzel.heads.web._mcp -> heinzel.heads.mcp",
}
HEAD_TO_MODULE_EXCEPTIONS = {
    "heinzel.heads._compose -> heinzel.modules.system.client",
    "heinzel.heads.mcp -> heinzel.modules.system.client",
    "heinzel.heads.web -> heinzel.modules.system.client",
    "heinzel.heads.web._auto_update -> heinzel.modules.system.client",
    "heinzel.heads.web._mcp -> heinzel.modules.system.client",
    "heinzel.heads.web._pairing -> heinzel.modules.system.client",
    "heinzel.heads.web._widget -> heinzel.modules.system.client",
    "heinzel.heads.web._widget_fence_routes -> heinzel.modules.system.client",
    "heinzel.heads.web._workspace_version -> heinzel.modules.system.client",
    "heinzel.heads.web._auto_update -> heinzel.modules.system.updater.api",
    "heinzel.heads.web._supervision -> heinzel.modules.system.lifecycle.api",
    "heinzel.heads.web._lifecycle -> heinzel.modules.system.lifecycle.api",
}


def test_every_mapped_file_has_exactly_one_owner():
    wrong = {path: names for path, names in OWNERS.items() if len(names) != 1}
    assert wrong == {}, "a file belongs to no context or to two; fix the globs in contexts.toml"


def test_every_context_owns_something():
    owned = {name for names in OWNERS.values() for name in names}
    assert sorted(set(CONFIG["context"]) - owned) == []


def test_a_context_names_the_package_it_is_checked_by():
    for name, context in CONFIG["context"].items():
        if "package" in context:
            assert (ROOT / "src" / PurePosixPath(*context["package"].split("."))).exists(), name


def test_test_globs_never_overlap_between_contexts():
    all_tests = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").rglob("*_test.py"))
    seen: dict[str, str] = {}
    for name, context in CONFIG["context"].items():
        for path in all_tests:
            if any(PurePosixPath(path).full_match(g) for g in context.get("tests", [])):
                assert seen.setdefault(path, name) == name, f"{path} is claimed by {seen[path]} and {name}"


def test_the_import_contracts_in_pyproject_are_generated_from_the_map():
    problems = contexts.problems(ROOT)
    assert problems == []


def test_kernel_layers_keep_ports_below_spec():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    layers = next(
        contract["layers"]
        for contract in project["tool"]["importlinter"]["contracts"]
        if contract["name"] == "Kernel composition depends on declarative spec (contexts.toml)"
    )
    assert layers == ["heinzel.kernel", "heinzel.services", "heinzel.spec", "heinzel.ports"]


def _exception_problems(entries: list[str], approved: set[str]) -> list[str]:
    counts = Counter(entries)
    return [
        *(f"new exception: {edge}" for edge in sorted(counts.keys() - approved)),
        *(f"remove retired exception from the baseline: {edge}" for edge in sorted(approved - counts.keys())),
        *(f"duplicate exception: {edge}" for edge, count in sorted(counts.items()) if count > 1),
    ]


def test_the_contract_allowlists_pin_exact_importers_and_targets():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    contracts = {contract["name"]: contract for contract in project["tool"]["importlinter"]["contracts"]}
    allow = CONFIG["allow"]
    checks = {
        "contexts.toml context edges": (allow["contexts"], CONTEXT_EXCEPTIONS),
        "contexts.toml head edges": (allow["heads"], HEAD_EXCEPTIONS),
        "system submodules": (
            contracts["Every module could be a plugin: system's submodules don't import each other"]["ignore_imports"],
            CONTEXT_EXCEPTIONS,
        ),
        "heads to modules": (
            contracts["Heads only know what the kernel discovered"]["ignore_imports"],
            HEAD_TO_MODULE_EXCEPTIONS,
        ),
    }
    failures = [
        f"{name}: {problem}"
        for name, (listed, baseline) in checks.items()
        for problem in _exception_problems(listed, baseline)
    ]
    assert failures == []


def test_exact_edge_ratchet_rejects_same_size_substitution_wildcards_and_duplicates():
    approved = {"heinzel.heads.web -> heinzel.heads.api"}
    edge = next(iter(approved))
    assert _exception_problems([edge], approved) == []
    for replacement in (
        "heinzel.heads.web._new_importer -> heinzel.heads.api",
        "heinzel.heads.web -> heinzel.heads.mcp",
        "heinzel.heads.web -> heinzel.heads.*",
        "heinzel.heads.web -> heinzel.heads.?pi",
    ):
        assert _exception_problems([replacement], approved) == [
            f"new exception: {replacement}",
            f"remove retired exception from the baseline: {edge}",
        ]
    assert _exception_problems([edge, edge], approved) == [f"duplicate exception: {edge}"]


def _world_touches(path: str) -> int:
    return len(WORLD.findall((ROOT / path).read_text(encoding="utf-8")))


def _adapter_only_files() -> list[str]:
    return sorted(
        path
        for path, names in OWNERS.items()
        if path.endswith(".py")
        and len(names) == 1
        and CONFIG["context"][names[0]].get("adapters_only")
        and not PurePosixPath(path).name.startswith("_adapter")
    )


@pytest.mark.parametrize("path", _adapter_only_files())
def test_only_adapters_touch_the_world(path):
    """Processes, sleeps, clocks and launchctl belong behind a port in `_adapter*.py`; the rest is a shrinking list."""
    allowed = CONFIG["allow"]["adapters"].get(path, 0)
    found = _world_touches(path)
    assert found <= allowed, f"{path} touches the world in {found} places, {allowed} allowed: go through a port"
    assert found >= allowed, f"{path} now touches the world in {found} places: lower its entry in contexts.toml"


def test_the_adapter_allowlist_names_files_that_exist_and_are_checked():
    assert sorted(set(CONFIG["allow"]["adapters"]) - set(_adapter_only_files())) == []


def _needs_python(*changed):
    return contexts.python_needed(CONFIG, list(changed))[0]


def test_a_docs_only_or_apple_only_change_selects_no_python_job():
    assert _needs_python("docs/guide/start.md") is False
    assert _needs_python("apple/App/HeinzelApp.swift", "apple/Widgets/Widget.swift") is False
    assert _needs_python("apple/App/HeinzelApp.swift", "docs/adr/0001.md", "mkdocs.yml") is False


def test_everything_else_keeps_the_python_jobs():
    assert _needs_python("src/heinzel/kernel/_kernel.py")
    assert _needs_python("web/src/App.tsx"), "the web app shares the jobs; only Apple and prose skip them"
    assert _needs_python("apple/App/HeinzelApp.swift", "src/heinzel/ports.py")
    assert _needs_python("CHANGELOG.md"), "release checks read the changelog"
    assert _needs_python("README.md")
    assert _needs_python("contexts.toml")
    assert _needs_python("scripts/affected.py")
    assert _needs_python(".github/workflows/ci.yml")
    assert _needs_python("something/nobody/owns.txt")


def test_this_pull_request_keeps_the_complete_run():
    assert _needs_python("src/heinzel/ports.py", "contexts.toml", "web/src/features/runtime/updates/controller.ts")


def test_ci_asks_the_selector_for_pull_requests_only():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "python3 -I scripts/contexts.py select" in workflow
    assert '[ "$EVENT" = pull_request ] && [ "${RELEASE_FULL:-false}" != true ] && [ -z "${BATCH_BASE:-}" ]' in workflow


def _upgrade(*changed):
    return contexts.upgrade_needed(CONFIG, list(changed))[0]


def test_update_lifecycle_and_kernel_changes_select_the_upgrade_lane_and_macos():
    assert _upgrade("src/heinzel/modules/system/updater/_schedule.py")
    assert _upgrade("src/heinzel/heads/web/_updates.py")
    assert _upgrade("src/heinzel/modules/system/lifecycle/_handover.py")
    assert _upgrade("src/heinzel/_lifecycle_control.py")
    assert _upgrade("src/heinzel/kernel/_kernel.py")
    for path in (
        "src/heinzel/modules/system/__init__.py",
        "src/heinzel/modules/system/_auto_recovery_worker.py",
        "src/heinzel/modules/system/_handover.py",
        "src/heinzel/modules/system/_recovery_boot.py",
        "src/heinzel/modules/system/_startup_adoption.py",
        "src/heinzel/modules/system/daemon/_handover_files.py",
        "src/heinzel/modules/system/daemon/_handover_request.py",
        "src/heinzel/heads/cli/_update.py",
        "src/heinzel/heads/web/_auto_update.py",
        "src/heinzel/heads/web/_lifecycle.py",
        "src/heinzel/heads/web/_supervision.py",
    ):
        assert _upgrade(path), path
    assert _upgrade("src/heinzel/ports.py"), "the spec context owns the public heinzel names"
    assert _upgrade("tests/unit/runtime/updater/plan_test.py"), "a test of an upgrade context"
    assert _upgrade("tests/unit/kernel/lets_test.py")
    for path in ("uv.lock", "pyproject.toml", ".github/workflows/ci.yml", "scripts/acceptance/scenario.py"):
        assert _upgrade("docs/guide/start.md", path), path
    assert _upgrade(), "an empty change fails closed"


def test_no_update_lifecycle_handover_or_daemon_source_is_left_out_of_the_upgrade_lane():
    sources = subprocess.run(
        ["git", "ls-files", "src"], cwd=ROOT, capture_output=True, text=True, check=True, timeout=scaled(30)
    ).stdout.split()
    named = [p for p in sources if re.search(r"update|lifecycle|handover|daemon", p) and p.endswith(".py")]
    assert named
    assert [p for p in named if not _upgrade(p)] == []


def test_owning_upgrade_test_and_fixture_inventory_is_selected():
    # Independent inventory probe: do not derive expectations from the selector globs.
    paths = subprocess.run(
        ["git", "ls-files", "tests"], cwd=ROOT, capture_output=True, text=True, check=True, timeout=scaled(30)
    ).stdout.splitlines()
    owning = [
        p
        for p in paths
        if re.search(
            r"^tests/(?:integration/(?:.*update|(?:web_)?lifecycle|(?:durable_)?daemon)"
            r"|unit/(?:runtime/(?:updater|lifecycle)/|heads/(?:daemon|.*update|launcher|web_supervision|standard_install_lifecycle)"
            r"|modules/(?:daemon|lifecycle|system/daemon/))|e2e/(?:auto_update|daemon)"
            r"|fixtures/(?:auto_update/|state_folder_0_9_66/|daemon))",
            p,
        )
    ]
    # These names do not advertise the owning update/lifecycle behavior.
    owning += [
        "tests/integration/system_announced_trial_test.py",
        "tests/integration/startup_adoption_real_uv_test.py",
        "tests/integration/ui_service_test.py",
        "tests/integration/ui_attach_test.py",
        "tests/integration/web_state_directory_test.py",
        "tests/integration/standard_install_policy_test.py",
        "tests/unit/modules/ui_control_startup_test.py",
        "tests/unit/modules/ui_one_backend_test.py",
        "tests/unit/modules/web_overview_test.py",
        "tests/unit/modules/plugin_lifecycle_guard_test.py",
        "tests/unit/heads/desktop_switch_and_refresh_test.py",
    ]
    assert owning
    assert [p for p in owning if not _upgrade(p)] == []


def test_other_contexts_skip_the_upgrade_lane_and_macos_on_a_pull_request():
    assert not _upgrade("src/heinzel/modules/ui/browser/_page.py")
    assert not _upgrade("web/src/App.tsx", "docs/guide/start.md")
    assert not _upgrade("apple/App/HeinzelApp.swift")
    assert not _upgrade("tests/integration/chat_test.py")
    assert not _upgrade("tests/unit/modules/calendar_owned_lifecycle_test.py")
    assert not _upgrade("tests/fixtures/graph/team/workflows/tracker-update.prose.md")


def test_ci_asks_the_upgrade_selector_and_fails_closed():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "python3 -I scripts/contexts.py upgrade" in workflow
    assert "upgrade=true" in workflow  # no answer from the selector keeps the lane


def _macos(*changed):
    return contexts.macos_needed(CONFIG, list(changed), ROOT)[0]


def test_native_macos_paths_select_the_macos_specific_and_apple_jobs():
    for path in (
        "apple/App/HeinzelApp.swift",
        "src/heinzel/modules/system/notify/_native.py",
        "src/heinzel/modules/system/daemon/_service.py",
        "src/heinzel/modules/system/config/_reveal.py",
        "src/heinzel/modules/system/updater/_update_channels.py",
        "src/heinzel/kernel/_kernel.py",
        "src/heinzel/testing/__init__.py",
        "Makefile",
        "pyproject.toml",
        "uv.lock",
        "tests/integration/apple_meeting_cards_test.py",
        "tests/e2e/notifier_instances_test.py",
        "tests/fixtures/apple_debug_build.py",
    ):
        assert _macos("docs/guide/start.md", path), path
    assert _macos("tests/unit/modules/config_reveal_test.py"), "a test that applies the marker"
    assert _macos(), "an empty change fails closed"


def test_changes_that_cannot_reach_macos_behaviour_skip_the_macos_jobs():
    for path in (
        "src/heinzel/modules/ai/__init__.py",
        "src/heinzel/modules/heinzel/_activity.py",
        "web/src/App.tsx",
        "tests/integration/chat_test.py",
        "tests/unit/ci_test.py",  # names the marker in strings but does not apply it
    ):
        assert not _macos(path), path


def test_every_macos_specific_test_and_native_source_selects_the_macos_jobs():
    # Independent inventory probe: the files that apply the marker, and the sources named after native behaviour.
    tracked = subprocess.run(
        ["git", "ls-files", "tests", "src"], cwd=ROOT, capture_output=True, text=True, check=True, timeout=scaled(30)
    ).stdout.split()
    marked = [p for p in tracked if p.endswith(".py") and "mark.macos_specific" in (ROOT / p).read_text("utf-8")]
    native = [p for p in tracked if re.search(r"macos|notif|launchd|daemon|reveal|apple", p) and p.startswith("src/")]
    assert marked
    assert native
    assert [p for p in marked + native if not _macos(p)] == []


def test_ci_asks_the_macos_selector_for_ordinary_pull_requests_only():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert 'python3 -I scripts/contexts.py macos 2>/dev/null)" = macos=false ]' in workflow


# PR #1148 changed one attention service and its test, yet ran every macOS job and the upgrade lane: the services
# context was listed whole. Only its install, desktop update and composition files reach an upgrade or the Mac.
PR_1148 = ("src/heinzel/services/core/_attention.py", "tests/unit/modules/attention_plan_test.py")


def _apple(*changed):
    return contexts.apple_needed(CONFIG, list(changed))[0]


def test_pr_1148_selects_no_macos_job_and_no_upgrade_lane():
    assert not _macos(*PR_1148)
    assert not _upgrade(*PR_1148)
    assert not _apple(*PR_1148)
    for path in (
        "src/heinzel/services/session/_chat_services.py",
        "src/heinzel/services/ai/_usage.py",
        "src/heinzel/services/core/_jobs.py",
    ):
        assert not _macos(path), path
        assert not _upgrade(path), path
    # Its font containment check resolves paths (/var is /private/var on a Mac): the Mac job, not the upgrade lane.
    assert _macos("src/heinzel/services/look/_themes.py")
    assert not _upgrade("src/heinzel/services/look/_themes.py")


def test_the_services_that_reach_an_upgrade_or_the_mac_still_select_their_jobs():
    for path in (
        "src/heinzel/services/__init__.py",
        "src/heinzel/services/core/__init__.py",
        "src/heinzel/services/core/_composition.py",
        "src/heinzel/services/core/_desktop_update_promise.py",
        "src/heinzel/services/install/_installation.py",
    ):
        assert _upgrade(path), path
    for path in (
        "src/heinzel/services/core/_desktop_app.py",
        "src/heinzel/services/install/_uv_locate.py",
        "src/heinzel/services/session/_session_io.py",
    ):
        assert _macos(path), path


def test_every_service_with_a_macos_branch_selects_the_macos_jobs():
    # Independent inventory probe: a services file that branches on the platform or names macOS.
    services = [p for p in FILES if p.startswith("src/heinzel/services/") and p.endswith(".py")]
    branching = [p for p in services if re.search(r"darwin|macOS|launchctl", (ROOT / p).read_text("utf-8"))]
    assert branching
    assert [p for p in branching if not _macos(p)] == []


def test_the_apple_build_runs_only_for_the_native_apps_and_their_ci_files():
    for path in (
        "apple/App/HeinzelApp.swift",
        "desktop/package.json",
        "src/heinzel/modules/system/notify/macos/Info.plist",
        "scripts/notifier.py",
        "scripts/check_apple_ci.py",
        "tests/integration/apple_activity_catalog_test.py",
        "tests/fixtures/apple_debug_build.py",
        "Makefile",
        ".github/workflows/ci.yml",
        ".github/actions/setup-uv/action.yml",
    ):
        assert _apple("docs/guide/start.md", path), path
    for path in (
        "src/heinzel/kernel/_kernel.py",
        "src/heinzel/modules/system/daemon/_service.py",
        "src/heinzel/modules/system/notify/_native.py",
        "web/src/App.tsx",
        "pyproject.toml",
        "tests/unit/modules/config_reveal_test.py",
    ):
        assert not _apple(path), path
    assert _apple(), "an empty change fails closed"


def test_ci_asks_the_apple_selector_and_fails_closed():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert 'python3 -I scripts/contexts.py apple 2>/dev/null)" = apple=false ]' in workflow
    assert "apple_build=true" in workflow  # no answer from the selector keeps the job


@pytest.mark.parametrize(
    "path",
    [
        "brand/new/thing.py",
        "src/heinzel/modules/brand_new/_thing.py",
        "src/heinzel/modules/ai/_removed_file.py",
        "scripts/build.py",
        "scripts/release_chain.py",
        ".github/workflows/publish.yml",
        ".github/dependabot.yml",
        "web/package.json",
        "web/pnpm-lock.yaml",
        "hatch_build.py",
        "tests/fixtures/ci/macos_sessions.toml",
        "release/pins.toml",
    ],
)
def test_unknown_new_removed_ci_build_and_dependency_paths_run_the_mac(path):
    """Owner decision 2026-12-12: only a clearly platform-neutral change skips the Mac on a pull request."""
    assert _macos("docs/guide/start.md", path)


@pytest.mark.parametrize(
    "path",
    [
        "docs/guide/start.md",
        "README.md",
        "mkdocs.yml",
        "web/src/App.tsx",
        "web/e2e/mobile-responsive.mjs",
        "desktop/src/main.js",
        "agent-skills/.claude-plugin/plugin.json",
        "src/heinzel/modules/ai/__init__.py",
        "tests/integration/chat_test.py",
    ],
)
def test_clearly_platform_neutral_changes_skip_the_macos_specific_job(path):
    assert not _macos(path)


@pytest.mark.parametrize(
    ("path", "source", "neutral"),
    [
        ("src/heinzel/modules/ai/x.py", "def add(a, b):\n    return a + b\n", True),
        ("src/heinzel/modules/ai/x.py", "import subprocess\n", False),
        ("src/heinzel/modules/ai/x.py", "if sys.platform == 'win32':\n    pass\n", False),
        ("src/heinzel/modules/ai/x.py", "# Differs on macOS.\n", False),
        ("tests/unit/x_test.py", "name = 'macOS-specific tests'\n", True),
        ("tests/unit/x_test.py", "@pytest.mark.skipif(sys.platform != 'darwin', reason='mac')\n", False),
        ("tests/unit/x_test.py", "    if platform.system() == 'Darwin':\n", False),
        ("src/heinzel/modules/ai/x.py", "os.kill(pid, 0)\n", False),
        ("src/heinzel/modules/ai/x.py", "os.killpg(group, 15)\n", False),
        ("src/heinzel/modules/ai/x.py", "os.execv(path, argv)\n", False),
        ("src/heinzel/modules/ai/x.py", "home = Path('~').expanduser()\n", False),
        ("src/heinzel/modules/ai/x.py", "base = Path.home() / '.heinzel'\n", False),
        ("src/heinzel/modules/ai/x.py", "scratch = tempfile.gettempdir()\n", False),
        ("src/heinzel/modules/ai/x.py", "os.replace(new, old)\n", False),
        ("src/heinzel/modules/ai/x.py", "fd = os.open(path, os.O_NOFOLLOW)\n", False),
        ("src/heinzel/modules/ai/x.py", "os.fsync(fd)\n", False),
        ("src/heinzel/modules/ai/x.py", "os.fchmod(fd, 0o600)\n", False),
        ("src/heinzel/modules/ai/x.py", "os.lstat(path)\n", False),
        ("src/heinzel/modules/ai/x.py", "os.scandir(root)\n", False),
        ("src/heinzel/modules/ai/x.py", "os.unlink(path)\n", False),
        ("src/heinzel/modules/ai/x.py", "os.getuid()\n", False),
        ("src/heinzel/modules/ai/x.py", "os.environ['HOME']\n", False),
        ("src/heinzel/modules/ai/x.py", "real = path.resolve()\n", False),
        ("src/heinzel/modules/ai/x.py", "real = path.resolve(strict=True)\n", False),
        ("src/heinzel/modules/ai/x.py", "log = kernel.resolve(UsageLog)\n", True),  # dependency lookup, not a path
        ("src/heinzel/modules/ai/x.py", "os.path.realpath(path)\n", False),
        ("src/heinzel/modules/ai/x.py", "path.is_symlink()\n", False),
        ("src/heinzel/modules/ai/x.py", "name.casefold()\n", True),  # names, not paths: PR 1148 stays off the Mac
        ("src/heinzel/modules/ai/x.py", "import unicodedata\n", False),
        ("src/heinzel/modules/ai/x.py", "import tarfile\n", False),
        ("src/heinzel/modules/ai/x.py", "import zipfile\n", False),
        ("src/heinzel/modules/ai/x.py", "import shutil\n", False),
        ("src/heinzel/modules/ai/x.py", "import selectors\n", False),
        ("src/heinzel/modules/ai/x.py", "import multiprocessing\n", False),
        ("src/heinzel/modules/ai/x.py", "import pty\n", False),
        ("src/heinzel/modules/ai/x.py", "import termios\n", False),
        ("src/heinzel/modules/ai/x.py", "skill = 'os.path.join of names'\n", True),
    ],
)
def test_python_is_neutral_only_when_it_names_nothing_platform_bound(tmp_path, path, source, neutral):
    (tmp_path / path).parent.mkdir(parents=True)
    (tmp_path / path).write_text(source, encoding="utf-8")
    assert contexts.platform_neutral(CONFIG, path, tmp_path) is neutral


def test_the_apple_build_runs_for_unknown_paths_and_skips_what_it_never_builds():
    assert _apple("brand/new/thing.swift")
    assert _apple("release/pins.toml")
    for path in ("uv.lock", "copier.yml", "scripts/build.py", ".github/workflows/publish.yml", "template/Makefile"):
        assert not _apple(path), path


@pytest.mark.parametrize(
    ("source", "selected"),
    [("def stamp(text):\n    return text.strip()\n", False), ("import subprocess\n", True)],
)
def test_head_kit_and_system_core_files_select_the_macos_job_by_what_they_name(tmp_path, source, selected):
    """Owning a head-kit or system-core file no longer selects the Mac; naming something platform-bound does."""
    assert "head-kit" not in CONFIG["select"]["macos"]
    assert "system-core" not in CONFIG["select"]["macos"]
    for path in ("src/heinzel/heads/_release_source.py", "src/heinzel/modules/system/_service.py"):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(source, encoding="utf-8")
        assert contexts.macos_needed(CONFIG, [path], tmp_path)[0] is selected, path


def test_every_desktop_head_starts_the_macos_job_whatever_it_names(tmp_path):
    """The desktop heads unpack, install and report the app: a path rule, not the content check, selects them."""
    for name in ("_desktop_archive.py", "_desktop_log.py", "_desktop_report.py"):
        path = f"src/heinzel/heads/{name}"
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("def stamp(text):\n    return text\n", encoding="utf-8")
        assert contexts.macos_needed(CONFIG, [path], tmp_path)[0], path


def test_every_mac_relevant_path_starts_a_mac_job():
    """What the Mac cells call Mac-relevant always starts a Mac job: the two lists cannot drift apart."""
    tracked = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True, timeout=scaled(30)
    ).stdout.split()
    select = CONFIG["select"]
    relevant = [p for p in tracked if contexts.matches(p, select["mac_python_paths"] + select["apple_paths"])]
    assert len(relevant) > 100
    silent = [
        p for p in relevant if not contexts.macos_needed(CONFIG, [p])[0] and not contexts.apple_needed(CONFIG, [p])[0]
    ]
    assert not silent
