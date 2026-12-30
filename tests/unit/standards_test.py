"""Standards the maintainers set that no off-the-shelf linter checks (skill `codify` adds them here).

Each check comes with a test that feeds it a violation, so a check that silently stops matching fails too.
"""

import ast
import gzip
import importlib.util
import os
import re
import subprocess
import tomllib
from pathlib import Path
from types import ModuleType
from typing import get_origin

import pytest
import yaml
from packaging.requirements import Requirement

from heinzel import Kernel, Module, OperationLet
from heinzel.kernel import env_prefix
from heinzel.testing import process_hang

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = REPO / "template"
CODE = [*REPO.glob("src/**/*.py"), *REPO.glob("scripts/*.py"),
        *REPO.glob("tests/**/*.py"), *REPO.glob(".claude/hooks/*.py"),
        *REPO.glob("template/**/*.py"), *REPO.glob("template/**/*.py.jinja")]  # fmt: skip
BLOCKING = {"run", "check_call", "check_output", "call"}
EXEMPT = "interactive: no timeout"
PLACEHOLDER = re.compile(r"\[\[.*?\]\]|\[%.*?%\]")  # the template's copier variables and blocks


def python_source(path: Path) -> str:
    """A Python file's source; a template's placeholders become an identifier, so it parses."""
    source = path.read_text(encoding="utf-8")
    return PLACEHOLDER.sub("placeholder", source) if path.suffix == ".jinja" else source


def test_template_placeholders_become_identifiers(tmp_path):
    path = tmp_path / "x.py.jinja"
    path.write_text('from [[ package_name ]] import a\nURL = "x/[[ owner ]]/y"\n[% if x %]\n', encoding="utf-8")
    assert python_source(path) == 'from placeholder import a\nURL = "x/placeholder/y"\nplaceholder\n'


def calls_without_timeout(source: str) -> list[int]:
    """Lines of `subprocess.<blocking>(...)` calls that pass no `timeout=` and aren't marked as interactive."""
    lines = source.splitlines()
    return [
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in BLOCKING
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "subprocess"
        and not any(keyword.arg in {"timeout", None} for keyword in node.keywords)
        and EXEMPT not in lines[node.lineno - 1]
    ]


def test_finds_calls_without_timeout():
    source = "import subprocess\nsubprocess.run(['ls'])\nsubprocess.run(['ls'], timeout=5)\nsubprocess.run(**kw)\n"
    assert calls_without_timeout(source) == [2]


@pytest.mark.parametrize("path", CODE, ids=lambda p: str(p.relative_to(REPO)))
def test_every_subprocess_call_has_a_timeout(path):
    """Nothing may hang forever on a stuck command; interactive commands say so on the call's line."""
    assert calls_without_timeout(python_source(path)) == [], f"add timeout= or `# {EXEMPT}`"


SYSTEM_BINARY = re.compile(r"""\bcopy(?:file|2|)\(\s*["'](?:/usr)?/s?bin/""")
"""A test that copies a macOS system binary to run it: launch constraints kill the copy and macOS shows a "damaged
app" dialog on the person's screen. Link to it instead; the binary then runs where it lives."""


def test_finds_copied_system_binaries():
    assert SYSTEM_BINARY.search('shutil.copyfile("/bin/sleep", target)')
    assert SYSTEM_BINARY.search("shutil.copy2('/usr/bin/true', target)")
    assert not SYSTEM_BINARY.search('target.symlink_to("/bin/sleep")')


@pytest.mark.parametrize("path", sorted(REPO.glob("tests/**/*.py")), ids=lambda p: str(p.relative_to(REPO)))
def test_tests_never_copy_a_system_binary(path):
    """Copies of platform binaries are killed by macOS with a dialog on the desktop; link to the original."""
    if path == Path(__file__).resolve():
        return
    assert not SYSTEM_BINARY.search(path.read_text(encoding="utf-8")), "link to the system binary instead of copying it"


