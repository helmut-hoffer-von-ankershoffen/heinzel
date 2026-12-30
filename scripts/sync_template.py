# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Derive the plugin template's Makefile, CI workflow and tool configuration from ours, so they never drift.

Files that are identical for Heinzelmännchen and its plugins are symlinks in template/; files that differ slightly
are generated here. Run `make template-sync` after changing Makefile, .github/workflows/ci.yml or pyproject.toml;
`make lint` fails if the template is out of date.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "template"
PYPROJECT_HEAD = ROOT / "scripts" / "template_pyproject_head.toml.tmpl"


def _plugin_test_suites(text: str) -> str:
    """Remove Core's per-host unit budgets and E2E partitions from plugin test commands."""
    # The measured budgets belong to Core's suite; plugin lanes keep the plain complete command.
    text = re.sub(
        r"PARALLEL_HOST_OS :=[^\n]*\n(?:[^\n]*\n)*?test-parallel:[^\n]*\n(?:\t[^\n]*\n)+",
        "test-parallel: ## Unit and integration tests on 4 workers (3 on macOS), "
        "stopping at the first failure; no coverage (the CI test matrix)\n"
        '\t@echo "Runner: $$(getconf _NPROCESSORS_ONLN) CPUs"\n'
        "\t$(STEPS) \"tests=uv run pytest -m '($(TEST_LEVELS)) and not perf' "
        '-n $(PARALLEL_WORKERS) -x -q --session-timeout=420 --durations=20"\n',
        text,
    )
    return re.sub(
        r"# Core E2E lanes[^\n]*\n(?:[^\n]*\n)*?test-e2e:[^\n]*\n(?:\t[^\n]*\n)+",
        "test-e2e: ## Run end-to-end tests (needs network), on 3 workers\n"
        '\t@echo "Runner: $$(getconf _NPROCESSORS_ONLN) CPUs"\n'
        '\t$(STEPS) "e2e=uv run pytest -m e2e -n 3 -q --session-timeout=600 -x"\n',
        text,
    )


def _without_quarantine(text: str) -> str:
    """The quarantine lane reads the core's tests/quarantine.toml; plugins have no registry."""
    text = text.replace(" test-quarantine quarantine-check quarantine-plan", "")
    start = text.find("\n# The quarantine lane (scripts/quarantine.py)")
    end = text.find("\ntest-browser-deps:", start)
    return text[:start] + text[end:] if 0 <= start < end else text


def _without_browser_image_targets(text: str) -> str:
    """The browser lanes' job container (bead 08jv0) is the core's: plugins keep the runner install."""
    text = text.replace(" browser-image browser-image-push browser-image-summary browser-image-pin", "")
    return re.sub(
        r"\n# The job container of the Linux browser lanes.*?\n(?=test-browser-deps:)", "\n", text, flags=re.DOTALL
    )


def _without_plugins_browser(text: str) -> str:
    """Core tests its own wheel against the standard app's plugins: a plugin has none of its own."""
    text = text.replace(" test-plugins-browser", "")
    return re.sub(r"\ntest-plugins-browser:.*?\n(?:\t.*\n)+", "\n", text)


def _without_upgrade_lane(text: str) -> str:
    """Lane B updates the published Core in place to the built wheel: plugins have no published app of their own."""
    text = text.replace(" test-upgrade", "")
    text = re.sub(r"\nUPGRADE_RECEIPT :=[^\n]*\ntest-upgrade:.*?\n(?:\t.*\n)+", "\n", text)
    text = re.sub(r"\n  upgrade:\n.*?(?=\n  [a-z-]+:)", "", text, flags=re.DOTALL)
    text = re.sub(r"(?m)^[^\n]*# Core upgrade lane(?::[^\n]*)?\n", "", text)
    text = text.replace(
        " || github.event_name == 'pull_request' && needs.changes.outputs.upgrade != 'true' && '[]'", ""
    )
    return text.replace(" && needs.changes.outputs.upgrade != 'true'", "")


def _without_desktop_recipes(text: str) -> str:
    """Drop Core desktop recipes and their phony declarations from the plugin template."""
    desktop_targets = {
        "desktop-bind-release-assets",
        "desktop-swift-admit-release",
        "desktop-swift-sign-release",
        "desktop-bind-signed-release-assets",
        "desktop-swift-package",
        "desktop-electron-test",
        "desktop-electron-sandbox",
        "desktop-electron-native",
        "desktop-browser-journey",
        "desktop-electron-package",
        "test-apple-ci",
        "build-apple-ci",
        "mac-dev",
        "build-apple-ios-ci",
        "apple-integration-prepare",  # the core's Mac app, built before the timed sessions
        "test-macos-specific",  # the core's notifier, launchd and Finder tests
        "test-macos-smoke",  # the same tests, as a pull request's macOS check
    }
    text = re.sub(
        r"(?m)^\.PHONY:.*$",
        lambda match: " ".join(name for name in match.group(0).split() if name not in desktop_targets),
        text,
    )
    desktop_recipes = "|".join(re.escape(name) for name in sorted(desktop_targets) if name.startswith("desktop-"))
    return re.sub(
        rf"(?m)^(?:{desktop_recipes}):[^\n]*\n(?:\t[^\n]*\n)*\n?",
        "",
        text,
    )


def _without_split_coverage(text: str) -> str:
    """Drop Core's four-part coverage run and its combine step; a plugin keeps `make test`."""
    text = text.replace(" test-cover coverage-combine", "")
    return re.sub(r"\n# CI measures the same suite in four jobs.*?(?=\n# TEST_LEVELS )", "", text, flags=re.DOTALL)


