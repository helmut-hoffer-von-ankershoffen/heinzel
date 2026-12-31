.DEFAULT_GOAL := help
.PHONY: desktop-swift-admit-release desktop-swift-sign-release desktop-bind-signed-release-assets ci-macos-arm help pyyaml install setup release-local doctor tools-verify check check-fast check-push linux-user-manager-proof preflight fix lint format typecheck test test-cover coverage-combine test-parallel commits test-all-pythons test-unit test-integration test-perf apple-integration-prepare test-macos-specific test-apple-ci build-apple-ci mac-dev build-apple-ios-ci test-macos-smoke test-notifier test-quarantine quarantine-check quarantine-plan test-e2e test-plugins-browser test-upgrade e2e-prepare web-pnpm test-browser-deps browser-image browser-image-push browser-image-summary browser-image-pin audit licenses secrets template-test template-sync docs attributions fuzz demo terminal-art notifier mac-helpers mac-helpers-shipped icons web-build web-dev test-web test-site managed-backend-setup managed-backend-static managed-backend-check desktop-electron-test desktop-electron-sandbox desktop-electron-native desktop-browser-journey desktop-electron-package desktop-swift-package desktop-bind-release-assets build pypi-clean-build-marker changelog ci-logs pr review sync docs-plugins docs-record docs-site docs-stage-apple-association docs-catalog docs-vendor docs-site-check docs-publish-check design-check release clean

# Quiet by default: one line per passing step, the tail of a failing one. VERBOSE=1 streams everything.
# A step starting with & runs concurrently with the one before it; the first failure cancels the rest.
STEPS := @uv run --quiet --script scripts/steps.py
# Programs the build needs that aren't Python packages (gitleaks, gh, ...): pinned in scripts/tools.toml, installed
# into .tools/bin by `make install`, and found there first by every target.
TOOLS := uv run --quiet --script scripts/tools.py
export PATH := $(CURDIR)/.tools/bin:$(PATH)
# The repository pull requests go to: `upstream` in a fork's clone, otherwise `origin`.
REMOTE := $(shell git remote 2>/dev/null | grep -qx upstream && echo upstream || echo origin)
BASE ?= $(REMOTE)/main

# Cheapest checks first, so a typo fails in a second; the rest runs in parallel.
GATE := "lock=uv lock --check" "&format=uv run ruff format --check ." "&ruff=uv run ruff check --no-fix ."
LINT := \
		"contracts=uv run lint-imports" \
		"&template=uv run --script scripts/sync_template.py --check" \
		"&docs=env -u HZ_SYSTEM_AGENT__SKILL_DIRS uv run python scripts/generate_docs.py --check" \
		"&design=uv run python scripts/design_tokens.py --check" \
		"&release-policy=uv run --script scripts/release_policy.py --check" \
		"&main-schedule-policy=uv run --no-sync python scripts/main_schedule_policy.py --check" \
		"&demo=uv run --script scripts/demo_tape.py --check" \
		"&attributions=uv run --quiet --script scripts/attributions.py --check" \
		"&zizmor=uv run zizmor --offline --quiet .github/workflows" \
		"&actionlint=$(TOOLS) run actionlint" \
		"&typos=uv run typos" \
		"&docs-check=uv run --script scripts/check_docs.py" \
		"&confidential=uv run --script scripts/check_confidentiality.py"
TYPES := "&mypy=uv run mypy" "&pyright=uv run pyright"
# Unit, then integration (the suite orders them), on adaptive workers, stopping at the first failure; coverage is in make test.
# Match the covered suite's deadline: the full suite can exceed two minutes on a busy developer machine.
# Adaptive pytest-xdist workers: one per CPU, at least 2, at most WORKER_CAP. Measured on the Pro under load: unit
# 211 s (3), 193 s (4), 130 s (6), 168 s (8); integration 380 s (3), 369 s (4), 328 s (6), 245 s (8), with peak memory
# of 7 to 10 GB for integration; so unit stops gaining past 6. Override: make PARALLEL_WORKERS=N (or WORKER_CAP=N).
WORKER_CAP ?= 6
CPU_COUNT := $(shell getconf _NPROCESSORS_ONLN 2>/dev/null || echo 2)
ifndef PARALLEL_WORKERS
PARALLEL_WORKERS := $(shell w=$(CPU_COUNT); [ $$w -ge 2 ] || w=2; [ $$w -le $(WORKER_CAP) ] || w=$(WORKER_CAP); echo $$w)
endif
TESTS := "&tests=uv run pytest -m '(unit or integration) and not perf' -n $(PARALLEL_WORKERS) -x -q --session-timeout=300"
# Coverage traces every worker; combine their data files after the measured suite exits.
# The hosted Core Coverage step sets a longer session budget than local and generated-plugin runs.
COVERAGE_SESSION_TIMEOUT ?= 720
COVERED := uv run coverage erase && uv run coverage run -m pytest -m '(unit or integration) and not perf' -n $(PARALLEL_WORKERS) -q --session-timeout=$(COVERAGE_SESSION_TIMEOUT)
# The web head's app in web/ (ADR 0039): pnpm from scripts/tools.toml on the Node.js of uv.lock, through scripts/web_build.py,
# which installs web/'s dependencies first when they are stale. Plugins have no web/; the template leaves these out.
WEB := uv run --quiet --script scripts/web_build.py
WEB_PROJECT := uv run --quiet python scripts/web.py
# The client is generated from built-in modules and default settings, like the docs, whatever HZ_* are set.
WEB_PROJECT_CLEAN := env -u HZ_SYSTEM_AGENT__SKILL_DIRS $(WEB_PROJECT)
WEB_LINT := "&web-lint=$(WEB) exec biome ci ." "&web-client=$(WEB_PROJECT_CLEAN) client --check"
# Keep the native TypeScript CLI distinct from the compiler API openapi-typescript imports.
WEB_TYPES := "&web-types=$(WEB) exec node node_modules/@typescript/native/bin/tsc --noEmit -p ."
WEB_TESTS := "&web-tests=$(WEB) exec vitest run"
# The managed backend has no Electron dependency; plugins do not carry its private verification package.
MANAGED := $(WEB) pnpm --dir ../desktop/managed
MANAGED_CHECK := "managed-backend=$(MANAGED) run check"
MANAGED_TYPES := "&managed-types=$(MANAGED) exec tsc --noEmit --project ."

help: ## Show this help
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

pyyaml: ## Build the reviewed PyYAML into .venv (Python 3.15 has no wheel), so no later sync builds it from source
	@uv venv --quiet --allow-existing --python 3.15
	@bash scripts/bootstrap-pyyaml.sh

install: ## Install what the build needs: Python with every dependency group (.venv) and the pinned tools (.tools)
	@test -f uv.lock || uv lock --quiet
	@$(MAKE) --no-print-directory pyyaml # no wheel on Python 3.15: the reviewed build goes in before any sync
	@uv run --quiet --script scripts/build.py sync && echo "✓ .venv: Python and every dependency group, as locked in uv.lock"
	@$(TOOLS) install build web
	@$(WEB) install
	@$(MAKE) --no-print-directory managed-backend-setup

setup: install ## Install what the build needs, and the git hooks (prek: lint on commit, conventional commits)
	@# The hooks are shared by every worktree: install them with a uv tool prek (the locked version), never a venv's
	@uv tool install --quiet "$$(uv export --frozen --no-hashes --only-group test --no-emit-project | grep '^prek==')"
	@"$$(NO_COLOR=1 uv tool dir --bin --color never)/prek" install --hook-type pre-commit --hook-type commit-msg --hook-type pre-push >/dev/null
	@uv run --quiet --script scripts/install_push_hook.py
	@echo "✓ git hooks: pre-commit, commit-msg, pre-push"