def repository_files(*pathspecs: str) -> list[str]:
    """Paths of the files git tracks or would track (not ignored ones), relative to the repository."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *pathspecs],
        cwd=REPO,
        capture_output=True,
        check=True,
        timeout=process_hang(),
    ).stdout
    paths = os.fsdecode(listed).split("\0")
    return [path for path in paths if path and not path.startswith("plugins/") and (REPO / path).is_file()]


# Template parity: plugins get the same agents, hooks, skills, workflows and scripts, unless they are core-only.

SHARED = [".claude", ".github/workflows", "scripts"]
CORE_ONLY = {  # path: why plugins don't get it
    "scripts/build_towns.py": "packs the list of towns that Core names places by; plugins ask Core for the name",
    "scripts/skill_digests.py": "makes the digests of Core's own earlier skill folders; plugins ship no hz skill",
    "scripts/ci_focus.py": "narrows Core's pull request CI to the affected tests; a plugin's suite runs whole",
    "scripts/contexts.py": "reads Core's contexts.toml and generates its import contracts; plugins have no context map",
    "scripts/preflight_standards.txt": "lists the whole-tree tests of Core; plugins carry none of those ratchets",
    "scripts/dream_bench.py": "lets a real AI dream made-up days of a Heinzel; plugins have no Heinzels and no nights",
    "scripts/skill_bench.py": "counts when a real AI makes a skill of made-up talks; plugins have no Heinzels",
    "scripts/talk_bench.py": "measures what talking costs Heinzels in Core; plugins have none",
    "scripts/judge_bench.py": "measures Core's question to a small model for the rules of tasks; plugins have none",
    "scripts/album_beats.py": "measures the beat grid of Core's soundscape album; plugins have no album",
    "scripts/acme_setup_e2e.py": "proves the core plugin catalog installs a company plugin with its required plugins",
    "scripts/check_apple_ci.py": "checks Core Apple fixture results; plugins have no Apple CI job",
    "scripts/apple_push_profiles.py": "provisions push for Core's Apple app (ADR 0176); plugins ship no Apple app",
    "scripts/ci_changed_paths.py": "compares Git endpoints for Core CI; plugin workflows omit the changed-path job",
    "scripts/ci_node.py": "selects Node for core's Python unit lanes; independent plugins own their CI runtime setup",
    "scripts/plugins_browser.py": "tests Core's own wheel against the standard app's plugins before a merge",
    "scripts/browser_image.py": "chooses Core's browser-lane job container (bead 08jv0); plugins install on the runner",
    ".github/workflows/browser-image.yml": "builds Core's browser-lane job container on main; plugins have none",
    "scripts/bounded_attempt.py": "bounds the first apt attempt of Core's browser CI hosts; plugins omit that setup",
    "scripts/ubuntu_browser_mirror.conf": "limits APT sources on Core browser CI hosts; plugins omit that setup",
    "scripts/ubuntu_browser_mirror.mk": "runs the Core browser CI mirror helper; plugin workflows omit that setup",
    "scripts/ubuntu_browser_mirror.py": "validates Ubuntu sources for Core browser CI; plugins own their browser setup",
    "scripts/build.py": "prepares the core web hook and controller build group; plugin builds have no core assets",
    "scripts/release_candidate.py": "verifies full Core release-candidate CI source and exact job inventory",
    "scripts/ci_paths.py": "Core's fail-closed list of paths that are not CI, read through its release policy",
    "scripts/release_policy.json": "Core's generated release policy, read by release tooling at the checked commit",
    "scripts/release_policy.py": "derives Core's release policy manifest from its workflow, recorder and lanes",
    "scripts/main_schedule_policy.py": "publishes Core's scheduled main workload contract from its own ci.yml",
    "scripts/main_schedule_policy.json": "Core's generated scheduled main workload contract, read by sm",
    "scripts/main_schedule_policy.md": "documents Core's scheduled main workload contract",
    "scripts/site_vendor.py": "vendors the Core site's catalog screenshots from pinned plugin checkouts",
    "scripts/lane_costs.py": "measures Core's integration lanes; plugin CI runs its integration tests in one session",
    "scripts/perf_bench.py": "measures the core's own start, web server and background service; a plugin ships none",
    "scripts/main_batch.py": "validates only the core repository merge queue; plugin CI has no batch admissions",
    "scripts/quarantine.py": "reads core's tests/quarantine.toml for its non-blocking lane; plugin CI has no registry",
    "scripts/merge_gate.py": "judges a public repo's SonarCloud project; a new plugin has none until it is set up",
    "scripts/merge_gate.py.lock": "the lock of scripts/merge_gate.py, which plugins don't get by default",
    "scripts/coverage_floor.py": "judges Core's in-run coverage floor; the plugin workflow keeps its own coverage job",
    "scripts/sonar_scan.py": "starts Core's SonarCloud scan in CI; a new plugin has no Sonar project yet",
    "scripts/sonar_gate.py": "waits for Core's SonarCloud quality gate in CI; a new plugin has no Sonar project yet",
    "scripts/linux_refused.py": "spares Core's own few Macs; a plugin's Mac jobs run on GitHub's",
    "scripts/fetch_history.py": "spares Core's checkouts its hundreds of branches; a plugin's repository comes whole",
    "scripts/sonar_ratings.py": "judges Core's SonarCloud project ratings in CI; a new plugin has no Sonar project yet",
    "scripts/site_characters.mjs": "draws product-site guides from core artwork; standalone plugins own their art",
    "scripts/site_catalog.py": "public product website aggregation, never a standalone plugin build (ADR 0098)",
    "scripts/adr_index.py": "renders the core ADR index and pages; plugins have no ADRs",
    "scripts/site_pages.py": "renders the product's public ecosystem catalog, not plugin-owned docs (ADR 0098)",
    "scripts/design_tokens.py": "keeps the core app's default theme and its product site on one token file",
    "scripts/design_check.py": "checks computed styles of the core app and product site against design/tokens.json",
    "scripts/site_house.py": "draws how the core works for the core product website (ADR 0098)",
    "scripts/site_check.py": "accepts the core product website with its locked web axe tooling (ADR 0098)",
    "scripts/check_docs.py": "checks the core's documents and UI copy; plugins keep their own docs tooling",
    "scripts/site_privacy.py": "lists the hosts the core product website may contact for its check (ADR 0098)",
    ".github/workflows/pypi.yml": "publishes only the registered core project with its trusted publisher (ADR 0079)",
    ".github/workflows/release-chain.yml": "runs the Core release end to end; plugins release through release.yml",
    ".github/workflows/release-control.yml": "operator acts on one Core release (ADR 0172); plugins have none",
    ".github/workflows/release-ios.yml": "signs and uploads the Core iOS apps (ADR 0172); plugins ship no apps",
    ".github/workflows/release-rerun.yml": "reruns a Core release-candidate run (ADR 0172); plugins have no candidate",
    "scripts/apple_devid_profiles.py": "provisions the Core apps' Developer ID profiles; plugins ship no apps",
    "scripts/release_control.py": "the steps of release-control.yml for one Core release (ADR 0172)",
    "scripts/release_rerun.py": "the steps of release-rerun.yml for Core's release candidate (ADR 0172)",
    "scripts/release_retag.py": "moves a Core release tag under release control (ADR 0172)",
    "scripts/release_signing_policy.py": "Core's app signing and entitlement policy (ADR 0172); plugins ship no apps",
    "scripts/release_status.py": "reports one Core release's state for release control (ADR 0172)",
    "scripts/release_testflight.py": "uploads the Core iOS apps to TestFlight (ADR 0172); plugins ship no apps",
    ".github/workflows/release-tail.yml": "the tail run of one Core release (release-chain.yml); plugins have none",
    ".github/workflows/release-freeze.yml": "freezes Core's main for its release candidate; plugins have no candidate",
    "scripts/release_base.py": "chooses the base of Core's release candidates (ADR 0114), which plugins don't cut",
    "scripts/release_feed.py": "writes the signed file of Core's Beta and Dev (ADR 0114); plugins have no channels",
    ".github/workflows/moved-clock.yml": "runs Core's own suite some days ahead; a plugin's suite is small",
    "scripts/moved_clock.py": "moves the clock for that run of Core's suite",
    ".github/workflows/pr-text.yml": "wants the sentence hz shows as What's new; a plugin has no such screen",
    "scripts/changelog_news.py": "writes Core's What is new from pull requests; a plugin's changelog has none",
    "scripts/what_is_new.toml": "sentences for Core's own merged pull requests",
    ".github/workflows/release-page.yml": "keeps Core's release page fit for installed hz versions; plugins need none",
    ".github/workflows/channel-file.yml": "signs and publishes that file for Core (ADR 0114); plugins have none",
    ".github/workflows/accept-build.yml": "accepts one Core build for the channel Dev; plugins have no channels",
    ".github/workflows/stable-update.yml": "updates a clean Mac from Core's Stable and back; plugins have none",
    "scripts/acceptance/stable_update.py": "the proof that workflow runs on its Mac; plugins ship no app",
    "scripts/release_performance.py": "measures a Core candidate beside Stable; plugins have no candidate",
    "scripts/release_page.py": "keeps Core's release page fit for installed hz versions; plugins have no candidates",
    "scripts/release_promote.py": "makes a Core candidate the Stable release (ADR 0114); plugins have no candidate",
    ".github/workflows/promote.yml": "promotes one Core candidate to Stable (ADR 0114); plugins have no candidate",
    "scripts/release_stage.py": "tells Core's candidates from its releases (ADR 0114); a plugin's tag is a release",
    "scripts/release_cut.py": "cuts Core's release candidates on release branches (ADR 0114); plugins cut none",
    ".github/workflows/candidate.yml": "cuts one Core release candidate on its release branch (ADR 0114)",
    "scripts/release_chain.py": "the steps of Core's release chain (release-chain.yml), which plugins don't get",
    "scripts/integration_changelog.py": "writes a Core integration pull request's body; plugins have none",
    "scripts/release_latest.py": "binds deferred Latest to Core's release chain; plugins publish independently",
    ".github/workflows/dev-build.yml": "builds Core's channel Dev from its green main (ADR 0114)",
    "scripts/check_confidentiality.py.lock": "locks the term scan for the Dev builds (ADR 0114)",
    "scripts/dev_build.py": "decides, stamps and tidies the core's builds for Dev (ADR 0114)",
    "scripts/pypi_release.py": "verifies core-only PyPI identity and browser/notifier payloads (ADR 0079)",
    ".github/workflows/fuzz.yml": "fuzzes Heinzelmännchen's contract parser (fuzz/); plugins have no fuzz targets",
    ".claude/skills/codify/SKILL.md": "adds checks to Heinzelmännchen's standards_test.py; plugins inherit them",
    ".claude/skills/scaffold-plugin/SKILL.md": "creates plugins; a plugin updates itself with update-template",
    "scripts/attributions.py": "writes ATTRIBUTIONS.md of the core and its web app; plugins bundle nothing",
    "scripts/demo_tape.py": "assembles the README demo from the core intro and its modules' snippets",
    "scripts/generate_docs.py": "generates Heinzelmännchen's CLI, MCP, module and configuration reference",
    "scripts/mac_helpers.py": "builds the core's small Swift programs for the Mac (ADR 0230); plugins have none",
    "scripts/notifier.py": "builds Heinzel Notifier, the core's macOS notifier app (ADR 0043); plugins have none",
    "scripts/terminal_art.py": "draws Heinzelmännchen for the terminal from the web app's drawing; plugins bring none",
    "scripts/sync_template.py": "generates the template from Heinzelmännchen's files",
    "scripts/template-test.sh": "renders and checks the template",
    "scripts/starter-test.py": "core SDK compatibility job exercises fresh standalone and collection authors",
    "scripts/ship.py": "the golden path for small changes in Heinzelmännchen's own worktrees (docs/dev/SHIP_SMALL.md)",
    ".claude/skills/ship-small/SKILL.md": "drives scripts/ship.py, which plugins don't get",
    "scripts/scoped_checks.py": "routes Core-root checks; owning and governed plugins already check their own project",
    "scripts/mixed_scope.py": "supports Core-root mixed push checks; plugins run their own checks",
    "scripts/related_tests.py": "maps the core pre-push diff to its related unit tests; plugins run their own",
    "scripts/template_pyproject_head.toml.tmpl": "input of sync_template.py",
    "scripts/review_tier.py": "picks the source review tier of a core change from its paths; plugins have none",
    "scripts/review.sh": "dispatches the core's protected source review (`make review`); plugins have none",
    "scripts/source_review.py.lock": "locks that script for the review workflow",
    "scripts/review_tier.py.lock": "locks the tier decision for the review command",
    "scripts/source_review.py": "guard and runner of the core's protected source review workflow; plugins have none",
    "scripts/review_history.py": "checks prior attempts of the Core-only Gate review workflow",
    ".github/workflows/source-review.yml": "runs only on the core's protected review ref, with its own secret",
    "scripts/web.py": "the web head's typed client and dev server (web/, ADR 0039); plugins bring no UI",
    "scripts/web_build.py": "runs and builds the web head's app (web/, ADR 0039); plugins bring no UI",
    ".github/workflows/acceptance.yml": "installs the published core with the public commands on hosted runners",
    "scripts/acceptance/README.md": "documents the core's public installer acceptance harness",
    "scripts/acceptance/run_acceptance.py": "public installer acceptance of the published core; plugins have none",
    "scripts/prepare_release_ui.py": "checks the Core app CLI for its acceptance harness; plugins have neither",
    "scripts/price_freshness.py": "gates a Core release on Core's AI price table; plugins ship no price table",
    ".github/workflows/focused-job.yml": "dispatched diagnostic of one core test selection on one hosted runner",
    "scripts/focused_job.py": "validates and runs the core focused-job workflow's selection; plugins have none",
    "scripts/affected.py": "maps affected Core production, test and browser paths for scope review",
    "scripts/ci_workload.py": "plans Core focused scopes and canonical full release candidates",
    "scripts/focused_plan.py": "resolves the Core's administrator-reviewed focused workflow selection",
    "scripts/focused_coverage.py": "produces and validates Core scoped coverage evidence",
    "scripts/focused_coverage.py.lock": "pins the Core scoped coverage producer environment",
    "scripts/focused_gate.py": "verifies exact Core focused workflow results from a protected checkout",
    "scripts/focused_gate.py.lock": "pins the Core scoped coverage judge environment",
    "scripts/template_coverage.yml.tmpl": "Core-only input to the template workflow generator",
    ".github/workflows/acceptance-sharded.yml": "manual hosted-VM acceptance study, separate from release acceptance",
    "scripts/release_apps.py": "promotes the core's candidate-built macOS apps in Publish; plugins have none",
    "scripts/acceptance/reduce.py": "fails closed on incomplete or mixed acceptance shards and writes the receipt",
    ".github/workflows/acceptance-scenario.yml": "advisory end-to-end upgrade scenario of the published core",
    "scripts/acceptance/scenario.py": "the core's end-to-end upgrade scenario on hosted runners; plugins have none",
    ".github/workflows/channel-proof.yml": "changes the channel of a published Core; plugins have no channels",
    "scripts/acceptance/channels.py": "the proof that workflow runs; plugins have no channels",
    "scripts/acceptance/summary.py": "summarizes the acceptance harness's result.json for a job summary",
    "scripts/acceptance/vendor/artifact_provenance.py": "hash-pinned reviewed copy the acceptance harness loads",
    "scripts/acceptance/vendor/guardian.py": "hash-pinned reviewed copy the acceptance harness loads",
}


def _load(path: Path) -> ModuleType:
    """A script that isn't on the import path, as a module."""
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _generated() -> set[Path]:
    """The template files scripts/sync_template.py derives from Heinzelmännchen's."""
    return set(_load(REPO / "scripts" / "sync_template.py").GENERATED)