def makefile() -> str:
    """The Makefile without Heinzelmännchen-only targets, plus `update-template`."""
    text = (
        _without_split_coverage(
            _without_upgrade_lane(
                _without_quarantine(
                    _without_plugins_browser(
                        _without_browser_image_targets((ROOT / "Makefile").read_text(encoding="utf-8"))
                    )
                )
            )
        )
        # Core-only guards read core standards, CLI guides and E2E lane inventory.
        .replace("\t@uv run --quiet --script scripts/scoped_checks.py early-fast\n", "")
        .replace('\t@uv run --quiet --script scripts/scoped_checks.py early-preflight --base "$(BASE)"\n', "")
        .replace("\tuv run --quiet --script scripts/build.py prepare\n", "")
        .replace("uv run --quiet --script scripts/build.py sync", "uv sync --frozen --all-groups --quiet")
        .replace("uv run --quiet --script scripts/build.py", "uv build")
    )
    # Hook runner is repository tooling, not a plugin test dependency or part of its runtime closure.
    text = text.replace(
        "\t@# The hooks are shared by every worktree: install them with a uv tool prek (the locked version), never a"
        " venv's\n"
        '\t@uv tool install --quiet "$$(uv export --frozen --no-hashes --only-group test --no-emit-project'
        " | grep '^prek==')\"\n"
        '\t@"$$(NO_COLOR=1 uv tool dir --bin --color never)/prek" install',
        "\t@uv tool run --from prek==0.5.7 prek install",
    )
    text = text.replace(" template-test template-sync docs attributions fuzz demo", "")
    text = text.replace(" release clean\n", " release clean update-template preview\n", 1)
    text = text.replace(" (KEEP=dir keeps it)", "")
    text = re.sub(
        r"\n(template-test|template-sync|docs|attributions|fuzz|demo|icons|review):.*?\n(?:\t.*\n)+", "\n", text
    )
    text = re.sub(r"(?m)^(\.PHONY:.*?) (?:icons|review)\b", r"\1", text)
    text = re.sub(r"\nlinux-user-manager-proof:.*?\n(?:\t.*\n)+", "\n", text)
    text = text.replace(" linux-user-manager-proof", "")
    # Core README e2e builds its own candidate wheel; plugins have no core web/notifier assets to prepare.
    text = _plugin_test_suites(
        re.sub(r"\ne2e-prepare:.*?\n(?:\t.*\n)+", "\n", text)
        .replace(" test-e2e e2e-prepare ", " test-e2e ")
        .replace("test-e2e: e2e-prepare", "test-e2e:")
    )
    # The core's generate_docs.py writes the plugin pages with everything else; a plugin runs the builder (ADR 0082).
    text = text.replace(
        '"&docs=env -u HZ_SYSTEM_AGENT__SKILL_DIRS uv run python scripts/generate_docs.py --check"',
        '"&docs-plugins=uv run --quiet hz system plugin docs build --directory docs/plugins --check"',
    )
    text = text.replace(
        '"&docs=env -u HZ_SYSTEM_AGENT__SKILL_DIRS uv run python scripts/generate_docs.py"',
        '"&docs-plugins=uv run --quiet hz system plugin docs build --directory docs/plugins"',
    )
    # A plugin writes its pages with the builder, and has no README intro to record.
    text = text.replace(
        "docs-plugins: ## Write the page of every installed plugin into docs/plugins (ADR 0082); here part of `make "
        "docs`, which also writes the gallery\n"
        "\tenv -u HZ_SYSTEM_AGENT__SKILL_DIRS uv run python scripts/generate_docs.py",
        "docs-plugins: ## Write the page of every installed plugin into docs/plugins with "
        "`hz system plugin docs build` (ADR 0082)\n"
        "\tuv run --quiet hz system plugin docs build --directory docs/plugins",
    )
    text = text.replace(", and the README's intro; PLUGIN=name", "; PLUGIN=name")
    text = text.replace("scripts/docs_record.py --intro $(if", "scripts/docs_record.py $(if")
    # Steps only Heinzelmännchen has: import contracts, the template, demo tape, ATTRIBUTIONS.md, the release policy
    # manifest (never a last step).
    text = re.sub(
        r'\n\t\t"&?(contracts|template|demo|attributions|docs-check|design|release-policy|main-schedule-policy)=[^\n]*',
        "",
        text,
    )
    text = text.replace("uv build --all-packages", "uv build")
    text = text.replace("lint, import contracts, types, tests", "lint, types, tests")
    text = text.replace(
        "format, lint, contracts, generated files, unit tests", "format, lint, generated pages, unit tests"
    )
    text = text.replace("check with coverage, template, build", "check with coverage, build")
    text = text.replace("lint, architecture contracts and workflows", "lint and workflows")
    # Public product catalog and its browser suite are core website tooling, not plugin template dependencies.
    text = text.replace(" docs-stage-apple-association docs-catalog docs-vendor docs-site-check", "").replace(
        " design-check", ""
    )
    text = re.sub(
        r"\n(docs-stage-apple-association|docs-catalog|docs-vendor|docs-site-check|design-check):.*?\n(?:\t.*\n)+",
        "\n",
        text,
    )
    # The web head's app (web/, ADR 0039): plugins bring operations, not UI.
    text = text.replace(" web-build web-dev test-web test-site", "").replace(" web-pnpm test-browser-deps", "")
    text = re.sub(r"\n# The web head's app in web/.*?\nWEB_TESTS := [^\n]*", "", text, flags=re.DOTALL)
    text = re.sub(r"\n(web-build|web-dev|test-web|test-site|web-pnpm|test-browser-deps):.*?\n(?:\t.*\n)+", "\n", text)
    text = re.sub(r"\n\t\t\$\(WEB_LINT\) \$\(WEB_TYPES\) \\", "", text)
    text = re.sub(
        r" \$\(WEB_(LINT|TYPES|TESTS)\)"
        r"| \$\(subst &web-tests,web-tests,\$\(WEB_TESTS\)\)"
        r"|\n# Unit tests take every core[^\n]*",
        "",
        text,
    )
    text = re.sub(r'\n\t\t"&web-client=[^\n]*', "", text)
    text = re.sub(r"\n\t@\$\(WEB(_PROJECT)?\) [^\n]*", "", text)
    text = re.sub(r' "&web-vulnerabilities=[^"]*"', "", text)
    text = text.replace("@$(TOOLS) install build web", "@$(TOOLS) install")
    text = text.replace("build: web-build ## ", "build: ## ").replace("; the web app first)", ")")
    text = text.replace(" src/heinzel/heads/web/static", "")
    # The structure ratchets are tests of the core's own tree.
    text = re.sub(r"\n# Structure ratchets over the whole tree.*?(?=\ncheck-push: )", "", text, flags=re.DOTALL)
    text = text.replace("$(sort $(UNIT_TARGETS) $(wildcard $(PUSH_RATCHETS)))", "$(UNIT_TARGETS)")
    # Native process ownership belongs to the core; plugins carry neither its code nor build dependencies.
    text = text.replace(" managed-backend-setup managed-backend-static managed-backend-check", "")
    text = re.sub(
        r"\n# The managed backend has no Electron dependency;.*?\nMANAGED_TYPES := [^\n]*", "", text, flags=re.DOTALL
    )
    text = re.sub(r" \$\(MANAGED_(CHECK|TYPES)\)", "", text)
    text = text.replace("\n\t@$(MAKE) --no-print-directory managed-backend-setup", "")
    text = re.sub(
        r"\n(managed-backend-setup|managed-backend-static|managed-backend-check):.*?\n(?:\t.*\n)+", "\n", text
    )
    text = _without_desktop_recipes(text)
    # Heinzel Notifier, the core's macOS notifier app (ADR 0043): plugins have none.
    # Likewise the macOS-specific tests: the notifier, launchd service and Finder code are the core's.
    # And its small programs for the Mac (ADR 0230).
    text = re.sub(r"(?m)^(\.PHONY:.*?) notifier mac-helpers mac-helpers-shipped\b", r"\1", text)
    text = re.sub(
        r"\n(?:notifier|mac-helpers|mac-helpers-shipped|test-apple-ci|build-apple-ci|mac-dev|build-apple-ios-ci|apple-integration-prepare|test-macos-specific|test-macos-smoke)"
        r":.*?\n(?:\t.*\n)+",
        "\n",
        text,
    )
    # The terminal art is drawn from the web app's drawing: plugins have none.
    text = re.sub(r"(?m)^(\.PHONY:.*?) terminal-art\b", r"\1", text)
    text = re.sub(r"\nterminal-art:.*?\n(?:\t.*\n)+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = text.replace(
        "Build the core wheel and sdist into dist/ (the web app first)",
        "Build this plugin's wheel and sdist into dist/",
    )
    text += (
        "\n.PHONY: docs\n"
        "\ndocs: docs-plugins ## Regenerate this plugin's documentation\n"
        "\npreview: ## Launch this plugin using isolated application state\n"
        "\tuv run --no-project --script scripts/plugin_preview.py\n"
    )
    return text + (
        "\nupdate-template: ## Update this plugin to the latest Heinzelmännchen template (needs a clean working tree)\n"
        "\tuvx copier update --defaults\n"
    )