ci-macos-arm: ## Require Apple silicon for a macOS CI job
	@test "$$(uname -m)" = arm64

doctor: ## What the build needs, what is missing, and the command that fixes it
	@$(TOOLS) doctor

tools-verify: ## Download every pinned tool for every platform and check its checksum and binary (needs network)
	@$(TOOLS) verify

check: ## Everything CI checks that runs offline, in parallel: lint, import contracts, types, tests
	@$(WEB) prepare
	$(STEPS) $(GATE) $(LINT) $(WEB_LINT) $(TYPES) $(WEB_TYPES) $(TESTS) $(WEB_TESTS) $(MANAGED_CHECK)

linux-user-manager-proof: ## Inspect an existing Linux user manager without starting services; set PROBE_PREFIX
	uv run python tests/integration/linux_user_manager_probe.py --prefix "$${PROBE_PREFIX:?Set PROBE_PREFIX to an isolated heinzel-probe- name}"

# The pre-push hook (scripts/scoped_checks.py push) narrows UNIT_TARGETS to the tests related to the branch and sets
# FAST_TYPES to the type checks, and empties UNIT_STOP (no -x); by hand this is the full unit run, stopping at the first failure.
FAST_TYPES ?=
UNIT_TARGETS ?=
UNIT_STOP ?= -x
# Unit tests take every core and have a 5 s budget each; Vitest beside them starved them into timeouts, so it runs after.
check-fast: ## Seconds-fast feedback for the edit loop: format, lint, contracts, generated files, unit tests
	@uv run --quiet --script scripts/scoped_checks.py early-fast
	@$(WEB) prepare
	$(STEPS) \
		"format=uv run ruff format --check ." \
		"&ruff=uv run ruff check --no-fix ." \
		"&contracts=uv run lint-imports" \
		"&template=uv run --script scripts/sync_template.py --check" \
		"&docs=env -u HZ_SYSTEM_AGENT__SKILL_DIRS uv run python scripts/generate_docs.py --check" \
		"&design=uv run python scripts/design_tokens.py --check" \
		"&release-policy=uv run --script scripts/release_policy.py --check" \
		"&main-schedule-policy=uv run --no-sync python scripts/main_schedule_policy.py --check" \
		"&demo=uv run --script scripts/demo_tape.py --check" \
		"&attributions=uv run --quiet --script scripts/attributions.py --check" \
		$(FAST_TYPES) $(WEB_LINT) $(WEB_TYPES) \
		"unit=uv run pytest $(UNIT_TARGETS) -m 'unit and not perf' -n $(PARALLEL_WORKERS) $(UNIT_STOP) -q --session-timeout=120" $(subst &web-tests,web-tests,$(WEB_TESTS)) $(MANAGED_CHECK)

# The pre-push hook calls this: lint, format, types, contracts, lock and template parity, docs and attributions, and the unit
# tests of UNIT_TARGETS only (the hook passes the ones related to the change). No web tests, no managed backend, no -x:
# PR CI runs the full suites. Without UNIT_TARGETS this would run the whole unit suite, so the hook always passes some.
# Structure ratchets over the whole tree, seconds together: a change anywhere can break them and the import graph
# does not relate them to it, so every push runs them (scripts/preflight_standards.txt lists them for `sm check`).
PUSH_RATCHETS := tests/unit/contexts_test.py \
	tests/unit/cross_version_imports_test.py \
	tests/unit/file_size_test.py \
	tests/unit/head_harness_ratchet_test.py \
	tests/unit/kernel/lazy_modules_test.py \
	tests/unit/kernel_definitions_ratchet_test.py \
	tests/unit/modules/deferred_render_test.py \
	tests/unit/modules/system/render_import_test.py \
	tests/unit/real_system_test.py \
	tests/unit/release_pins_test.py \
	tests/unit/testing_test.py \
	tests/unit/tools_reference_test.py
check-push: ## Pre-push gate: check-fast without the web and managed suites, unit tests of the changed contexts only (UNIT_TARGETS)
	@test -n "$(UNIT_TARGETS)" || { echo "check-push needs UNIT_TARGETS (the hook passes the related tests); make check-fast runs everything" >&2; exit 2; }
	@$(MAKE) --no-print-directory check-fast WEB_TESTS= MANAGED_CHECK= UNIT_STOP= STEPS_KEEP_GOING=1 \
		FAST_TYPES='"&lock=uv lock --check" $(if $(FAST_TYPES),$(FAST_TYPES),$(TYPES))' UNIT_TARGETS='$(sort $(UNIT_TARGETS) $(wildcard $(PUSH_RATCHETS)))'

preflight: ## What CI checks, before you push: check with coverage, template, build, commits (PREFLIGHT=full adds e2e, audit)
	@uv run --quiet --script scripts/scoped_checks.py early-preflight --base "$(BASE)"
	@$(WEB) prepare
	$(STEPS) $(GATE) $(LINT) $(WEB_LINT) $(TYPES) $(WEB_TYPES) $(WEB_TESTS) \
		"&tests=$(COVERED) -x && uv run coverage combine --quiet && uv run coverage report --format=total --fail-under=90" \
		"&template=TEMPLATE_AUDIT=$(if $(filter full,$(PREFLIGHT)),1) bash scripts/template-test.sh" \
		"&build=uv run --quiet --script scripts/build.py --out-dir .preflight-dist && rm -rf .preflight-dist" \
		"&commits=$(MAKE) --no-print-directory commits" $(MANAGED_CHECK)
	@if [ "$(PREFLIGHT)" = full ]; then $(MAKE) --no-print-directory audit test-e2e; fi

fix: ## Fix what tools can fix: lockfile, formatting, lint autofixes, generated files; then list changed files
	$(STEPS) \
		"lock=uv lock --quiet" \
		"template=uv run --script scripts/sync_template.py" \
		"&docs=env -u HZ_SYSTEM_AGENT__SKILL_DIRS uv run python scripts/generate_docs.py" \
		"&design=uv run python scripts/design_tokens.py" \
		"&web-client=$(WEB_PROJECT_CLEAN) client" \
		"&demo=uv run --script scripts/demo_tape.py" \
		"&attributions=uv run --quiet --script scripts/attributions.py" \
		"format=uv run ruff format --quiet ." \
		"ruff=uv run ruff check --fix --quiet --exit-zero ." \
		"format-final=uv run ruff format --quiet ."
	@git status --short

lint: ## Check formatting, lint, architecture contracts and workflows
	@$(WEB) prepare
	$(STEPS) $(GATE) $(LINT) $(WEB_LINT)

format: ## Format and autofix
	uv run ruff format .
	uv run ruff check --fix .
	uv run ruff format .

typecheck: ## Type-check with mypy and pyright (both strict)
	$(STEPS) "mypy=uv run mypy" "&pyright=uv run pyright" $(WEB_TYPES) $(MANAGED_TYPES)

managed-backend-setup: ## Install locked private backend verification tools; no application or OS service
	@$(MANAGED) install --frozen-lockfile --ignore-scripts --prefer-offline --reporter=silent
	@echo "✓ managed backend: locked verification dependencies"

managed-backend-static: ## Check the managed runtime code and formatting without executing its test suite
	@$(MANAGED) exec node tools/runtime-code.mjs --check
	@$(MANAGED) exec biome ci .

managed-backend-check: ## Check sealed helpers, strict Node types and owned process/inventory behavior
	$(STEPS) $(MANAGED_CHECK)