GENERATED = _generated()
SHARED_FILES = sorted(repository_files(*(f"{directory}/" for directory in SHARED)))


def parity_problem(path: str, generated: set[Path]) -> str | None:
    """Why the template lacks a shared file, or has one that is core-only; None when it is right."""
    counterpart = TEMPLATE / path
    jinja = counterpart.with_name(counterpart.name + ".jinja")
    if path in CORE_ONLY:
        present = counterpart.exists() or jinja.exists() or counterpart in generated
        return "core-only, but in the template" if present else None
    if counterpart.is_symlink():
        return None if counterpart.resolve() == (REPO / path).resolve() else "symlink points elsewhere"
    if counterpart in generated or jinja.exists():
        return None
    return "symlink it into template/ (or generate it), or add it to CORE_ONLY with the reason"


def test_template_locks_the_reviewed_pyyaml():
    """A fresh plugin lock resolves the PyYAML the bootstrap reviewed, named once in src/heinzel/bootstrap_pyyaml.py;
    the starter carries a copy this test keeps equal."""
    reviewed = re.search(r'(?m)^VERSION = "([^"]+)"$', (REPO / "src/heinzel/bootstrap_pyyaml.py").read_text())
    assert reviewed is not None
    for source in (TEMPLATE / "pyproject.toml.jinja", REPO / "starter" / "pyproject.toml.jinja"):
        rendered = source.read_text(encoding="utf-8")
        assert f'constraint-dependencies = ["pyyaml=={reviewed.group(1)}"]' in rendered, source
    starter = (REPO / "starter" / "pyproject.toml.jinja").read_text(encoding="utf-8")
    assert f'"pyyaml=={reviewed.group(1)}"]' in starter.split("[dependency-groups]")[1].split("\n\n")[0]