def _without_batch_admission(text: str) -> str:
    """Keep the core queue jobs out of the plugin workflow."""
    start = text.find("\n  admission:\n")
    end = text.find("\n  changes:\n", start)
    return text[:start] + text[end:] if 0 <= start < end else text


def _without_core_browser_setup(text: str) -> str:
    """Plugins have neither the core web head nor its browser dependency steps."""
    text = re.sub(
        r"\n      - name: Fetch the pinned pnpm for the browser installer\n"
        r"(?:        if: [^\n]*\n)?        run: [^\n]*\n        env:\n          GH_TOKEN: [^\n]*",
        "",
        text,
    )
    text = re.sub(
        r"\n      - name: (?:Use Ubuntu's primary archive for browser dependencies|"
        r"Select the verified alternate mirror for Ubuntu browser dependencies)\n"
        r"        if: [^\n]*\n        run: [^\n]*",
        "",
        text,
    )
    # The Ubuntu package cache of Core's browser lanes (scripts/ubuntu_browser_mirror.mk) and the install itself: each
    # step is its name line and every deeper-indented line after it, with the comment block that introduces the cache.
    text = re.sub(r"\n      # A slow Ubuntu mirror trickled[^\n]*(?:\n      # [^\n]*)*", "", text)
    steps = "|".join(
        re.escape(name)
        for name in (
            "Keep the Ubuntu packages of the browser dependencies for the cache",
            "Reuse the Ubuntu packages of the browser dependencies",
            "Check the restored Ubuntu packages against the signed index on use",
            "Install browser runtimes and host dependencies",
            "Save the Ubuntu packages of the browser dependencies",
        )
    )
    return re.sub(rf"\n      - name: (?:{steps})(?:\n        [^\n]*)*", "", text)