desktop-electron-test: ## Install the locked Electron runtime and run its unit suite
	pnpm --dir desktop install --frozen-lockfile
	pnpm --dir desktop exec node -p 'require("electron")'
	pnpm --dir desktop test

desktop-electron-package: ## Build and verify the unsigned Electron app for this Linux host
	pnpm --dir desktop install --node-linker=hoisted --frozen-lockfile
	pnpm --dir desktop build
	pnpm --dir desktop verify:package

desktop-swift-admit-release: ## Admit the reviewed candidate run (at most 3 attempts) on the protected Mac signing path
	@bash apple/scripts/admit-macos-release

desktop-swift-sign-release: ## Sign and notarize the Swift desktop app on the authorized Mac runner
	@bash apple/scripts/package-macos-release

desktop-bind-signed-release-assets: ## Bind the signed Swift archive to the release's assets
	@set -eu; archive="heinzel-desktop-swift-$${TAG#v}-darwin-arm64.tar.gz"; \
	mkdir -p desktop-release; \
	mv -- "signed-desktop/$$archive" signed-desktop/desktop-swift-artifact-manifest.json desktop-release/
	@$(MAKE) desktop-bind-release-assets

desktop-swift-package: ## Build the Swift app and write its versioned desktop release manifest on macOS
	@set -eu; \
	output="$$(apple/scripts/package-macos "$${TAG#v}")"; \
	archive="$$(printf '%s\n' "$$output" | tail -1)"; \
	name="$$(basename "$$archive")"; \
	digest="$$(shasum -a 256 "$$archive")"; \
	size="$$(wc -c < "$$archive")"; \
	mkdir -p desktop-release; \
	cp -- "$$archive" "desktop-release/$$name"; \
	jq -n --arg version "$${TAG#v}" --arg commit "$${GITHUB_SHA:?Set GITHUB_SHA}" --arg archive "$$name" \
		--arg digest "$${digest%% *}" --argjson size "$$size" \
		'{schema: 1, version: $$version, commit: $$commit, platform: "darwin", arch: "arm64", archive: {name: $$archive, sha256: $$digest, size: $$size}}' > desktop-release/desktop-swift-artifact-manifest.json

desktop-bind-release-assets: ## Verify the Mac app's manifest and stage its archive for attestation on Linux
	@set -eu; \
	archive="heinzel-desktop-swift-$${TAG#v}-darwin-arm64.tar.gz"; \
	manifest="desktop-release/desktop-swift-artifact-manifest.json"; \
	digest="$$(sha256sum "desktop-release/$$archive")"; \
	size="$$(wc -c < "desktop-release/$$archive")"; \
	jq -e --arg version "$${TAG#v}" --arg commit "$${SOURCE_COMMIT:?Set SOURCE_COMMIT}" --arg archive "$$archive" \
		--arg digest "$${digest%% *}" --argjson size "$$size" \
		'. == {schema: 1, version: $$version, commit: $$commit, platform: "darwin", arch: "arm64", archive: {name: $$archive, sha256: $$digest, size: $$size}}' "$$manifest"; \
	mv -- "$$manifest" "desktop-release/$$archive" dist/

desktop-electron-sandbox: ## Set Electron's Linux sandbox helper ownership and mode for CI smoke tests
	packaged_sandbox="$$PWD/desktop/dist/Heinzelmaennchen-linux-$$(node -p 'process.arch')/chrome-sandbox"; \
	if [ ! -f "$$packaged_sandbox" ] || [ -L "$$packaged_sandbox" ]; then \
		echo "::error::Expected packaged Electron sandbox helper not found: $$packaged_sandbox"; \
		exit 1; \
	fi; \
	if ! sudo python3 desktop/ci/restore_linux_sandbox.py --configure-file "$$packaged_sandbox" "$$(pnpm --dir desktop exec node -p 'require("electron/package.json").version')"; then \
		echo "::error::Could not configure packaged Electron sandbox helper at $$packaged_sandbox"; \
		exit 1; \
	fi; \
	if [ "$$(stat -c '%u:%a' "$$packaged_sandbox")" != "0:4755" ]; then \
		echo "::error::Packaged Electron sandbox helper must be root-owned with mode 4755: $$packaged_sandbox"; \
		exit 1; \
	fi

desktop-browser-journey: ## Linux CI: the browser journeys with a shown window under Xvfb (ADR 0162 in-frame press)
	@if [ "$$(uname -s)" != Linux ] || [ "$$CI" != true ] || [ "$$HZ_DISPOSABLE_NATIVE_CI" != 1 ]; then \
		echo "The shown-window browser journey runs on disposable Linux CI only; locally use desktop/e2e/browser-journey.Dockerfile."; \
		exit 1; \
	fi
	pnpm --dir desktop install --frozen-lockfile
	pnpm --dir desktop exec node node_modules/electron/install.js
	sudo python3 desktop/ci/restore_linux_sandbox.py --configure "$$(realpath desktop/node_modules/electron)"
	HZ_JOURNEY_VISIBLE=1 HZ_JOURNEY_PYTHON="$$PWD/.venv/bin/python" xvfb-run -a pnpm --dir desktop test:browser-journey

desktop-electron-native: ## Launch the Electron window against a temporary authenticated local service
	pnpm --dir web install --frozen-lockfile
	@if [ "$$(uname -s)" != Linux ]; then echo "The Electron app is built and tested on Linux only."; exit 2; fi; \
	executable="$$PWD/desktop/dist/Heinzelmaennchen-linux-$$(node -p 'process.arch')/Heinzelmaennchen"; \
	if [ ! -x "$$executable" ]; then echo "Packaged Electron executable is missing or not executable: $$executable"; exit 1; fi; \
	HEINZEL_ELECTRON_EXECUTABLE="$$executable" xvfb-run --auto-servernum pnpm --dir desktop test:native
	# Packaging can replace pnpm's development-runtime directory; provision it again before development navigation tests.
	pnpm --dir desktop exec node node_modules/electron/install.js
	@if [ "$$CI" != true ] || [ "$$HZ_DISPOSABLE_NATIVE_CI" != 1 ]; then echo "Development sandbox setup requires disposable native CI."; exit 1; fi; \
	sudo python3 desktop/ci/restore_linux_sandbox.py --configure "$$(realpath desktop/node_modules/electron)"
	xvfb-run --auto-servernum pnpm --dir desktop test:navigation
	xvfb-run --auto-servernum pnpm --dir desktop test:permissions

test: ## Run unit and integration tests with coverage on adaptive workers (PARALLEL_WORKERS) (offline; what the CI Coverage job runs)
	$(STEPS) \
		"tests=$(COVERED) --junitxml=reports/junit.xml" \
		"coverage-sources=uv run --no-build --frozen --script scripts/coverage_strays.py" \
		"coverage=uv run coverage combine --quiet && uv run coverage report --skip-covered --skip-empty" \
		"coverage-xml=uv run coverage xml -q"
	@uv run --quiet coverage report --format=total | xargs printf '  coverage %s%%\n'

# CI measures the same suite in four jobs (COVERAGE_PART unit-1, unit-2, integration-1, integration-2) and combines their
# data; the unit level is cut in two by each file's cost, integration-1 runs lanes 1 and 2 of four, integration-2 lanes 3
# and 4. COVERAGE_PART=unit is the unit level in one session.
COVERAGE_PART ?= unit
COVERAGE_HALF = $(filter 1 2,$(patsubst integration-%,%,$(COVERAGE_PART)))
COVERAGE_UNIT_LANE = $(filter 1 2,$(patsubst unit-%,%,$(COVERAGE_PART)))
test-cover: ## One part (COVERAGE_PART) of make test's measured suite, its data left as .coverage.<part> (CI's coverage-tests)
	$(STEPS) \
		"tests=uv run coverage erase && uv run coverage run -m pytest -m '($(if $(COVERAGE_HALF),integration,unit)) and not perf' $(if $(COVERAGE_HALF),--integration-half=$(COVERAGE_HALF) )$(if $(COVERAGE_UNIT_LANE),--unit-lane=$(COVERAGE_UNIT_LANE) --unit-shards=2 )-n $(PARALLEL_WORKERS) -q --session-timeout=$(COVERAGE_SESSION_TIMEOUT) --junitxml=reports/junit.xml" \
		"coverage=uv run coverage combine --quiet && mv .coverage .coverage.$(COVERAGE_PART)"

coverage-combine: ## Combine the parts' .coverage.* files and report them (CI's Coverage job)
	$(STEPS) \
		"coverage-sources=uv run --no-build --frozen --script scripts/coverage_strays.py" \
		"coverage=uv run coverage combine --quiet && uv run coverage report --skip-covered --skip-empty" \
		"coverage-xml=uv run coverage xml -q"

# TEST_LEVELS picks the unit or integration shard in hosted CI.
TEST_LEVELS ?= unit or integration
PARALLEL_HOST_OS := $(shell uname -s)
UNIT_SESSION_TIMEOUT := 420
PARALLEL_STEPS := $(STEPS)
# The unit level alone, whole or one lane of it: what gets the Mac's longer cap.
UNIT_ALONE := $(if $(word 2,$(TEST_LEVELS)),,$(filter unit unit-%,$(TEST_LEVELS)))
ifeq ($(PARALLEL_HOST_OS):$(UNIT_ALONE:%=unit),Darwin:unit)
UNIT_SESSION_TIMEOUT := 660
PARALLEL_STEPS := @STEP_TIMEOUT=720 $(patsubst @%,%,$(STEPS))
endif
ifeq ($(PARALLEL_HOST_OS),Linux)
PARALLEL_STEPS := @STEP_TIMEOUT=420 $(patsubst @%,%,$(STEPS))
endif
# The integration level is some pytest sessions (--integration-half) of lanes cut by each file's measured cost
# (tests/integration/lane_costs.toml), each under its own cap: six on Linux, one per job (TEST_LEVELS=integration-1 to
# integration-6), seven on the Mac, four in one job and three in another. INTEGRATION_SESSIONS picks some of them.
# The unit level is one session, or lanes cut the same way (tests/unit/lane_costs.toml): six on Linux
# (TEST_LEVELS=unit-1 to unit-6), four on the Mac (unit-1 to unit-4 with UNIT_SHARDS=4): one beside three integration sessions, three one after another in a job of their own.
UNIT_LANE := $(filter 1 2 3 4 5 6,$(patsubst unit-%,%,$(TEST_LEVELS)))
UNIT_SHARDS ?= 6
INTEGRATION_LANE := $(filter 1 2 3 4 5 6 7,$(patsubst integration-%,%,$(TEST_LEVELS)))
INTEGRATION_SHARDS ?= $(if $(filter Linux,$(PARALLEL_HOST_OS)),6,7)
INTEGRATION_SESSIONS ?= $(or $(INTEGRATION_LANE),$(wordlist 1,$(INTEGRATION_SHARDS),1 2 3 4 5 6 7))
# At most this many tests at a time go to a worker. Left alone, pytest-xdist hands out up to an eighth of a lane at once:
# the 44 slow tests of one file ran on one worker for two minutes while the other three had nothing left to do.
INTEGRATION_BATCH := 8
test-parallel: ## Unit and integration tests on adaptive workers (PARALLEL_WORKERS), stopping after 25 failures; no coverage (the CI test matrix)
	@echo "Runner: $$(getconf _NPROCESSORS_ONLN) CPUs"
	$(PARALLEL_STEPS) $(if $(filter-out integration $(INTEGRATION_LANE:%=integration-%),$(TEST_LEVELS)),"tests=uv run pytest -m '($(if $(UNIT_LANE),unit,$(TEST_LEVELS))) and not perf' $(if $(UNIT_LANE),--unit-lane=$(UNIT_LANE) $(if $(filter-out 6,$(UNIT_SHARDS)),--unit-shards=$(UNIT_SHARDS) ))-n $(PARALLEL_WORKERS) --maxfail=25 -q --session-timeout=$(UNIT_SESSION_TIMEOUT) --durations=20",$(foreach half,$(INTEGRATION_SESSIONS),"integration-$(half)=uv run pytest -m '(integration) and not perf' --integration-half=$(half) $(if $(filter-out 2,$(INTEGRATION_SHARDS)),--integration-shards=$(INTEGRATION_SHARDS) )-n $(PARALLEL_WORKERS) --maxschedchunk=$(INTEGRATION_BATCH) --maxfail=25 -q --session-timeout=420 --durations=20"))

commits: ## Commit messages since BASE, and $$TITLE and $$BRANCH when set: conventional, no confidential terms
	$(STEPS) \
		'conventional=[ -z "$$(git rev-list $(BASE)..HEAD)" ] || uv run cz check --rev-range $(BASE)..HEAD' \
		"&confidential=uv run --script scripts/check_confidentiality.py --messages $(BASE)..HEAD" \
		'&title=[ -z "$$TITLE" ] || { uv run cz check --message "$$TITLE" && uv run --script scripts/check_confidentiality.py --text "$$TITLE"; }' \
		'&branch=[ -z "$$BRANCH" ] || uv run --script scripts/check_confidentiality.py --text "$$BRANCH"'

test-all-pythons: ## Run unit and integration tests on every supported Python, in isolated environments
	$(STEPS) $(foreach python,3.15,"python-$(python)=uv run --isolated --python $(python) pytest -m '(unit or integration) and not perf' -q -p no:cacheprovider")

test-unit: ## Run unit tests
	uv run pytest -m unit

test-integration: ## Run integration tests
	uv run pytest -m integration

test-perf: ## Run the performance tests (timing assertions such as linear time); CI only, they flake on a loaded machine
	$(STEPS) "perf=uv run pytest -m perf -q --session-timeout=120"

test-plugins-browser: ## Browser tests of the standard app's plugins against a core wheel; PLUGINS=<heinzel-plugins checkout> CORE=<wheel>
	@uv run --no-project --script scripts/plugins_browser.py "$(PLUGINS)" "$(CORE)"

test-macos-specific: ## Tests that exercise only macOS behaviour (make notifier first); MACOS_ONLY=e2e: only its real launches, after a run of every unit and integration session
	$(STEPS) $(if $(filter e2e,$(MACOS_ONLY)),,"macos-tests=uv run pytest -m 'macos_specific and not e2e' -n $(PARALLEL_WORKERS) -q -p no:cacheprovider --durations=10 --session-timeout=570") \
		"macos=uv run pytest -m 'macos_specific and e2e' -q -p no:cacheprovider --durations=10 --session-timeout=$(if $(filter e2e,$(MACOS_ONLY)),210,570)"

test-apple-ci: ## Verify iOS widget source configuration and required Apple fixtures
	uv run --frozen --no-sync python apple/scripts/widget_configuration.py source
	uv run --frozen --no-sync pytest -m macos_specific tests/integration/apple_activity_catalog_test.py tests/integration/apple_audio_samples_test.py tests/integration/apple_browser_clear_test.py tests/integration/apple_local_service_test.py tests/integration/apple_prompt_lifecycle_test.py tests/integration/apple_workspace_starter_test.py -q --junitxml=reports/apple-ci.xml
	uv run --script scripts/check_apple_ci.py reports/apple-ci.xml

apple-integration-prepare: ## Build the Debug Mac app the integration probes verify and reuse, before the timed sessions, when one of INTEGRATION_SESSIONS uses it
	@test -n "$(APPLE_DEBUG_BUILD)" || { echo "APPLE_DEBUG_BUILD=DIR is required" >&2; exit 2; }
	uv run --no-sync python -m tests.fixtures.apple_debug_build "$(APPLE_DEBUG_BUILD)" $(INTEGRATION_SESSIONS)

build-apple-ci: ## Compile the unsigned Swift Release app on macOS CI
	xcodebuild -project apple/Heinzel.xcodeproj -scheme Heinzel -configuration Release -destination 'generic/platform=macOS' ARCHS=arm64 CODE_SIGNING_ALLOWED=NO build

mac-dev: ## Build the Mac app, install it as "Heinzel Dev" beside the released app and launch it, no tests: WORKTREE=dir, BACKEND=live|dev, WEB=bundle|vite
	@apple/scripts/mac-dev $(if $(WORKTREE),--worktree "$(WORKTREE)") $(if $(BACKEND),--backend $(BACKEND)) $(if $(WEB),--web $(WEB)) $(MAC_DEV_ARGS)

build-apple-ios-ci: ## Compile the unsigned Swift iOS Release app: catches macOS-only code outside #if os(macOS)
	xcodebuild build -project apple/Heinzel.xcodeproj -scheme Heinzel -configuration Release -destination 'generic/platform=iOS' CODE_SIGNING_ALLOWED=NO -quiet

test-macos-smoke: ## A pull request's macOS check: the CLI starts and the macOS-only tests pass, serially (make notifier first for its launches)
	$(STEPS) "cli=uv run hz --version && uv run hz --help >/dev/null" "macos=uv run pytest -m macos_specific -q -p no:cacheprovider --durations=10 --session-timeout=570"

test-notifier: ## Real Heinzel Notifier launches leave no process behind (macOS; build it first: make notifier)
	$(STEPS) "notifier=uv run pytest tests/e2e/notifier_instances_test.py -q -p no:cacheprovider -o timeout=120"

# The quarantine lane (scripts/quarantine.py): tests/quarantine.toml takes known flakes out of the required jobs for
# at most 7 days each. The registry check is required; the lane's own run reports and never fails on a test.
QUARANTINE := uv run --quiet --script scripts/quarantine.py
quarantine-check: ## Check tests/quarantine.toml: format, bead, until at most 7 days after added, at most 8 entries, none past until
	@$(QUARANTINE) check

quarantine-plan: ## Print selected=true|false and browsers=true|false for the Quarantine lane (GitHub step output)
	@$(QUARANTINE) plan

test-quarantine: ## Run only the quarantined tests, retrying a failure up to 3 times; reports, never fails on a test
	@if $(QUARANTINE) plan | grep -qx 'browsers=true'; then $(MAKE) --no-print-directory e2e-prepare; else uv run --quiet --script scripts/build.py sync; fi
	@uv run --frozen --no-sync --no-build python scripts/quarantine.py run --attempts 3

web-pnpm: ## Fetch the pinned pnpm alone; with GH_TOKEN, gh covers a refused anonymous download (CI)
	@$(TOOLS) install pnpm

# On a CI host whose APT mirror list scripts/ubuntu_browser_mirror.py wrote, the first Linux install gets
# BROWSER_FIRST_ATTEMPT seconds: APT has no minimum rate, so a mirror that trickles (main run 49886498431: 115 MB at
# about 150 kB/s from archive.ubuntu.com) would otherwise spend the whole step. A failed or stopped first attempt tries
# once more with the runner's Azure mirror first; anywhere else, and when the second attempt fails, the failure stands.
# 180 s: a healthy cold install takes 1 to 3 minutes. A stop takes at most 50 s while the host answers, longer on one that
# stalls (bounded_attempt.py), so the 6-minute warm and 11-minute cold step limits leave the second attempt its time.
# Exit 125 (a lock still held) ends the step at once.
BROWSER_MIRRORS ?= /etc/apt/heinzel-browser-mirrors.txt
BROWSER_FIRST_ATTEMPT ?= 180
# The job container of the Linux browser lanes (bead 08jv0, .github/browser-image/): built and pushed by
# browser-image.yml on main only; ci.yml starts the lanes from it when browser-image-pin names a usable image.
PLAYWRIGHT_PIN = $(shell python3 -I -c 'import json; p = json.load(open("web/package.json")); print({**p.get("devDependencies", {}), **p.get("dependencies", {})}["playwright-core"])')
BROWSER_IMAGE_TAG ?= heinzel-ci-browsers:local
browser-image: ## Build the browser lanes' job container for the pinned Playwright (BROWSER_IMAGE_TAG)
	docker build --pull --build-arg PLAYWRIGHT_VERSION="$(PLAYWRIGHT_PIN)" \
		--label org.opencontainers.image.revision="$$(git rev-parse HEAD)" --label dev.heinzel.playwright="$(PLAYWRIGHT_PIN)" \
		-t "$(BROWSER_IMAGE_TAG)" .github/browser-image

browser-image-push: ## (CI, main) Push BROWSER_IMAGE_TAG to ghcr.io; write its digest and Playwright to GITHUB_OUTPUT
	@printf '%s' "$$REGISTRY_TOKEN" | docker login ghcr.io -u "$$GITHUB_ACTOR" --password-stdin
	docker push -q "$(BROWSER_IMAGE_TAG)"
	@ref=$$(docker inspect --format '{{index .RepoDigests 0}}' "$(BROWSER_IMAGE_TAG)") \
		&& case "$${ref#*@}" in sha256:*) ;; *) echo "browser-image-push: no digest in $$ref"; exit 1;; esac \
		&& { echo "digest=$${ref#*@}"; echo "playwright=$(PLAYWRIGHT_PIN)"; } >> "$$GITHUB_OUTPUT"
	@docker logout ghcr.io