def test_finds_parity_problems():
    assert parity_problem(".claude/hooks/missing_hook.py", set()) is not None
    assert parity_problem("scripts/sync_template.py", set()) is None
    assert parity_problem("scripts/sync_template.py", {TEMPLATE / "scripts/sync_template.py"}) is not None
    assert parity_problem(".claude/skills/release/SKILL.md", set()) is None  # rendered from SKILL.md.jinja


@pytest.mark.parametrize("path", SHARED_FILES)
def test_shared_files_reach_plugins_through_the_template(path):
    """A scaffolded plugin ships every agent, hook, skill, workflow and script, or CORE_ONLY says why not."""
    assert parity_problem(path, GENERATED) is None, parity_problem(path, GENERATED)


def test_core_only_files_exist():
    assert [path for path in CORE_ONLY if not (REPO / path).is_file()] == [], "remove stale CORE_ONLY entries"


def test_tests_may_use_fake_tokens_in_heinzel_and_in_plugins():
    """Plugin tests hand fake tokens to adapters; a plugin that ignores S105/S106 in its own pyproject loses that to
    `make update-template`, so the rule lives in the template, which sync_template.py derives from ours."""
    core = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    ignored = core["tool"]["ruff"]["lint"]["per-file-ignores"]["**/tests/**/*.py"]
    template = (TEMPLATE / "pyproject.toml.jinja").read_text(encoding="utf-8")
    block = re.search(r'^"\*\*/tests/\*\*/\*\.py" = \[(.*?)^\]', template, re.MULTILINE | re.DOTALL)
    assert block
    assert {"S105", "S106"} <= set(ignored)
    assert re.findall(r'^\s*"([A-Z]+\d*)"', block[1], re.MULTILINE) == ignored


# Environment variables: tests and the template use only HZ_* names that something reads.