def _without_focused_selection(text: str) -> str:
    """The focused pull request selection (scripts/ci_focus.py) is Core's: a plugin's suite runs whole."""
    text = re.sub(r"(?ms)^ *# focused PR: begin\n.*?^ *# focused PR: end\n", "", text)
    text = re.sub(r"(?m)^ *if: [^\n]* # focused PR\n", "", text)
    text = re.sub(r"(?:needs\.changes\.outputs\.affected != 'true'|env\.SELECTED == 'true') && \((.*)\)", r"\1", text)
    return text.replace(" && needs.changes.outputs.affected != 'true'", "")


def _without_release_candidate(text: str) -> str:
    """Keep owner-Core candidate selection and source proof out of independent plugin CI."""
    # A plugin's suite fits one Linux cell; only the core outgrew it and shards by level.
    text = re.sub(
        r"\n {8}# One shard per level on Linux too:.*?\n {8}levels: \[unit-1, [^\n]*\]",
        "",
        text,
        flags=re.DOTALL,
    )
    text = text.replace(
        " && matrix.levels == 'unit-1' # a cell every pull request runs", " # a cell every pull request runs"
    )
    text = re.sub(
        r"(?m)^ {10}# Reduce contention with subprocesses and test I/O on four-CPU Linux unit runners.\n"
        r" {10}MAKEFLAGS: [^\n]*PARALLEL_WORKERS=3[^\n]*\n",
        "",
        text,
    )
    text = text.replace(
        "    timeout-minutes: 10 # setup (1 min), then one session of at most 420 s: one unit or integration lane",
        "    timeout-minutes: 10",
    )
    # Core's measured macOS e2e budget (tests/fixtures/ci/macos_sessions.toml); a plugin's suite keeps 15 minutes.
    text = text.replace(
        "    # macOS: setup and browsers, the README check and the 750 s session budget "
        "(tests/fixtures/ci/macos_sessions.toml).\n"
        "    timeout-minutes: ${{ contains(matrix.os, 'macos') && 18 || 15 }}",
        "    timeout-minutes: 15",
    )
    text = text.replace(" && needs.changes.outputs.full_ci != 'true'", "")
    text = text.replace(" && needs.changes.outputs.macos_full != 'true'", "")
    text = text.replace(" && needs.changes.outputs.full_release != 'true'", "")
    text = text.replace(" && needs.changes.outputs.full_matrix != 'true'", "")
    text = text.replace(" && needs.changes.outputs.release_only != 'true'", "")
    text = re.sub(r"(?m)^[^\n]*# Core focused release(?::[^\n]*)?\n", "", text)
    return re.sub(r"\n {2}release-candidate-source:\n.*?(?=\n {2}ci-ok:)", "", text, flags=re.DOTALL)


def _without_core_node_selection(text: str) -> str:
    """Keep independent plugin Python lanes and their existing dependency groups unchanged."""
    text = text.replace(
        "      # Unit-bearing cells need locked Node; integration-only dependency groups stay unchanged.\n"
        "      CI_NODE_GROUP_ARGUMENT: ${{ startsWith(matrix.levels, 'unit') && '--group=build' || '' }}\n",
        "",
    )
    text = text.replace(' ${CI_NODE_GROUP_ARGUMENT:+"$CI_NODE_GROUP_ARGUMENT"}', "")
    text = text.replace("--group test --group build", "--group test")
    return re.sub(
        r"\n      - name: Select the locked wheel Node without executing it\n"
        r"(?:        if: [^\n]*\n)?        run: uv run --frozen --no-sync --no-build python scripts/ci_node.py",
        "",
        text,
    )


def _without_focused_admission(text: str) -> str:
    """Keep the core's candidate-only routing out of the plugin workflow."""
    text = re.sub(r"\n  focused-tests:\n.*?(?=\n  ci-ok:)", "", text, flags=re.DOTALL)
    text = re.sub(r"\n      - name: Require successful focused workload.*", "", text, flags=re.DOTALL) + "\n"
    text = re.sub(
        r"(?m)^    if: needs\.changes\.outputs\.full_ci == 'true' && \((.*)\) # Core candidate-only$",
        r"    if: \1",
        text,
    )
    text = text.replace(" || needs.changes.outputs.focused_mode != '' # Core focused structural", "")
    text = text.replace(
        " && needs.changes.outputs.full_ci == 'true' && needs.changes.outputs.core",
        " && needs.changes.outputs.core",
    )
    text = text.replace(", focused-tests]", "]")
    return text.replace(
        "enable-cache: ${{ needs.changes.outputs.full_ci == 'true' }}\n"
        "          cache-dependency-glob: uv.lock\n"
        "          save-cache: false",
        "enable-cache: true\n"
        "          cache-dependency-glob: uv.lock\n"
        "          save-cache: ${{ github.ref == 'refs/heads/main' }} # pull requests reuse main's cache",
    )


def _without_core_coverage_floor(text: str) -> str:
    """Keep Core's in-run coverage floor and Sonar jobs out of the plugin workflow."""
    text = re.sub(r"\n  # The coverage floor, judged inside.*?(?=\n  ci-ok:)", "", text, flags=re.DOTALL)
    text = re.sub(r"(?m)^[^\n]*# Core coverage floor\n", "", text)
    return text.replace(", coverage-floor, sonar-scan, sonar-ratings, macos-main]", ", macos-main]")


def _plugin_coverage(text: str) -> str:
    """Preserve plugins' coverage badge and merge-gate protocol during Core migration."""
    start, end = text.index("  # The measured suite of a full run"), text.index("  perf:\n")
    coverage = (ROOT / "scripts" / "template_coverage.yml.tmpl").read_text().rstrip() + "\n\n"
    return text[:start] + coverage + text[end:]