browser-image-summary: ## (CI) The two lines of .github/browser-image/pin for this build, in the run summary
	@{ echo '### Pin this image (.github/browser-image/pin)'; echo '```'; \
		echo "image=$$IMAGE@$$DIGEST"; echo "playwright=$$PLAYWRIGHT"; echo '```'; } >> "$$GITHUB_STEP_SUMMARY"

browser-image-pin: ## (CI) Which job container the browser lanes start from: image=REF or image= (runner install)
	@python3 -I scripts/browser_image.py

test-browser-deps: ## Install Chromium and WebKit; include Linux host libraries when needed
	@if [ -n "$(CI_BROWSER_IMAGE)" ]; then \
		echo "test-browser-deps: the job container has the browsers and their host libraries; checking them only"; \
		locations=$$($(WEB) exec playwright-core install --dry-run chromium webkit) || exit 1; \
		missing=$$(printf '%s\n' "$$locations" | sed -n 's/^ *Install location: *//p' \
			| while read -r dir; do [ -f "$$dir/INSTALLATION_COMPLETE" ] || echo "$$dir"; done); \
		if [ -n "$$missing" ] || [ -z "$$locations" ]; then \
			echo "test-browser-deps: the image lacks the browsers this lockfile's Playwright needs: $$missing"; exit 1; fi; \
		mkdir -p "$$HOME/.cache" && { [ -e "$$HOME/.cache/ms-playwright" ] \
			|| ln -s "$$PLAYWRIGHT_BROWSERS_PATH" "$$HOME/.cache/ms-playwright"; }; \
	elif [ "$$(uname -s)" = Linux ]; then \
		if [ -f "$(BROWSER_MIRRORS)" ]; then python3 -I scripts/bounded_attempt.py $(BROWSER_FIRST_ATTEMPT); \
		else $(WEB) exec playwright-core install --with-deps chromium webkit; fi \
		|| { status=$$?; [ "$$status" -ne 125 ] || { echo "test-browser-deps: an apt or dpkg lock is still held after the stop (holder named above); no retry"; exit 125; }; \
			[ -f "$(BROWSER_MIRRORS)" ] \
			&& echo "test-browser-deps: the first install failed or ran out of time; once more, Azure mirror first" \
			&& $(MAKE) --no-print-directory -f scripts/ubuntu_browser_mirror.mk prefer-azure MIRROR_LIST="$(BROWSER_MIRRORS)" \
			&& $(WEB) exec playwright-core install --with-deps chromium webkit; }; \
	else \
		$(WEB) exec playwright-core install chromium webkit; \
	fi