# Start each search with a fixed literal so the regex engine can jump over unrelated text. The lookbehind checks
# the character preceding HZ_ after that prefix has matched; the variable name still begins at the H.
ENV_NAME = re.compile(r"HZ_(?<![A-Za-z0-9_]HZ_)[A-Z0-9_]+")
ENV_READS = (
    *(
        re.compile(re.escape(getter) + r"""\s*["'](HZ_[A-Z0-9_]+)""")
        for getter in ("environ.get(", "environ[", "getenv(", "ProcessInfo.processInfo.environment[")
    ),
    re.compile(r"\$\{?(HZ_[A-Z0-9_]+)"),
)
CODE_SUFFIXES = (".py", ".sh", ".jinja", ".swift")
NOT_SETTINGS = {  # names or prefixes that aren't settings of Heinzelmännchen's modules: why they are fine
    "HZ_URL": "a constant in tests/e2e/docs_test.py, not a variable",
    "HZ_TIMEOUT": "a constant of the installer (services.install._tool_commands), not a variable",
    "HZ_DISPOSABLE_NATIVE_CI": "set by ci.yml on disposable runners; the Makefile's native-CI guard reads it",
    "HZ_JOURNEY_VISIBLE": "read by the desktop browser journey scripts (desktop/e2e), which this scan doesn't parse",
    "HZ_PROFILE_": "Xcode build settings the TestFlight script writes per bundle id, not environment variables",
    "HZ_TOKEN": "a foreign MCP entry's environment in a harness-check fixture, which hz must refuse to own",
    "HZ_CREDENTIAL_": "credentials in the environment fallback, named per declared credential (ADR 0030)",
    "HZ_EXAMPLE__": "settings of the `example` module tests define",
    "HZ_A_B__": "the variable prefix of a module named `a-b`, in a test of env_prefix",
    "HZ_SYSTEM_CHANGELOG__": "the variable prefix of a nested module, in a test of env_prefix",
    "HZ_BETWEEN_KEYS": "read by `_between_keys` by the name of a constant: keys in a folder, for tests (ADR 0219)",
    "HZ_KEYCHAIN_NAME": "read by services.core._own_keychain by the name of a constant: a second hz's own entries",
    "HZ_DEV": "a development fact that keeps automatic updates off, checked by presence in a list (ADR 0116)",
    "HZ_TEST": "a development fact that keeps automatic updates off, checked by presence in a list (ADR 0116)",
}


def env_reads(text: str) -> set[str]:
    """HZ_* variables read through a literal environment lookup in Python, Swift or shell."""
    return {name for pattern in ENV_READS for name in pattern.findall(text)}


def test_finds_env_names_and_reads():
    hz = "HZ" + "_"  # split, so this file uses no names nothing reads
    text = f'setenv("{hz}X", x); os.environ.get("{hz}A"); os.getenv("{hz}B"); echo "${{{hz}C:-x}} ${hz}D"; NOT_{hz}E'
    assert set(ENV_NAME.findall(text)) == {f"{hz}X", f"{hz}A", f"{hz}B", f"{hz}C", f"{hz}D"}
    assert env_reads(text) == {f"{hz}A", f"{hz}B", f"{hz}C", f"{hz}D"}
    swift = f'ProcessInfo.processInfo.environment[\n  "{hz}F"]'
    python = f"os.environ[\t'{hz}G']"
    multiline = f"{swift}; {python}; ä{hz}H; 2{hz}I"
    assert set(ENV_NAME.findall(multiline)) == {f"{hz}F", f"{hz}G", f"{hz}H"}
    assert env_reads(multiline) == {f"{hz}F", f"{hz}G"}


def documented_setting_variables() -> set[str]:
    """The variable column of the generated configuration reference, checked against the live models below."""
    reference = (REPO / "docs" / "CONFIGURATION.md").read_text(encoding="utf-8")
    return set(re.findall(r"^\| `[^`]+` \| `([^`]+)` \|", reference, re.MULTILINE))


def test_documented_setting_variables_equal_the_registered_kernel_and_module_settings(make_kernel):
    kernel = make_kernel(builtins=True)
    actual = {
        f"{env_prefix(section)}{key.upper()}"
        for section, settings in kernel.settings_of()
        for key in type(settings).model_fields
    }
    assert documented_setting_variables() == actual


def test_tests_and_template_use_only_variables_something_reads():
    """Every variable a test or template uses is a registered setting or read literally by code."""
    known = documented_setting_variables()
    used: set[tuple[str, str]] = set()
    for path in repository_files("tests/", "template/", *(f"*{suffix}" for suffix in CODE_SUFFIXES)):
        code = path.endswith(CODE_SUFFIXES)
        tests_or_template = path.startswith(("tests/", "template/"))
        raw = (REPO / path).read_bytes()
        if b"HZ_" not in raw and raw.isascii():
            continue
        # Decode non-ASCII even without a byte match: invalid bytes may be ignored in prose, but must fail in code.
        text = raw.decode("utf-8", errors="strict" if code else "ignore")
        if code:
            known.update(env_reads(text))
        if tests_or_template:
            used.update((name, path) for name in ENV_NAME.findall(text))
    unknown = sorted(
        f"{path}: {name}" for name, path in used if name not in known and not name.startswith(tuple(NOT_SETTINGS))
    )
    assert unknown == [], "nothing reads these; use a setting's variable (see `hz system config show`)"


# Claude Code hooks: CLAUDE.md names what the Bash guard blocks, the same way for Heinzelmännchen and plugins.

GUARD_RULES = _load(REPO / ".claude" / "hooks" / "guard_bash.py").RULES
BLOCKED = re.compile(r"\bblock (.+?), and refuse", re.DOTALL)


def blocked_in(claude_md: str) -> list[str]:
    """What the hooks sentence of a CLAUDE.md says the Bash guard blocks, one entry per rule."""
    clause = BLOCKED.search(claude_md)
    assert clause, "CLAUDE.md lost its hooks sentence (`... block A, B and C, and refuse ...`)"
    return re.split(r",\s+|\s+and\s+", " ".join(clause[1].split()))


def test_finds_what_claude_md_says_is_blocked():
    text = "Hooks lint, block `--no-verify`, `--force` and pull requests\nnot targeting `main`, and refuse to end"
    assert blocked_in(text) == ["`--no-verify`", "`--force`", "pull requests not targeting `main`"]


@pytest.mark.parametrize("root", [REPO, TEMPLATE], ids=["heinzel", "template"])
def test_claude_md_names_every_bash_guard_rule(root):
    """Agents learn from CLAUDE.md what the guard stops; a rule added to guard_bash.py is named in both files."""
    blocked = blocked_in((root / "CLAUDE.md").read_text(encoding="utf-8"))
    assert len(blocked) == len(GUARD_RULES), f"name every rule of .claude/hooks/guard_bash.py: {blocked}"
    assert blocked == blocked_in((REPO / "CLAUDE.md").read_text(encoding="utf-8"))