def _without_main_lanes(text: str) -> str:
    """Keep the core's Linux and coalesced macOS main lanes out of the plugin workflow, which runs per commit."""
    text = re.sub(r"(?m)^    inputs:\n      lane: # main lanes[^\n]*\n(?:        [^\n]*\n)+", "", text)
    text = re.sub(r"(?m)^# main lanes:[^\n]*\n(?:# [^\n]*\n)*", "", text)
    text = text.replace(
        "  group: ${{ github.event_name == 'workflow_dispatch' && inputs.lane == 'macos' && 'ci-main-macos' || "
        "format('ci-{0}-{1}', github.workflow, github.ref == 'refs/heads/main' && github.sha || github.ref) }}",
        "  group: ci-${{ github.workflow }}-${{ github.ref == 'refs/heads/main' && github.sha || github.ref }}",
    )
    text = re.sub(r"\n  macos-main: # main lanes\n.*?(?=\n  [a-z-]+:\n)", "", text, flags=re.DOTALL)
    for lane in ("macos", "linux"):
        text = text.replace(f" && needs.changes.outputs.lane != '{lane}'", "")
    text = re.sub(r"(?m)^(    if: )\((.*)\)((?: # [^\n]*)?)$", r"\1\2\3", text)
    text = text.replace("needs.changes.outputs.lane == 'linux' && '[]' || ", "")
    text = re.sub(r"(?m)^ *- id: lane # main lanes\n(?:        [^\n]*\n)+(?= *- id: )", "", text)
    text = re.sub(r"(?m)^[^\n]*# main lanes\n", "", text)
    return text.replace(", focused-tests, macos-main]", ", focused-tests]")


def _without_homepage_routing(text: str) -> str:
    # Homepage routing belongs to Core. Remove its policy step as a complete YAML step;
    # independent plugins keep their normal lint/types workload without path guards.
    text = re.sub(r"\n      - name: Check homepage policy\n.*?(?=\n      - )", "", text, flags=re.DOTALL)
    text = re.sub(r"(?m)^        if: needs\.changes\.outputs\.homepage_only != 'true'\n", "", text)
    return text.replace(" && needs.changes.outputs.homepage_only != 'true'", "")


def _with_hosted_macos_matrices(text: str) -> str:
    """Plugins keep their macOS cells in the matrices; the core runs its Mac work in the three `macos-*` jobs."""
    cells = (
        '\'[{"os":"macos-latest","python":"3.15","levels":"unit"},'
        '{"os":"macos-latest","python":"3.15","levels":"integration"}]\''
    )
    include = (
        "        # macOS has 3 vCPU, so unit and integration run in separate cells.\n"
        "        include:\n"
        f"          ${{{{ fromJSON(github.event_name == 'pull_request' && {cells} || "
        f"github.event_name == 'schedule' && {cells} || {cells}) }}}}\n"
    )
    for old, new in (
        (
            "        python: ${{ fromJSON('[\"3.15\"]') }}\n",
            f"        python: ${{{{ fromJSON('[\"3.15\"]') }}}}\n{include}",
        ),
        ("        os: [ubuntu-24.04, ubuntu-24.04-arm]\n", "        os: [ubuntu-24.04, macos-latest]\n"),
    ):
        text = text.replace(old, new, 1)
    return re.sub(
        r"(\n  e2e:\n.*?\n        os: )\[ubuntu-24\.04\]",
        r"\1[ubuntu-24.04, macos-latest]",
        text,
        count=1,
        flags=re.DOTALL,
    )


def _without_self_hosted_mac_routing(text: str) -> str:
    """Plugin macOS jobs reach the owner's VM runners only in the owner's own repositories (owner rule 12-11).

    Core's routing expression gains `github.repository_owner == OWNER`: another author's plugin keeps the hosted
    `macos-latest`, since runners are per repository and only the owner's repositories have them.
    """
    owner = "github.repository_owner == 'helmut-hoffer-von-ankershoffen' && "
    text = re.sub(
        r"(\$\{\{ (?:matrix\.os|inputs\.os) == 'macos-latest' && )(vars\.SELF_HOSTED_MAC != 'off' && )",
        lambda m: m.group(1) + owner + m.group(2),
        text,
    )
    return re.sub(r"(\$\{\{ )(vars\.SELF_HOSTED_MAC != 'off' && )", lambda m: m.group(1) + owner + m.group(2), text)


BROWSER_IMAGE_LINES = (
    "# The browser lanes run in the pinned job container",
    "# empty value (no usable image, or the cli lane) runs the job on the runner itself",
    "container: ${{ matrix.os == 'ubuntu-24.04'",
    "# Non-empty: this lane runs in the browser image",
    "CI_BROWSER_IMAGE: ",
)
"""Lines of the e2e job that exist only for Core's browser image (bead 08jv0), by their text after the indent."""


def _without_browser_image(text: str) -> str:
    """The browser lanes' job container (bead 08jv0) is Core's: a plugin's lanes keep the runner install."""
    start = text.find("\n  # Which job container the Linux browser lanes start from")
    end = text.find("\n  e2e:\n", start)
    if 0 <= start < end:
        text = text[:start] + text[end:]
    kept = [line for line in text.split("\n") if not line.lstrip().startswith(BROWSER_IMAGE_LINES)]
    text = "\n".join(kept)
    text = text.replace("    needs: [changes, browser-image]\n", "    needs: changes\n").replace(
        ", browser-image,", ","
    )
    text = text.replace(" && env.CI_BROWSER_IMAGE == ''", "").replace("env.CI_BROWSER_IMAGE != '' && 3 || ", "")
    return text.replace(" In the\n        # browser image nothing is downloaded: 3 min.", "")