# Core E2E lanes keep installed offline lifecycle and supervised cold starts apart from unrelated Git/frontend
# builds. Every lane keeps the same deadlines, and all but web-7 the same workers; the default still runs every case.
# 3 tests side by side, but 2 on a Mac with fewer than 6 cores: with 2, a session took as long on a VM with 6 cores as on one with 3.
# Browser files use shared helpers. The daemon's own install page runs with the supervised ones: that session has room
# on macOS (macos_sessions.toml), the web sessions have hardly any left.
E2E_SUPERVISED := tests/e2e/ui_service_test.py tests/e2e/ui_service_browser_test.py tests/e2e/offline_uninstall_test.py tests/e2e/daemon_install_ui_test.py
E2E_WEB_CANDIDATES := $(sort $(shell grep -lE 'playwright|_browser_ready|_browser_result|_mounted|connector_bindings_test import|web_build' tests/e2e/*_test.py 2>/dev/null))
E2E_WEB := $(filter-out $(E2E_SUPERVISED),$(E2E_WEB_CANDIDATES))
E2E_HOST_OS := $(shell uname -s)
# web-7 holds hz to half a second: one test at a time, so that no other browser takes the processors while it measures.
E2E_WORKERS := $(if $(filter web-7,$(SUITE)),1,$(if $(filter Darwin,$(E2E_HOST_OS)),$(shell [ $(CPU_COUNT) -ge 6 ] && echo 3 || echo 2),3))
# Hosted macOS needs 750 s: 1.25 x its measured p95 (tests/fixtures/ci/macos_sessions.toml); Linux keeps 600 s.
E2E_SESSION_TIMEOUT := $(if $(filter Darwin,$(E2E_HOST_OS)),750,600)
E2E_PYTEST := uv run pytest -m e2e -n $(E2E_WORKERS) -q --session-timeout=$(E2E_SESSION_TIMEOUT) --maxfail=25
# scripts/steps.py kills a step at STEP_TIMEOUT (default 600 s); it must outlast the session budget so pytest's own
# report ends a slow lane. The 0.9.78 candidate's web-2 was killed at 600 s under the 750 s macOS budget.
E2E_STEP_TIMEOUT := $(shell expr $(E2E_SESSION_TIMEOUT) + 60)
# Keep the mounted app sweep in its existing lane when a supervised journey uses a browser helper.
# Classifying installed-server journeys first keeps their cold starts apart from unrelated browser builds.
# The browser lanes, all but web-7, cost the same on Linux, by the measured time of each file, and each leaves a fifth of
# its session free (tests/fixtures/ci/linux_e2e_files.toml); on macOS each stays at or below 70% of its macOS session budget (macos_e2e_files.toml, from the 0.9.78 candidate's logs);
# tests/unit/ci_e2e_lanes_test.py holds both. web-2 takes every file no other lane names, so a new browser file lands
# there. A test that a lane names as a node runs there and not with the rest of its file. web-7 has only the tests that
# time how soon a change is seen in every window: one after another they are too much for one session, so each of its
# files has its own.
E2E_WEB_1_FILES := tests/e2e/calendar_event_detail_test.py tests/e2e/web_long_chat_test.py tests/e2e/web_ui_test.py
E2E_WEB_3_FILES := tests/e2e/chrome_cookie_import_test.py tests/e2e/doctor_notice_recovery_test.py tests/e2e/footer_panes_mobile_test.py tests/e2e/template_scheduled_test.py tests/e2e/web_chat_add_test.py tests/e2e/web_chat_page_test.py
E2E_WEB_3_NODES := tests/e2e/web_chat_inside_test.py::test_a_person_looks_inside_a_chat[webkit-390] tests/e2e/web_ui_test.py::test_mobile_touch_viewports_keep_navigation_settings_and_chat_reachable
E2E_WEB_4_FILES := tests/e2e/connector_bindings_test.py tests/e2e/graphic_rows_test.py tests/e2e/page_requests_test.py tests/e2e/web_chat_cards_test.py tests/e2e/web_diagrams_test.py tests/e2e/web_durable_composer_test.py tests/e2e/web_made_kit_test.py tests/e2e/web_may_read_test.py tests/e2e/web_my_profile_test.py
E2E_WEB_4_NODES := tests/e2e/web_ui_test.py::test_a_paired_browser_reopens_signed_in_without_a_link_after_hz_ui_restarts
E2E_WEB_5_FILES := tests/e2e/activity_share_test.py tests/e2e/audio_visualizer_test.py tests/e2e/auto_update_test.py tests/e2e/chat_only_workshop_test.py tests/e2e/heinzel_delete_test.py tests/e2e/onboarding_team_name_test.py tests/e2e/settings_unlisted_test.py tests/e2e/web_between_chats_test.py tests/e2e/web_heinzel_jobs_test.py tests/e2e/web_places_test.py tests/e2e/web_reads_along_test.py tests/e2e/web_slow_hz_test.py tests/e2e/widget_detail_test.py
E2E_WEB_6_FILES := tests/e2e/chat_profile_color_test.py tests/e2e/connected_read_test.py tests/e2e/grab_strips_test.py tests/e2e/pull_refresh_test.py tests/e2e/scheduled_connected_test.py tests/e2e/web_chat_time_test.py tests/e2e/web_from_elsewhere_test.py
E2E_WEB_6_NODES := tests/e2e/web_chat_inside_test.py::test_a_person_looks_inside_a_chat[webkit-1280]
E2E_WEB_7_FILES := tests/e2e/heinzel_news_test.py tests/e2e/look_times_test.py
E2E_WEB_8_FILES := tests/e2e/activity_doctor_test.py tests/e2e/card_results_test.py tests/e2e/durable_five_minute_journey_test.py tests/e2e/generic_agent_chat_test.py tests/e2e/point_test.py tests/e2e/scheduled_notification_review_test.py tests/e2e/source_suggestion_test.py tests/e2e/web_one_chat_test.py
E2E_WEB_8_NODES := tests/e2e/web_chat_inside_test.py::test_a_person_looks_inside_a_chat[webkit-820] tests/e2e/web_ui_test.py::test_plugin_gallery_is_lazy_accessible_and_responsive_in_both_engines
E2E_WEB_9_FILES := tests/e2e/ai_access_install_ownership_test.py tests/e2e/cards_follow_test.py tests/e2e/daemon_browser_proof_test.py tests/e2e/from_claude_switch_test.py tests/e2e/private_skill_mobile_test.py tests/e2e/web_heinzel_page_test.py tests/e2e/web_long_turn_test.py
E2E_WEB_1 := $(filter $(E2E_WEB_1_FILES),$(E2E_WEB))
E2E_WEB_3 := $(filter $(E2E_WEB_3_FILES),$(E2E_WEB))
E2E_WEB_4 := $(filter $(E2E_WEB_4_FILES),$(E2E_WEB))
E2E_WEB_5 := $(filter $(E2E_WEB_5_FILES),$(E2E_WEB))
E2E_WEB_6 := $(filter $(E2E_WEB_6_FILES),$(E2E_WEB))
E2E_WEB_7 := $(filter $(E2E_WEB_7_FILES),$(E2E_WEB))
E2E_WEB_8 := $(filter $(E2E_WEB_8_FILES),$(E2E_WEB))
E2E_WEB_9 := $(filter $(E2E_WEB_9_FILES),$(E2E_WEB))
E2E_WEB_2 := $(filter-out $(E2E_WEB_1) $(E2E_WEB_3) $(E2E_WEB_4) $(E2E_WEB_5) $(E2E_WEB_6) $(E2E_WEB_7) $(E2E_WEB_8) $(E2E_WEB_9),$(E2E_WEB))
# A lane runs its files and its nodes, without the nodes of those files that another lane runs.
E2E_NODES := $(E2E_WEB_3_NODES) $(E2E_WEB_4_NODES) $(E2E_WEB_6_NODES) $(E2E_WEB_8_NODES)
E2E_WEB_LANE := $(filter 1 2 3 4 5 6 7 8 9,$(patsubst web-%,%,$(filter web-%,$(SUITE))))
E2E_LANE_FILES := $(if $(E2E_WEB_LANE),$(E2E_WEB_$(E2E_WEB_LANE)))
E2E_LANE_SELECT := $(if $(E2E_WEB_LANE), $(E2E_LANE_FILES) $(E2E_WEB_$(E2E_WEB_LANE)_NODES)$(foreach n,$(E2E_NODES),$(if $(filter $(firstword $(subst ::, ,$(n))),$(E2E_LANE_FILES)), --deselect=$(n))))
E2E_SELECT := $(if $(filter cli,$(SUITE)),$(foreach f,$(E2E_WEB) $(E2E_SUPERVISED), --ignore=$(f)))$(if $(filter supervised,$(SUITE)), $(E2E_SUPERVISED))$(E2E_LANE_SELECT)

UPGRADE_RECEIPT := reports/acceptance/upgrade.json
test-upgrade: ## Lane B: the published release updates itself in place to dist's wheel (network, private home; CI job upgrade)
	uv python install 3.15
	@test -n "$$(ls dist/heinzel-[0-9]*.whl 2>/dev/null)" || { echo "make build first: no wheel in dist/"; exit 1; }
	"$$(uv python find 3.15)" -I scripts/acceptance/scenario.py --expect-version candidate \
		--candidate-wheel "$$(ls dist/heinzel-[0-9]*.whl)" --output $(UPGRADE_RECEIPT) \
		--diagnostics reports/acceptance/upgrade-diagnostics; status=$$?; \
		"$$(uv python find 3.15)" -I scripts/acceptance/scenario.py --summary $(UPGRADE_RECEIPT) >> "$${GITHUB_STEP_SUMMARY:-/dev/stdout}"; \
		exit $$status

test-e2e: export STEP_TIMEOUT := $(E2E_STEP_TIMEOUT)
test-e2e: e2e-prepare ## Run end-to-end tests (needs network), on 3 workers (2 on a small Mac, 1 for web-7); SUITE=cli, supervised, web-1, web-2, web-3, web-4, web-5, web-6, web-7, web-8 or web-9 runs one part
	@echo "Runner: $$(getconf _NPROCESSORS_ONLN) CPUs"
	$(STEPS) $(if $(filter supervised web-1 web-2 web-3 web-4 web-5 web-6 web-7 web-8 web-9,$(SUITE)),,"e2e-readme=$(E2E_PYTEST) tests/e2e/docs_test.py::test_readme_instructions") $(if $(filter web-7,$(SUITE)),$(foreach f,$(E2E_WEB_7),"e2e-$(patsubst tests/e2e/%_test.py,%,$(f))=$(E2E_PYTEST) $(f) --deselect=tests/e2e/docs_test.py::test_readme_instructions"),"e2e=$(E2E_PYTEST)$(E2E_SELECT) --deselect=tests/e2e/docs_test.py::test_readme_instructions")

e2e-prepare: ## Prepare the locked controller and current build assets before end-to-end procedure deadlines
	@uv run --quiet --script scripts/build.py sync
	@set -eu; dir="$$(mktemp -d "$${TMPDIR:-/tmp}/heinzel-e2e.XXXXXXXX")"; trap 'rm -rf "$$dir"' EXIT; uv run --quiet --script scripts/build.py --wheel --out-dir "$$dir"

audit: ## Audit runtime dependencies: known vulnerabilities (pip-audit) and licenses (.license-allowlist)
	$(STEPS) "licenses=$(MAKE) --no-print-directory licenses" "&vulnerabilities=uv export --quiet --no-dev --no-emit-project --no-emit-package heinzel --format requirements-txt --output-file .audit-requirements.txt && uv run pip-audit --strict --disable-pip --timeout 60 -r .audit-requirements.txt; status=\$$?; rm -f .audit-requirements.txt; exit \$$status" "&web-vulnerabilities=$(WEB) pnpm audit --prod"

secrets: ## Scan the whole git history for credentials with gitleaks (the pre-commit hook scans each commit)
	@$(TOOLS) run gitleaks git --redact --verbose --exit-code 1 .

licenses: ## Check that runtime dependencies' licenses are on .license-allowlist, so releases stay MIT-compatible
	bash scripts/check_licenses.sh
	@$(WEB) licenses

template-test: ## Render the plugin template, run its checks and audit against this checkout (KEEP=dir keeps it; AUDIT=0 skips the audit, which needs network)
	TEMPLATE_AUDIT=$(if $(filter 0,$(AUDIT)),,1) bash scripts/template-test.sh $(KEEP)

docs: ## Regenerate the references (MODULES, CLI_REFERENCE, MCP_REFERENCE, CONFIGURATION) and every plugin's page from the code
	uv run python scripts/generate_docs.py

attributions: ## Regenerate ATTRIBUTIONS.md: every package hz ships (Python and web app), with its license text
	uv run --quiet --script scripts/attributions.py

fuzz: ## Fuzz the workflow contract parser with atheris for FUZZ_SECONDS (default 60; x86_64 Linux, paused: no atheris wheel for Python 3.15)
	uv run --group fuzz python fuzz/contract_fuzz.py -max_total_time=$(or $(FUZZ_SECONDS),60) -timeout=10

demo: ## Render the README's intro, docs/assets/demo.{gif,webp,mp4}: the demo tape's CLI part, then the UI scenes of docs/scenes.toml
	uv run --quiet --script scripts/demo_tape.py
	uv run --quiet --script scripts/docs_record.py --intro-only

docs-plugins: ## Write the page of every installed plugin into docs/plugins (ADR 0082); here part of `make docs`, which also writes the gallery
	env -u HZ_SYSTEM_AGENT__SKILL_DIRS uv run python scripts/generate_docs.py

docs-record: ## Record every plugin page's scenes (CLI with VHS, UI with Playwright) into docs/plugins/*/assets, and the README's intro; PLUGIN=name, SCENE=name narrow it
	uv run --quiet --script scripts/docs_record.py --intro $(if $(PLUGIN),--plugin $(PLUGIN)) $(if $(SCENE),--scene $(SCENE))

docs-site: ## Build the documentation site (MkDocs Material) into site/ from docs/; SERVE=1 serves it with reload instead
	uv run --quiet --script scripts/site_build.py $(if $(SERVE),serve,build --strict)

docs-stage-apple-association: ## Stage the Universal Links association in the built site using APPLE_APPLICATION_IDENTIFIER_PREFIX
	python3 apple/scripts/association-file --site-dir site -- "$${APPLE_APPLICATION_IDENTIFIER_PREFIX}"

docs-catalog: ## Refresh the public metadata-only website catalog; offline site builds use its checked-in snapshot
	uv run --quiet --script scripts/site_catalog.py --output "$${HZ_SITE_CATALOG:-docs/_data/catalog.json}"

docs-vendor: ## Copy the catalog's plugin screenshots, so docs-site downloads none: from checkouts (SOURCES="owner/repo=path ..."), else one git fetch per repository
	uv run --quiet --script scripts/site_vendor.py --fetch --catalog "$${HZ_SITE_CATALOG:-docs/_data/catalog.json}" $(foreach source,$(SOURCES),--source $(source))

docs-site-check: docs-site ## Check the built site's catalog, keyboard flow, mobile layout and accessibility
	$(WEB) install
	uv run --quiet --script scripts/site_check.py --install $(if $(CI),--with-deps)
	uv run --quiet --script scripts/site_check.py
	uv run --quiet --script scripts/check_docs.py --site site/

design-check: docs-site ## Check computed styles in a browser: the built site and the running app against design/tokens.json
	$(WEB) install
	uv run --quiet --script scripts/site_check.py --install
	uv run --quiet --script scripts/design_check.py

docs-publish-check: ## Validate publication with fresh public metadata, or build a standalone plugin's ordinary docs
	@if [ -f docs/catalog-sources.toml ]; then \
		if [ "$${REFRESH_PUBLIC:-false}" = true ]; then $(MAKE) docs-catalog || exit $$?; else unset HZ_SITE_CATALOG; fi; \
		$(MAKE) docs-vendor && $(MAKE) docs-site-check; \
	else $(MAKE) docs-site; fi

template-sync: ## Regenerate the template's Makefile, CI workflow and pyproject from Heinzelmännchen's
	uv run --script scripts/sync_template.py

web-build: ## Build the web head's app into src/heinzel/heads/web/static, which hz ui serves and the wheel ships
	@$(WEB) build

web-dev: ## The web head with hot reload: its API on a free port, Vite in front of it at the URL printed
	@$(WEB_PROJECT) dev

test-site: ## Run the tests that read documents and the site (CI's job for a pull request of the site alone)
	$(STEPS) "site-tests=uv run pytest -n $(PARALLEL_WORKERS) -q --session-timeout=300 tests/unit/documentation_test.py tests/unit/standards_test.py tests/unit/repository_test.py tests/unit/pypi_description_test.py tests/unit/readme_diagnostics_test.py tests/unit/docs_style_test.py tests/unit/site_catalog_test.py tests/unit/site_domain_test.py tests/integration/guides_test.py"

test-web: ## Run the web app's component tests (Vitest, with axe for accessibility); WEB_PART=1/2 runs one half (CI)
	$(STEPS) "web-tests=$(WEB) exec vitest run$(if $(WEB_PART), --shard=$(WEB_PART))"

notifier: ## Build Heinzel Notifier, the macOS notifier app the wheel ships (macOS 14+ with the Command Line Tools)
	@uv run --quiet --script scripts/notifier.py

mac-helpers: ## Build hz's small programs for the Mac into the package (macOS 26 SDK)
	@uv run --quiet --script scripts/mac_helpers.py

mac-helpers-shipped: ## Check that the wheel in dist/ has hz's small Mac programs, built from this source
	@uv run --quiet --script scripts/mac_helpers.py shipped dist/heinzel-[0-9]*.whl

icons: ## Make every image of Heinzelmännchen from heinzel.svg: the web app's icons, the favicon, the theme's logo (macOS 14+)
	@uv run --quiet --script scripts/notifier.py icons

terminal-art: ## Redraw Heinzelmännchen for the terminal from web/src/components/heinzel.ts (needs node, rsvg-convert, magick)
	@uv run --quiet --script scripts/terminal_art.py && uv run --quiet ruff format --quiet src/heinzel/heads/cli/_art_data.py

build: web-build ## Build the core wheel and sdist into dist/ (the web app first)
	uv run --quiet --script scripts/build.py prepare
	uv run --quiet --script scripts/build.py

PYPI_DIST ?= dist
pypi-clean-build-marker: ## Remove uv's generated ignore marker from the PyPI staging directory
	@rm -f "$(PYPI_DIST)/.gitignore"

changelog: ## Preview the changelog for unreleased commits
	uv run git-cliff --unreleased

ci-logs: ## The failing steps of the latest CI run of this branch (waits for a running one); JSON=1 for machines
	@uv run --quiet --script scripts/ci_logs.py $(if $(JSON),--json)

pr: ## Push this branch and open a pull request for review: make pr TITLE="feat: ..." (DRAFT=1: draft; BODY=... or BODY_FILE=path: a new PR's description)
	@bash scripts/pr.sh "$(TITLE)"

review: ## Source review of pull request PR=<n> by a tool-free model on the protected ref; the tier (scripts/review_tier.py) decides, docs/tests-only costs nothing; needs REVIEW_TRUSTED
	@bash scripts/review.sh "$(PR)"

sync: ## Rebase this branch onto the latest main (upstream's, in a fork)
	@git fetch --quiet $(REMOTE) && git rebase --quiet $(REMOTE)/main && git log --oneline $(REMOTE)/main..HEAD

# Keep release prose literal: Make must not interpret dollar expressions in a command-line INTRO.
RELEASE_INTRO := $(value INTRO)
unexport INTRO
export RELEASE_INTRO

release: ## Open a release pull request on GitHub (workflow "Prepare release"): BUMP=auto|patch|minor|major (default auto), INTRO="prose" (required)
	@if ! printf '%s' "$$RELEASE_INTRO" | grep -q '[^[:space:]]'; then echo 'error: INTRO is required: summarize what changed for users.' >&2; exit 1; fi
	@since="$$(date -u +%Y-%m-%dT%H:%M:%SZ)"; \
		gh workflow run prepare-release.yml -f bump=$(or $(BUMP),auto) -f intro="$$RELEASE_INTRO" && \
		for _ in 1 2 3 4 5 6 7 8 9 10; do sleep 2; \
			url="$$(gh run list --workflow prepare-release.yml --event workflow_dispatch --limit 5 --json url,createdAt --jq "map(select(.createdAt >= \"$$since\")) | .[0].url // empty")"; \
			[ -z "$$url" ] || { echo "$$url"; exit 0; }; done; echo "dispatched; see the Actions tab"

release-local: ## Open a release pull request from this machine, from an up-to-date main: BUMP=auto|patch|minor|major, INTRO="prose" (required)
	@if ! printf '%s' "$$RELEASE_INTRO" | grep -q '[^[:space:]]'; then echo 'error: INTRO is required: summarize what changed for users.' >&2; exit 1; fi
	@echo "Local path: no CI is dispatched and nothing auto-merges; merge the pull request after its checks (dispatch ci.yml on the branch)."
	INTRO="$$RELEASE_INTRO" bash scripts/release.sh $(or $(BUMP),auto) --open-pr

clean: ## Remove build and test artifacts
	rm -rf dist build .coverage* coverage.xml htmlcov reports .pytest_cache .mypy_cache .ruff_cache site src/heinzel/heads/web/static