def test_bash_guard_points_pull_requests_at_sm_ship():
    """Where sm runs, its run lock refuses make pr; a guard hint naming make pr also names sm ship (cdx9)."""
    hints = [reason for _, reason in GUARD_RULES if "make pr" in reason]
    assert hints
    assert all("sm ship WORKTREE" in reason for reason in hints), hints


# Dependencies: every declaration says which version it needs at least.

LOWER_BOUNDS = {">=", ">", "==", "~=", "==="}
PYPROJECTS = [
    REPO / "pyproject.toml",
    TEMPLATE / "pyproject.toml.jinja",
]


def _requirements(text: str) -> list[str]:
    text = re.sub(r'\[\[ "([^"]*)" \]\]', r"\1", text)  # the template's escaped [[ and [#
    data = tomllib.loads(re.sub(r"\[\[ \w+ \]\]", "1.0", text))  # its variables
    project = data.get("project", {})
    return [
        *project.get("dependencies", []),
        *(r for extra in project.get("optional-dependencies", {}).values() for r in extra),
        *(r for group in data.get("dependency-groups", {}).values() for r in group if isinstance(r, str)),
        *data.get("build-system", {}).get("requires", []),
    ]


def unbounded(requirements: list[str]) -> list[str]:
    """Requirements without a lower bound; a direct URL pins one."""
    parsed = [Requirement(r) for r in requirements]
    return [str(r) for r in parsed if not r.url and not {s.operator for s in r.specifier} & LOWER_BOUNDS]


def test_finds_unbounded_requirements():
    assert unbounded(["a", "b>=1", "c<2", "d==1", "e @ git+https://example.com/e", "f~=1.2"]) == ["a", "c<2"]


@pytest.mark.parametrize("pyproject", PYPROJECTS, ids=lambda p: str(p.relative_to(REPO)))
def test_every_dependency_has_a_lower_bound(pyproject):
    """An unbounded dependency resolves to anything, including versions the code was never tested with."""
    assert unbounded(_requirements(pyproject.read_text(encoding="utf-8"))) == []


# Modules return results and heads present them: a module writing to the terminal breaks MCP and REST.

MODULE_CODE = [*REPO.glob("src/heinzel/modules/**/*.py")]


def terminal_writes(source: str) -> list[int]:
    """Lines that use `rich.console.Console`, `sys.stdout` or `sys.stderr`."""
    lines = []
    for node in ast.walk(ast.parse(source)):
        match node:
            case ast.ImportFrom(module="rich.console", names=names) if any(a.name == "Console" for a in names):
                lines.append(node.lineno)
            case ast.ImportFrom(module="sys", names=names) if any(a.name in {"stdout", "stderr"} for a in names):
                lines.append(node.lineno)
            case ast.Attribute(value=ast.Name(id="sys"), attr="stdout" | "stderr"):
                lines.append(node.lineno)
            case ast.Attribute(value=ast.Attribute(value=ast.Name(id="rich"), attr="console"), attr="Console"):
                lines.append(node.lineno)
            case _:
                pass
    return sorted(lines)


def test_finds_terminal_writes():
    source = (
        "import sys\nimport rich.console\nfrom rich.console import Console, RenderableType\n"
        "sys.stdout.write('x')\nrich.console.Console()\nfrom sys import stderr\nsys.version_info\n"
    )
    assert terminal_writes(source) == [3, 4, 5, 6]


@pytest.mark.parametrize("path", MODULE_CODE, ids=lambda p: str(p.relative_to(REPO)))
def test_modules_never_write_to_the_terminal(path):
    assert terminal_writes(path.read_text(encoding="utf-8")) == [], "return a result; the head presents it"


# Operations: injected parameters (kernel, settings, services) first, then what the caller passes.


def injected_after_exposed(kernel: Kernel) -> list[str]:
    """Operations where a parameter the kernel injects follows one a head exposes."""
    found = []
    for record, operation in kernel.lets(OperationLet):
        parameters = operation.signature().parameters.values()
        injected = [kernel.provides(get_origin(p.annotation) or p.annotation) for p in parameters]
        if injected != sorted(injected, reverse=True):
            found.append(f"{record.qualname} {operation.name}")
    return found


def test_finds_injected_parameters_after_exposed_ones(make_kernel):
    module = Module("example", "An example.")

    @module.operation
    def greet(name: str, kernel: Kernel) -> str:
        """Greet someone."""
        return f"{name} {kernel}"

    assert injected_after_exposed(make_kernel(example=module)) == ["example greet"]


def test_injected_parameters_come_first(make_kernel):
    """Reading a signature, the dependencies come first and the interface follows, in every module and plugin."""
    assert (
        injected_after_exposed(
            make_kernel(
                builtins=True,
            )
        )
        == []
    )


# Makefiles: every target is documented in `make help` and phony; Markdown names only targets that exist.

MAKEFILES = {REPO / "Makefile": REPO, TEMPLATE / "Makefile": TEMPLATE}
# A target-specific variable (`target: export VAR := value`) adds no target: its rule line carries the help.
TARGET = re.compile(
    r"^([a-zA-Z0-9_-]+):(?!=)(?!\s*(?:export\s+|override\s+)?[A-Za-z_]\w*\s*[:+?]?=)(.*)$", re.MULTILINE
)
MAKE_IN_MARKDOWN = re.compile(r"`make ([a-z][a-z0-9-]*)")
HISTORY = ("docs/adr/", "docs/research/", "CHANGELOG.md")  # records of their time, not instructions


def makefile_problems(text: str) -> list[str]:
    """Targets without a `## help` comment or missing from .PHONY."""
    phony = {name for line in re.findall(r"^\.PHONY:(.*)$", text, re.MULTILINE) for name in line.split()}
    targets = TARGET.findall(text)
    problems = [f"{target}: no ## help" for target, rest in targets if "## " not in rest]
    return problems + [f"{target}: not .PHONY" for target, _ in targets if target not in phony]