def _with_full_checkouts(text: str) -> str:
    """Core fetches only the history a job reads (scripts/fetch_history.py); a plugin's small repository comes whole."""
    return re.sub(
        r"(?m)^(        with:\n)(          persist-credentials: false\n)      - name: Fetch the history\n"
        r"(?:        if: [^\n]*\n)?        run: python3 -I scripts/fetch_history\.py[^\n]*?( #[^\n]*)?\n",
        lambda match: f"{match[1]}          fetch-depth: 0{match[3] or ''}\n{match[2]}",
        text,
    )


def ci_workflow() -> str:
    """The CI workflow without the template job; the build check looks for the plugin package."""
    text = _without_focused_admission(
        _without_main_lanes(
            _without_core_coverage_floor(
                _without_homepage_routing(
                    _without_self_hosted_mac_routing(
                        _without_focused_selection(
                            _without_browser_image(
                                (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
                            )
                        )
                    )
                )
            )
        )
    )
    # Batch admission is core queue coordination; plugins retain their complete workflow.
    text = _without_batch_admission(text)
    text = re.sub(r"(?m)^run-name:.*\n", "", text)
    text = text.replace("    needs: admission\n", "")
    text = text.replace("    if: github.event_name != 'push' || needs.admission.outputs.full != 'false'\n", "")
    text = text.replace(
        "always() && (github.event_name != 'push' || needs.admission.outputs.full != 'false')", "always()"
    )
    text = text.replace("needs: [admission, ", "needs: [")
    # Plugins have no changed-path job; preserve their existing macOS matrix.
    text = _without_upgrade_lane(_without_release_candidate(_without_core_node_selection(text)))
    text = text.replace(
        "Full PRs keep both macOS cells; main runs them in its coalesced macOS lane.",
        "PRs run the newest version; non-PR runs cover all versions.",
    )
    text = re.sub(r"\n  template:\n.*?(?=\n  build:)", "\n", text, flags=re.DOTALL)
    text = re.sub(
        r"\n      - name: Require the confidential terms\n.*?(?=\n      - run: make lint)", "", text, flags=re.DOTALL
    )
    text = text.replace(
        "        run: unzip -l dist/heinzel-[0-9]*.whl | grep -q 'heinzel/CHANGELOG.md'",
        "        run: unzip -l dist/*.whl | grep -q '[[ package_name ]]/__init__.py'",
    )
    text = text.replace("- name: Check the wheel ships the changelog", "- name: Check the wheel ships the package")
    # The web head's app (ADR 0039) and ATTRIBUTIONS.md, the notices of what it bundles: plugins have neither.
    text = re.sub(r"\n  web-tests:\n.*?(?=\n  [a-z-]+:)", "", text, flags=re.DOTALL)
    text = _without_core_node_selection(_without_core_browser_setup(text))
    text = re.sub(r"\n      - run: make managed-backend-[^\n]*(?:\n        if: [^\n]*)?", "", text)
    # Only the core daemon uses the host's user service manager; plugins ship no such probe.
    text = re.sub(
        r"\n      - name: Inspect the Linux user manager without starting services\n.*?(?=\n      - )",
        "",
        text,
        flags=re.DOTALL,
    )
    text = re.sub(r"\n      - name: Check the wheel ships the attributions\n[^\n]*", "", text)
    text = re.sub(r"\n      - name: Check the wheel ships the web app\n[^\n]*", "", text)
    # Plugins run one e2e suite per OS, so their screenshot artifact is named by the OS alone.
    text = text.replace("      - run: uv build --all-packages\n", "      - run: uv build\n").replace(
        "e2e-screenshots-${{ matrix.suite }}-${{ matrix.os }}", "e2e-screenshots-${{ matrix.os }}"
    )
    # The six Mac jobs (the Notifier of ADR 0043 among them) are the core's.
    text = re.sub(r"\n  macos-tests:\n.*?(?=\n  build:)", "\n", text, flags=re.DOTALL)
    # The Electron window and its native runtime are core-only; plugins carry no desktop app.
    text = re.sub(r"\n  electron:\n.*?(?=\n  build:)", "\n", text, flags=re.DOTALL)
    # The pull request's macOS smoke job runs the core's macOS-only tests: plugins have none.
    text = re.sub(r"\n  macos-smoke:\n.*?(?=\n  [a-z-]+:)", "\n", text, flags=re.DOTALL)
    text = text[: text.index("  site-tests:\n")] + text[text.index("  e2e:\n") :]
    text = re.sub(r"\n  changes:\n.*?(?=\n  dependency-review:)", "", text, flags=re.DOTALL)
    # The template has no changed-path job; keep the E2E matrix as is, without core-only gating.
    text = text.replace("    needs: changes\n", "")
    text = re.sub(r"(?m)^    if: .*needs\.changes\.outputs\.core[^\n]*\n", "", text)
    # Core supervised/browser partitions do not exist in plugins: keep one complete E2E job per OS.
    text = text.replace("End-to-end ${{ matrix.suite }} (", "End-to-end (")
    text = re.sub(
        r"(?m)^        # Core E2E lanes:[^\n]*\n"
        r"        suite: \[cli, supervised, web-1, web-2, web-3, web-4, web-5, web-6, web-7, web-8, web-9\]\n"
        r"|^        env:\n          # Create the CLI test venv[^\n]*\n          UV_PYTHON_PREFERENCE: [^\n]*\n",
        "",
        text,
    )
    text = text.replace("        if: matrix.suite == 'supervised' || startsWith(matrix.suite, 'web')\n", "")
    text = text.replace("make test-e2e SUITE=${{ matrix.suite }}", "make test-e2e")
    text = text.replace("    needs: macos-apps\n", "")
    text = re.sub(
        r"    if: \$\{\{ !cancelled\(\) && needs\.changes\.outputs\.full_ci == .true. "
        r"&& needs\.changes\.outputs\.core[^\n]*macos-smoke[^\n]*\n",
        "",
        text,
    )
    text = re.sub(
        r"\n      - if: needs\.macos-apps[^\n]*\n        uses: actions/download-artifact@[^\n]*"
        r"\n        with:\n          name: notifier",
        "",
        text,
    )
    text = re.sub(r"\n      - name: Unpack Heinzel Notifier into the package\n[^\n]*\n[^\n]*", "", text)
    text = re.sub(
        r"\n      - name: Check the wheel ships (?:Heinzel Notifier|the small Mac programs)\n[^\n]*\n[^\n]*", "", text
    )
    text = text.replace(
        ", macos-tests, macos-units, macos-units-second, macos-web, macos-supervised, macos-apps, macos-smoke,"
        " electron, build]",
        ", build]",
    )
    # Consumer compatibility belongs to core's public-contract release, never a plugin's own edit loop.
    text = re.sub(r"\n  (?:consumer-(?:plan|check)|plugins-browser):\n.*?(?=\n  [a-z-]+:)", "\n", text, flags=re.DOTALL)
    text = re.sub(r"\n  local-plugin-(?:plan|check):\n.*?(?=\n  [a-z-]+:)", "\n", text, flags=re.DOTALL)
    text = re.sub(r"\n  core-wheel:\n.*?(?=\n  [a-z-]+:)", "\n", text, flags=re.DOTALL)
    text = text.replace(", consumer-plan, consumer-check]", "]")
    # Removed jobs must also disappear from the stable required aggregate, irrespective of list order.
    removed = {
        "batch-full",
        "changes",
        "site-tests",
        "web-tests",
        "template",
        "macos-tests",
        "macos-units",
        "macos-units-second",
        "macos-web",
        "macos-supervised",
        "macos-apps",
        "macos-smoke",
        "electron",
        "consumer-plan",
        "consumer-check",
        "plugins-browser",
        "coverage-tests",  # Core cuts its measured suite in four; a plugin keeps one Coverage job
        "local-plugin-plan",
        "local-plugin-check",
        "core-wheel",
        "upgrade",
        "release-candidate-source",
        "quarantine-registry",
        "quarantine-plan",
        "quarantine",
    }
    text = re.sub(
        r"(?m)^    needs: \[([^\n]+)\]$",
        lambda match: (
            "    needs: ["
            + ", ".join(name.strip() for name in match[1].split(",") if name.strip() not in removed)
            + "]"
        ),
        text,
    )
    text = _with_full_checkouts(_with_hosted_macos_matrices(text)).replace("    needs: []\n", "")
    text = re.sub(r"\n# Ordinary changes and main baselines.*?\n(?=jobs:)", "\n", text, flags=re.DOTALL)
    return _plugin_coverage(text).replace(", template, build]", ", build]").replace(", changes,", ",")


def _reviewed_pyyaml() -> str:
    """The PyYAML version the bootstrap reviewed: the one place that names it is src/heinzel/bootstrap_pyyaml.py.

    Raises:
        SystemExit: The bootstrap names no reviewed VERSION.
    """
    text = (ROOT / "src" / "heinzel" / "bootstrap_pyyaml.py").read_text(encoding="utf-8")
    match = re.search(r'(?m)^VERSION = "([^"]+)"$', text)
    if match is None:
        message = "src/heinzel/bootstrap_pyyaml.py names no reviewed VERSION"
        raise SystemExit(message)
    return match.group(1)


def pyproject() -> str:
    """The plugin's project metadata plus Heinzelmännchen's dev dependencies and tool configuration."""
    source = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    dev = source[source.index("[dependency-groups]") : source.index("[build-system]")]
    dev = re.sub(
        r"(?m)^test = \[[^\n]*\]$",
        'test = ["editables>=0.5", "coverage>=7.12", "httpx>=0.28", "pytest>=9.0.3,<10", '
        '"pytest-timeout>=2.4.0,<3", "pytest-xdist>=3.8"]',
        dev,
    )
    dev = re.sub(r"\n# Isolated wheel and editable backends[^\n]*\nbuild = [^\n]*", "", dev)
    # Only Heinzelmännchen itself needs these: the template renderer, its import contracts, its first-party plugin and
    # the type stubs of its own dependencies.
    dev = re.sub(r'\n    "(copier|import-linter|heinzel-[a-z]+>=|types-croniter)[^\n]*', "", dev)
    dev = re.sub(r"\n    # The first-party plugins[^\n]*\n    #[^\n]*", "", dev)
    # Fuzzing targets Heinzelmännchen's contract parser (fuzz/).
    dev = re.sub(r"\n# Fuzzing[^\n]*\nfuzz = [^\n]*", "", dev)
    # The installed core artifact the plugin is developed against: a direct URL in the test group, never in
    # [tool.uv.sources], because uv applies a plugin's sources when `hz system plugin add` installs it from a path or
    # git and would fetch this Heinzelmännchen then.
    dev = dev.replace("test = [", 'test = ["heinzel==[[ heinzel_version ]]", ', 1)
    tools = source[source.index("[tool.ruff]") :]
    # This scheduling hint is implemented by the core test controller, not the plugin template.
    tools = tools.replace(
        '    "e2e_early: Hint to start a long E2E case in an early xdist worker batch; '
        'no deadline or selection change.",\n',
        "",
    )
    # Core's own rule for a new test's cost (heinzel.testing): a plugin may write against an older release without it.
    tools = re.sub(r"\nhz_cheap_tests = [^\n]*", "", tools)
    tools = re.sub(r' {4}"macos_specific: [^\n]*\n', "", tools)  # the core's notifier, launchd service and Finder tests
    tools = re.sub(r' {4}"real_disk_syncs: [^\n]*\n', "", tools)  # read by the fixture of core's own unit tests
    tools = re.sub(r'\nextend-exclude = \["template", "plugins"[^\]]*\][^\n]*', "", tools)
    tools = tools.replace(
        'extend-exclude = ["ATTRIBUTIONS.md", "site", "plugins"]', 'extend-exclude = ["ATTRIBUTIONS.md", "site"]'
    )
    tools = re.sub(r'\n"fuzz/\*\.py" = \[\n[^\]]*\]', "", tools)
    tools = re.sub(r'\n"hatch_build\.py" = \[\n[^\]]*\]', "", tools)  # the web head's build hook
    tools = re.sub(r'\n\[\[tool\.mypy\.overrides\]\]\nmodule = \["atheris"\][^\n]*\n[^\n]*\n', "", tools)
    tools = re.sub(r"\n\[tool\.importlinter\].*?(?=\n\[tool\.(?!importlinter)|\Z)", "\n", tools, flags=re.DOTALL)
    tools = re.sub(r'source = \["heinzel"(, "heinzel_\w+")*\]', 'source = ["[[ package_name ]]"]', tools)
    # Core's coverage reads its package by name and leaves out its tests' fixtures; a plugin keeps its plain source.
    tools = re.sub(
        r'(?<=\[tool\.coverage\.run\]\n)(?:#[^\n]*\n)*source_pkgs = \["heinzel"\]\n'
        r'(?:#[^\n]*\n)*omit = \["tests/\*"\]\n',
        'source = ["[[ package_name ]]"]\n',
        tools,
    )
    # The workspace (plugins/) exists only here.
    tools = re.sub(r"\nmypy_path = [^\n]*", "", tools)
    tools = tools.replace('files = ["src", "plugins/*/src"]', 'files = ["src"]')
    tools = tools.replace('include = ["src", "plugins/*/src"]', 'include = ["src"]')
    tools = tools.replace('testpaths = ["tests", "plugins"]', 'testpaths = ["tests"]')
    # A new plugin starts at 0.0.0, like its [project] version, not at Heinzelmännchen's version.
    tools = re.sub(r'(\[tool\.bumpversion\]\ncurrent_version = )"[^"]*"', r'\1"0.0.0"', tools)
    start, end = tools.index("[[tool.bumpversion.files]]"), tools.index("[tool.git-cliff.remote.github]")
    tools = (
        tools[:start]
        + '[[ "[[" ]]tool.bumpversion.files]]\nfilename = "pyproject.toml"\n'
        + 'search = "name = \\"[[ project_name ]]\\"\\nversion = \\"{current_version}\\""\n'
        + 'replace = "name = \\"[[ project_name ]]\\"\\nversion = \\"{new_version}\\""\n\n'
        + tools[end:]
    )
    tools = tools.replace(
        'owner = "helmut-hoffer-von-ankershoffen"\nrepo = "heinzel"',
        'owner = "[[ github_owner ]]"\nrepo = "[[ project_name ]]"',
    )
    # A plugin's commit scopes are its own module and area names.
    tools = re.sub(r"\\\(\(kernel\|[a-z|-]+\)\\\)", r"\\([a-z0-9-]+\\)", tools)
    tools = tools.replace("All notable changes to Heinzelmännchen,", "All notable changes to this plugin,")
    tools = tools.replace(
        "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/",
        "https://github.com/[[ github_owner ]]/[[ project_name ]]/pull/",
    )
    tools = tools.replace("[#", '[[ "[#" ]]')  # [# starts a comment in the template's Jinja dialect
    head = PYPROJECT_HEAD.read_text(encoding="utf-8").replace("@REVIEWED_PYYAML@", _reviewed_pyyaml())
    return head.replace("# DEPENDENCY-GROUPS\n", dev).rstrip() + "\n\n" + tools.rstrip() + "\n"


def gitignore() -> str:
    """Git won't read a symlinked .gitignore, so the template gets a copy."""
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    # Without the web head's app (ADR 0039): plugins have no web/.
    core_only = (
        r"node_modules/|src/heinzel/heads/web/static/|src/heinzel/modules/system/notify/macos/\S+|web/test-results/"
    )
    pattern = rf"(?m)^({core_only})\n"
    return re.sub(pattern, "", text)


GENERATED = {
    TEMPLATE / ".gitignore": gitignore,
    TEMPLATE / "Makefile": makefile,
    TEMPLATE / ".github" / "workflows" / "ci.yml.jinja": ci_workflow,
    TEMPLATE / "pyproject.toml.jinja": pyproject,
}


def main() -> int:
    """Write the derived files, or with --check only report the stale ones."""
    check = "--check" in sys.argv
    stale: list[Path] = []
    for path, render in GENERATED.items():
        content = render()
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if current != content:
            stale.append(path.relative_to(ROOT))
            if not check:
                path.write_text(content, encoding="utf-8")
    if check and stale:
        print("The template is out of date; run `make template-sync`:", *stale, sep="\n  ", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