def test_finds_makefile_problems():
    text = ".PHONY: a b\na: export V := 1\na: ## A\n\techo\nb:\n\techo\nc: ## C\n\techo\nX := 1\n"
    assert makefile_problems(text) == ["b: no ## help", "c: not .PHONY"]


@pytest.mark.parametrize("makefile", MAKEFILES, ids=lambda p: str(p.relative_to(REPO)))
def test_every_make_target_is_documented_and_phony(makefile):
    assert makefile_problems(makefile.read_text(encoding="utf-8")) == []


def _markdown(root: Path) -> list[Path]:
    """The Markdown that root's Makefile serves.

    The template's own files for the template; its shared, symlinked ones describe Heinzelmännchen. Everything else
    for Heinzelmännchen, except history (ADRs, research, changelog).
    """
    files = [REPO / p for p in repository_files() if p.endswith((".md", ".md.jinja"))]
    if root == TEMPLATE:
        return [p for p in files if p.is_relative_to(TEMPLATE) and not p.is_symlink()]
    return [
        p for p in files if not p.is_relative_to(TEMPLATE) and not p.relative_to(REPO).as_posix().startswith(HISTORY)
    ]


@pytest.mark.parametrize("makefile", MAKEFILES, ids=lambda p: str(p.relative_to(REPO)))
def test_markdown_names_only_make_targets_that_exist(makefile):
    """Heinzelmännchen's docs may name a plugin's targets (`make update-template`); the template only its own."""
    targets = {target for target, _ in TARGET.findall(makefile.read_text(encoding="utf-8"))}
    if makefile == REPO / "Makefile":
        targets |= {target for target, _ in TARGET.findall((TEMPLATE / "Makefile").read_text(encoding="utf-8"))}
        starter = next((REPO / "starter").glob("*Makefile*.jinja")).read_text(encoding="utf-8")
        targets |= {
            name
            for group in re.findall(r"(?m)^([a-z][\w-]*(?:[ \t]+[a-z][\w-]*)*):(?!=)", starter)
            for name in group.split()
        }
    missing = [
        f"{p.relative_to(REPO)}: make {target}"
        for p in _markdown(MAKEFILES[makefile])
        for target in MAKE_IN_MARKDOWN.findall(p.read_text(encoding="utf-8"))
        if target not in targets
    ]
    assert missing == []


def test_finds_make_targets_in_markdown():
    assert MAKE_IN_MARKDOWN.findall("run `make check`, `make pr TITLE=x`; make sense of `uv run`") == ["check", "pr"]


def lock_policy_valid(configuration):
    """Two generated files may be large, each with a check of its own; ordinary file limits stay unchanged.

    The lock needs its required resolver check. The list of towns is held to a limit in `system_place_test.py`.
    """
    hooks = {hook["id"]: hook for repo in configuration["repos"] for hook in repo["hooks"]}
    large, lock = hooks["check-added-large-files"], hooks.get("uv-lock", {})
    return (
        large.get("exclude") == r"^(uv\.lock|src/heinzel/modules/system/place/towns\.tsv\.xz)$"
        and not large.get("args")
        and lock.get("entry") == "uv lock --check"
        and lock.get("files") == r"^(pyproject\.toml|uv\.lock)$"
        and lock.get("pass_filenames") is False
        and lock.get("language") == "system"
    )


def test_large_generated_locks_require_resolver_validation_without_relaxing_other_file_limits():
    configuration = yaml.safe_load((REPO / ".pre-commit-config.yaml").read_text())
    assert lock_policy_valid(configuration)
    validator = next(repo for repo in configuration["repos"] if repo["repo"] == "local")["hooks"]
    validator[:] = [hook for hook in validator if hook["id"] != "uv-lock"]
    assert not lock_policy_valid(configuration)
    configuration = yaml.safe_load((REPO / ".pre-commit-config.yaml").read_text())
    configuration["repos"][0]["hooks"][0]["exclude"] = ".*"
    assert not lock_policy_valid(configuration)


def matching_toolkit_pins(pins):
    """Every authoring entry point must use the same final wheel version and exact digest."""
    pattern = (
        r"https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins/releases/download/"
        r"tools-v(?P<version>\d+\.\d+\.\d+)/heinzel_plugin_tools-(?P=version)-py3-none-any.whl"
        r"#sha256=[a-f0-9]{64}"
    )
    return bool(pins) and len(set(pins)) == 1 and all(re.fullmatch(pattern, pin) for pin in pins)


def test_standalone_commands_workflows_and_journey_pin_one_immutable_toolkit():
    starter = REPO / "starter"
    paths = [
        next(starter.glob("*Makefile*.jinja")),
        *starter.glob("*github*/workflows/*.yml.jinja"),
        REPO / ".github/workflows/release.yml",
    ]
    pins = [_load(REPO / "scripts/starter-test.py").TOOLKIT.rsplit(" ", 1)[-1]]
    pins.append(_load(REPO / "scripts/scoped_checks.py").TOOLKIT.rsplit(" ", 1)[-1])
    for path in paths:
        text = path.read_text().replace(r"\#", "#")
        match = re.search(r"https://github\.com/\S+?\.whl(?:#sha256=[a-f0-9]{64})?", text)
        assert match, path
        pins.append(match.group())
    config = yaml.safe_load((REPO / ".pre-commit-config.yaml").read_text())
    hook = next(hook for repo in config["repos"] for hook in repo["hooks"] if hook["id"] == "owning-plugin-checks")
    pins.append(hook["args"][0].rsplit(" ", 1)[-1])
    assert len(pins) == 7
    assert matching_toolkit_pins(pins)
    bootstrap = _load(REPO / "scripts/plugin_tooling.py")
    assert bootstrap.TOOLKIT.rsplit(" ", 1)[-1] == pins[0]
    requirements = (REPO / "scripts/plugin-tooling-requirements.txt").read_text().splitlines()
    entries = [line for line in requirements if line and not line.startswith("#")]
    assert len(entries) == 3
    toolkit_url, toolkit_digest = pins[0].split("#sha256=")
    assert entries[0] == f"heinzel-plugin-tools @ {toolkit_url} --hash=sha256:{toolkit_digest}"
    lock = tomllib.loads((REPO / "uv.lock").read_text())
    packages = {package["name"]: package for package in lock["package"]}
    assert {entry.split("==", 1)[0] for entry in entries[1:]} == {"packaging", "typos"}
    for entry in entries[1:]:
        requirement, *hashes = entry.split()
        assert re.fullmatch(r"(?:packaging|typos)==[0-9.]+", requirement)
        assert hashes
        assert all(re.fullmatch(r"--hash=sha256:[a-f0-9]{64}", value) for value in hashes)
        name, version = requirement.split("==")
        assert packages[name]["version"] == version
        assert {value.removeprefix("--hash=") for value in hashes} <= {
            wheel["hash"] for wheel in packages[name]["wheels"]
        }


def test_plugin_only_pushes_and_commits_use_owning_checks_instead_of_core_checks():
    config = yaml.safe_load((REPO / ".pre-commit-config.yaml").read_text())
    hooks = {hook["id"]: hook for repo in config["repos"] for hook in repo["hooks"]}
    path = "plugins/heinzel-unforeseen/src/feature.py"
    for name in ("check-fast", "mypy", "ruff-format", "ruff-check"):
        assert not hooks[name].get("always_run")
        assert re.search(hooks[name]["exclude"], path)
        assert not re.search(hooks[name]["exclude"], "src/heinzel/kernel/_kernel.py")
    owner = hooks["owning-plugin-checks"]
    assert owner["pass_filenames"] is False
    assert owner["always_run"] is True
    assert owner["args"][-2:] == ["check-changed", "--git-hook"]
    assert owner["require_serial"] is True
    assert set(owner["stages"]) == {"pre-commit", "pre-push"}


def test_core_can_release_an_unknown_source_plugin_without_core_build_or_tests():
    workflow = yaml.safe_load((REPO / ".github/workflows/release.yml").read_text())
    build = workflow["jobs"]["build"]
    commands = "\n".join(step.get("run", "") for step in build["steps"])
    assert 'hz-plugin verify-release "$PLUGIN"' in commands
    assert "make check" not in commands
    assert "make build" not in commands
    assert "pytest" not in commands
    assert workflow["jobs"]["publish"]["environment"] == "plugin-pypi"
    assert 'test "$PUBLISH" != true || test "$REF" = refs/heads/main' in commands


def test_unhashed_or_drifting_toolkit_pins_are_refused():
    base = (
        "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins/releases/download/"
        "tools-v0.1.1/heinzel_plugin_tools-0.1.1-py3-none-any.whl"
    )
    pinned = base + "#sha256=" + "a" * 64
    assert matching_toolkit_pins([pinned, pinned])
    assert not matching_toolkit_pins([base, base])
    assert not matching_toolkit_pins([pinned, pinned.replace("a" * 64, "b" * 64)])


# The working title is gone; only the ADR that chose the name and the changelog remember it.

OLD_NAME = re.compile("(?<![a-z])" + "j" + "oy" + "(?![a-z])", re.IGNORECASE)  # split, so this file doesn't match
OLD_NAME_ALLOWED = (
    "docs/adr/0016-",
    "docs/adr/README.md",  # its log of ADR edits names a hook renamed away from the working title
    "CHANGELOG.md",
)


def has_old_name(text: str) -> bool:
    # Most files contain no spelling of the name. Check word boundaries only in the few that do.
    return "j" + "oy" in text.lower() and OLD_NAME.search(text) is not None


def test_finds_the_old_name():
    text = "test_" + "j" + "oy_errors, J" + "OY, " + "j" + "oyful, enj" + "oy"
    assert OLD_NAME.findall(text) == ["j" + "oy", "J" + "OY"]
    assert has_old_name(text)
    for spelling in ("j" + "oY", "J" + "Oy"):
        assert has_old_name(f"_{spelling}-")
        assert not has_old_name(f"İ{spelling}")  # Unicode case-insensitive letter boundary, as in OLD_NAME
        assert not has_old_name(f"{spelling}less")


BINARY = (".gif", ".webp", ".mp4", ".png", ".woff2", ".jpg", ".ico")
"""Recordings and images: their bytes aren't words, and a GIF holds any three letters somewhere."""


def repository_text(path: Path) -> str:
    if path.name.endswith(".txt.gz"):
        with gzip.open(path, "rt", encoding="utf-8") as manifest:
            return manifest.read()
    return path.read_text(encoding="utf-8", errors="ignore")


def test_finds_the_old_name_in_compressed_text(tmp_path):
    path = tmp_path / "manifest.txt.gz"
    path.write_bytes(gzip.compress(b"the old " + b"j" + b"oy name"))
    assert has_old_name(repository_text(path))


def test_the_working_title_is_gone():
    found = [
        path
        for path in repository_files()
        if not path.startswith(OLD_NAME_ALLOWED)
        and (has_old_name(path) or (not path.endswith(BINARY) and has_old_name(repository_text(REPO / path))))
    ]
    assert found == [], "say Heinzelmännchen, hz or heinzel"


def test_plugins_start_at_the_version_their_release_process_knows():
    """bump-my-version's current_version must equal the [project] version, in the core and in the template."""
    for path in (REPO / "pyproject.toml", REPO / "template" / "pyproject.toml.jinja"):
        text = path.read_text(encoding="utf-8")
        project = re.search(r'^version = "([^"]+)"', text, re.MULTILINE)
        bump = re.search(r'^current_version = "([^"]+)"', text, re.MULTILINE)
        assert project, path.name
        assert bump, path.name
        assert project.group(1) == bump.group(1), path.name


def test_scripts_shared_with_the_template_render_to_their_own_bytes():
    """A `.jinja` symlink keeps Sonar from seeing a second copy; Copier must then leave its content as it is."""
    twins = [p for d in ("template/scripts", "starter/scripts") for p in (REPO / d).glob("*.jinja")]
    assert twins
    for twin in twins:
        assert twin.is_symlink(), twin
        assert not re.search(r"\[\[|\[%|\[#", twin.read_text(encoding="utf-8")), f"Copier would render {twin}"
