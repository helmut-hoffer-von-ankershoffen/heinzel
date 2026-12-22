# AGENTS.md — CI/CD

- Pin actions to full SHAs with the tag as a comment (`gh api repos/<o>/<r>/commits/<tag> --jq .sha`).
- Set `permissions: {}` at the top and least privilege per job; set `persist-credentials: false`.
- Pass untrusted `${{ }}` into `run:` only via `env:`.
- Run scripts through an interpreter (`bash scripts/x.sh`, `uv run --script scripts/x.py`), never by path: plugins get
  them without the executable bit.
- `make lint` runs actionlint and zizmor.
- Workflows shared with plugins are symlinked into `template/`; the template's `ci.yml` is generated from ours
  (`make fix`).

macOS jobs use Apple-silicon ARM64 runners only: hosted `macos-latest`, or the owner's Macs (one ephemeral VM per
job on whichever host is free). CI jobs need `self-hosted` + `heinzel-mac-ci`, which every host registers; release jobs
need `self-hosted` + `heinzel-mac`, which only a host allowed to run them registers (owner rule 12-11: the Mac mini, the
Mac mini Pro and the MacBook Air). Host labels such as `mini-pro` are for diagnostics only. A macOS job's `runs-on` is
the routing expression in `tests/_mac_runner.py`: the owner's Macs only
for every trusted event: a push, a schedule or workflow_run, a same-repository pull request or a dispatch by the owner
or this repository's workflows. Owner rule 2026-12-11: no hosted macOS for trusted runs, not even as a fallback; a job
waits for a VM. Fork pull requests and dispatches by others stay hosted. Only the owner's manual switch
`SELF_HOSTED_MAC=off` (unset means on) sends every macOS job back to hosted runners. Jobs holding signing or publishing secrets
(`publish.yml`, `release-ios.yml`: Developer ID, notarization, TestFlight) use the same VMs, but only for a push or
an owner dispatch on `main` or a `v*` tag of this repository, never for any pull request; their secrets stay in the
protected environments, the signing identity goes into a temporary keychain, and the VM is destroyed after the job.
The long end-to-end jobs (`macos-web`, `macos-supervised`) also ask for `heinzel-mac-fast`, which only the faster hosts
(Mac mini Pro, Mac mini) register, so the slower Air takes what fits; it applies only while the repository variable
`MAC_FAST_LABEL` is `on` (set it after the hosts register the label; unset: every host, as before).
Never add Intel macOS runner labels,
Intel large runners, or Intel self-hosted runners. Keep the shared bootstrap architecture check and the native
`make ci-macos-arm` check so an unexpected architecture fails closed. Preserve the full ARM Python-version,
native, browser, Electron and release-acceptance coverage and its limits. Linux coverage is unchanged.

macOS e2e and Electron run on push to main, schedule and dispatch, and on a release PR
(`full_release`). An integration PR (`integrate/*` into main) runs the release PR's complete matrix too, including the
non-blocking Browser journey, but records no candidate source (`full_matrix`), so a green integration PR predicts a
green candidate. An ordinary PR runs the Linux in-place upgrade and both macOS unit and integration cells only when the
upgrade selector picks update, lifecycle, kernel/spec or upgrade paths. Main and release commits retain them.
**Four Mac jobs.** A run uses at most four jobs on the Mac runners: `macOS tests` (unit, integration and
`macos_specific`), `macOS web end-to-end` (`web-1`, `web-3`), `macOS supervised and web end-to-end` (`supervised`,
`web-2`, `web-4`) and `macOS apps and CLI end-to-end` (`cli`, Notifier, Apple build, Electron). The three end-to-end
jobs take about the same time and run side by side, so the longest Mac job no longer sets a release candidate's tail. A step runs one part; a failed part does not stop the next. The
matrices `setup`, `test`, `e2e` and `electron` are Linux only; `make setup` no longer runs on the Mac, whose golden
image is already set up.

**Mac jobs on a pull request (owner decision 2026-12-12).** A pull request runs a Mac job only when its change can
behave differently on macOS; pushes to main, the nightly, release candidates and integration pull requests keep the full
Mac set. The selection fails safe: unknown, new, removed, CI, build and dependency files run the Mac, and only clearly
platform-neutral changes skip (`[select] neutral` in `contexts.toml`, and Python under `src/heinzel/` or `tests/` that
names nothing platform-bound, `platform_neutral` in `scripts/contexts.py`). `CI OK` passes a job the selection skipped
and fails on a selected job that failed, was cancelled or did not run. This is a chosen scope, not a relaxed gate.

The existing path rules select the macOS-specific tests, the Apple build and the notifier parts. On an ordinary PR macOS-specific
also needs a path that can reach macOS behaviour (`contexts.toml` `[select] macos`), and the Apple build a path of the
native apps or their CI files (`[select] apple_paths`). `CI OK` accepts an unselected job's skip and names a job no
hosted runner acquired as abandoned, an infra failure. Hosted macOS session budgets and
job caps follow the measured p95 in `tests/fixtures/ci/macos_sessions.toml` (`tests/unit/ci_macos_budget_test.py`).
Narrow the Linux lanes by matrix; a Mac job's `if` is the union of its parts, and each step tests its own part. The nightly requires the full matrix (`CI OK`
checks it), and a red nightly or main macOS lane blocks the next release. PR matrices use `fail-fast: false`, and the
template job starts with the Linux jobs instead of waiting for lint. The pre-push hook is capped at lint, types and
related tests (no `-x`, every failure in one pass, target 120 s, never the whole unit suite).

**Focused tests on a pull request (owner decision 2026-12-12: push to merged in about 15 minutes).** An ordinary pull
request runs the unit and integration tests and the Linux E2E lanes its change can affect (`scripts/ci_focus.py` on
`scripts/affected.py`); main, the nightly, release candidates, `release/*` and `integrate/*` pull requests run
everything. The full run is the default: it is taken for CI, build, dependency, script, kernel, fixture and unknown
paths, for a deleted or renamed file, for 200 or more files and when the selector fails. In a focused run:

- the Coverage job runs the selected tests once (the two `test` cells and the three `Coverage tests` jobs run no
  step) and requires 90 percent of the
  changed executable lines under `src/heinzel/` to be run by them. That is line coverage of the change, not the
  whole-project floor, which only main and the full runs judge;
- every E2E lane keeps its job and name; a lane the change cannot affect runs no step, so a green lane job of a pull
  request does not mean its suite ran (the job summary says so);
- macOS unit and integration, when the upgrade selector picks them, run only the tests of the changed paths that can
  behave differently on a Mac (owner decision 2026-12-13): installer, updater, daemon and launchd, lifecycle, launcher,
  the Apple and desktop apps, build, CI and lock files, and Python that names subprocess, signals, sockets, `os.kill`,
  home or temp paths (`mac_relevant` in `scripts/ci_focus.py`, `[select] mac_python` in `contexts.toml`). This holds
  even when Linux runs everything; the same doubts (CI, build, lock, unknown paths, a failed selector) run the full Mac
  suite, and so do Mac-relevant paths that select no test; only a change without a Mac-relevant path runs none. Every
  Mac-relevant path of `[select] mac_python_paths` also starts the macOS-specific tests; head-kit and system-core
  files start them by what they name, not by their context.

A test the selection misses fails on main, not on the pull request: fix the selection with that fix
(`tests/unit/ci_focus_test.py`).

Constraints per workflow:

- `ci.yml`: main pushes and manual runs execute the full test, native, browser, build and coverage matrix, and
  ordinary PRs the focused selection above, without an external admission manifest. Schedules retain bounded maintenance. `CI OK` requires
  every selected owning job to succeed; skipped required jobs fail. Coverage runs read-only and enforces 90 percent.
  Candidate identity and source recording remain separate from ordinary full CI. Forks remain read-only.
  A full run tests on Linux in five `Test` jobs side by side: unit and the four integration lanes (`integration-1` to
  `integration-4`, `make test-parallel TEST_LEVELS=integration-1`), cut by each file's measured cost
  (`tests/integration/lane_costs.toml`). Each lane is one session of at most 7 minutes. A lane that fails, is cancelled
  or hits its limit makes `CI OK` red. A lane near 7 minutes needs cheaper tests or new costs, not a higher limit.
  It measures in three `Coverage tests` jobs (unit, integration-1, integration-2, `make test-cover`); the
  `Coverage` job combines their data (`make coverage-combine`), fails unless all three passed and alone judges 90
  percent.
- Merge policy: require `CI OK` from GitHub Actions and `SonarCloud Code Analysis` from the Sonar integration.
  Independently review the exact head before merging, especially workflow and gate changes. This uses conventional
  reviewed-PR trust: PR jobs execute the reviewed repository code; job names alone do not authenticate that code.
  The coverage floor is the `Coverage floor` job of `ci.yml` (`scripts/coverage_floor.py`), which `CI OK` requires on
  pull requests: it judges the total this run measured at its own merge commit, so it has no stale base, and its
  verdict names measured vs required percent, the scope and the least covered files (`TOOL ERROR` when the judge
  broke). There is no `merge-gate` workflow and no separate `merge-gate` or `coverage-floor` check.
- `ci.yml` `Sonar scan` (core only, ADR 0167): analyses the exact head on SonarQube Cloud, then `scripts/sonar_gate.py` waits for that analysis and its quality gate and asks again after an error answer, on every pull request of this repository (ordinary,
  `release/*`, `integrate/*` and the queue's `batch/*`) and on a push to main; not in the macOS lane, a schedule or a
  dispatch. `Sonar ratings` then judges that analysis. It is the only job with `SONAR_TOKEN` and must run no code of
  the checkout except `scripts/sonar_gate.py`, whose SHA-256 `ci.yml` pins and checks first (after a change, put the new
  digest there): no other `run` step, no local action, no install, no cache. Its `args` are the whole configuration, and no
  settings file of the checkout is read, since one could name another server or Java or shrink the scope: change the
  scope in `ci.yml`, never through a `sonar-project.properties`. The secret belongs in the environment `sonar`
  (`main` and `refs/pull/*/merge`); it is a full account token, rotated at least every 90 days (ADR 0167). SonarCloud's automatic analysis stays off for the
  project; with both on, the scanner refuses to run.
  A fork or Dependabot pull request gets no secret: the scan is skipped, `Sonar ratings` finds no analysis of the head
  and ends as TOOL ERROR, so `CI OK` is red, and the required check `SonarCloud Code Analysis` never appears. The way
  through: a maintainer reviews the change, then carries its commits on a branch of this repository with its own pull
  request (the merge queue's batch does the same), which is scanned like any other. Never use `pull_request_target`
  for it and never give the token to fork or Dependabot runs.
  SonarCloud down or slow: the scan or the ratings are red, and nothing goes around them (no skip, no
  `continue-on-error`, no exemption). Wait until it answers, then rerun the failed jobs. A final release is cut only
  from a main commit whose first attempt was green, so a main commit whose run hit the outage stays uncut: cut from the
  next main commit.
  A pull request opened with the workflow's own token starts no `pull_request` run and so has no scan: close and
  reopen it as a person.
- `update-prs.yml`: core keeps tested PR heads for the merge queue; plugin repositories update behind branches and
  approve the resulting CI runs. Closed code-scanning threads are resolved in both.
- `acceptance.yml`: `contents: read`, no secrets, publishes nothing; uploads `result.json`, which promotion reads. A
  candidate run (release wheel URL + sha256 + profile URL) is labelled `CANDIDATE_*`, never a public-path pass.
- `prepare-release.yml` (`make release`): opens the release PR `chore(release): vX.Y.Z` and dispatches CI on it (token-made
   PRs trigger none). A maintainer reviews all checks before merging. The owner decisions of 2026-11-22 in the root
   AGENTS.md allow replacing this review and the macOS PR lanes once #907 and #933 merge and the hosted chain is active.
- `release-chain.yml` ("Release", core only): the whole Core release in CI (`scripts/release_chain.py`): cut on a
  first-attempt green main tip, candidate CI (full, at most 3 attempts), merge as the owner (secret `RELEASE_TOKEN`) only
  if main has not moved since the candidate base, tag and Publish, PyPI, compose, the sharded `acceptance.yml` on both
  OSes (`workflow_call`), the `acceptance.json` marker, then Latest. Publish creates a Core release with `--latest=false`; nothing is Latest
  before its marker. Dispatch again to resume; a rerun of failed jobs never counts as acceptance. A rejected marker is
  superseded only by a person's tail dispatch from a moved main that accepts the same wheel and profile (never by the
  automatic dispatch-again); the rejection stays as `acceptance-run-RUN.json` (ADR 0172 amendment). Auto-cut and resume
  on a schedule only while `vars.AUTO_CUT` is `true`. A PR touching the chain runs it as a dry run. A dispatch with
  `dry_run`, `version` and `cut_sha` replans that cut from the given main commit and prints the plan, the gate and the
  candidate verdict of the version's release PR, pushing, merging and publishing nothing. With `probe` (from main
  only) the one token-bearing dry-run job pushes `release-probe/<sha7>`, opens a draft PR, checks the freeze post and
  main's required checks, then removes both. Main's tip is proven by its push run or, before that, by the merged PR's
  first-attempt run on the same tree; the merge waits for main's required checks; compose starts at the wheel asset.
  Only read-only dry runs are enabled initially. Enabling release writes, token probes, the freeze and the tail
  requires the protected freeze publisher and queue integration. Enable the producer's Latest change with the tail.
- `release-tail.yml` ("Release tail", core only): one release's tail after its tag, started by the chain: compose at
  the wheel asset, PyPI, the sharded acceptance, the verdict, the marker, Latest. One concurrency group per version,
  apart from the chain, so releases pipeline: N's tail runs while N+1 is cut and runs its candidate (at most two in
  flight); N+1's marker and Latest wait until N is terminal (accepted, or not accepted and so absorbed; a person may
  later supersede that rejection, see above).
- `release-freeze.yml` (core only): the check "Release freeze", red on every PR while another PR is the open release
  candidate; the chain posts it on all open PRs at the cut and after the merge. Not required by the ruleset yet: it is
  added after this workflow has been dispatched once, so every open PR carries the check first.
- `candidate.yml` (core only, `sm release rc`): cuts one candidate `vX.Y.ZrcN` on `release/vX.Y.ZrcN` from the newest
  tested main commit (`scripts/release_cut.py`, ADR 0114): stamp, Publish's release source check, then the branch and
  the tag in one atomic push with `RELEASE_DEPLOY_KEY` (environment `release`, hosted runner, push job, its last step
  only). A dry run until `release_cut.py ready` reads back `RELEASE_CHANNELS=edge`, rulesets B1/B2 on the exact
  `release/` branch, B3' and B4b on `refs/tags/v*rc*`, B4a on `refs/tags/v*`, environment `release` on `main` only,
  tag `v*rc*` on `macos-developer-id` (every tag pattern it admits key-created) and a stamped tree whose signing policy
  signs the candidate's tag, and for an rc PyPI holds less than 80% of its storage limit; the push job reads them back
  again. Finals keep the release pull request.
  While `RELEASE_CHANNELS` names `beta`, it cuts `vX.Y.Z` instead, the next number nobody used, and asks the `v*rc*`
  rules of every `v*` tag: such a candidate is published once as a pre-release, stays off PyPI, and its files become
  the release unchanged. Whether a version is a build, a candidate or a release is answered by
  `scripts/release_stage.py` alone (release branch and release record), never by "rc" in its name.
- `promote.yml` (core only, by a release operator): makes a candidate on Beta the Stable release with the very same files
  (`scripts/release_promote.py`): every proof about exactly this version, then the record `promotion.json`, the
  pre-release flag and Latest, then `pypi.yml` at the tag with the same wheel. A missing proof refuses by name. A dry run
  unless `apply` is set; dispatch it again to resume. It builds and signs nothing.
- `stable-update.yml` (core only): on a clean macOS VM installs today's Stable, updates to one candidate by
  `hz system update` on Beta, proves the versions of command line, service, Mac app and plugin, goes back and proves
  them again (`scripts/acceptance/stable_update.py`); beside it measures start, quiet CPU and memory of both versions
  on one Mac (`scripts/release_performance.py`). Its results, `stable-update.json` and `performance.json` on the
  candidate's release, are proofs of `promote.yml`. A dry run unless `apply` is set; no secret, and it refuses any Mac that is not thrown away.
- `accept-build.yml` (core only): the small acceptance of one build `X.Y.Z.devN`: Stable updates in place to its
  published wheel on Linux and macOS (`make test-upgrade`), then the build gets an `acceptance.json` with scope `build`,
  so hz and the channel file take it for Dev. `dev-build.yml` dispatches it.
- `channel-file.yml` (core only): signs and replaces `channels.json` on the release `channels`, which names the newest
  Beta and Dev (`docs/CHANNEL_FILE.md`, `scripts/release_feed.py`). Dark until the repository variable `CHANNEL_FILE` is
  `on`; then it runs daily, and a failure is urgent: after 7 days without a new file, Beta and Dev stop updating. Only
  its sign job may name environment `release-channel`, the only holder of `HEINZEL_CHANNEL_KEY`.
- `dev-build.yml` (core only; `scripts/dev_build.py`): dark until `RELEASE_CHANNELS` names `dev`. Builds main's head as
  `X.Y.Z.devN` when it is tested, something that ships changed and the last build is an hour old: the wheel alone, as a
  GitHub pre-release, never Latest, never on PyPI, without a Mac app. Pushes the tag with `RELEASE_DEPLOY_KEY`, starts
  `accept-build.yml`, and deletes builds (exact shape only) beyond the newest 10 that are 3 days old. The deleting has
  its own switch, `DEV_CLEANUP=on`. `publish.yml` ignores these tags.
- `pypi.yml`: manual dispatch on a version tag; verifies and promotes the exact signed official GitHub release
  wheel and sdist without rebuilding (a candidate `X.Y.ZrcN` and a promoted candidate upload their wheel
  alone), uploads only core with isolated trusted publishing in environment `pypi`.
- `release.yml`: manual dispatch for one optional plugin; never builds or tests core.
- `source-review.yml`: dispatch on the protected ref `trusted/source-review` only (`make review PR=<n>`); paid, tool-free
  review of one PR's source; fails closed unless live head, base and protected ref equal the dispatch; core only.
- `focused-job.yml`: core only; manual dispatch of one e2e lane or test ids, pytest ids, vitest files or the
  candidate's Browser journey (`browser-journey`, selector `journey`, Ubuntu only) on one hosted runner, testing only
  the dispatched branch (input `ref` must equal it); `os`, `kind` and `selector` are validated by
  `scripts/focused_job.py` and never pass through a shell. `contents: read`, no repository secrets (the read-only job
  token only, as in ci.yml's e2e), never writes the cache, 20 min; a diagnostic that gates nothing.
- `browser-image.yml`: core only; builds the Linux browser lanes' job container (`.github/browser-image/Dockerfile`:
  Ubuntu 24.04 by digest, Chromium and WebKit with their host libraries) on main only, weekly and when the Dockerfile
  or the Playwright pin changes; pushes `ghcr.io/<owner>/heinzel-ci-browsers` and attests its build provenance by
  digest. A reviewed PR copies the run summary's two lines into `.github/browser-image/pin`. `ci.yml`'s
  `Browser image` job (`scripts/browser_image.py`) uses the pin only when it matches the Playwright pin, is pullable
  without credentials and its provenance verifies; otherwise the lanes install on the runner as before, and a
  reachable image that fails verification fails `CI OK`.
- `fuzz.yml`: core only. `claude-review.yml`: the "Gate review" check on every PR; passes without a model call unless gate paths change. Gate changes require an Opus `VERDICT: APPROVE`, except that a confirmed Anthropic spending limit records a skip only when same-head review history has no rejection. Bots, forks and drafts require a human or agent review when automated review is enabled. The repository variable `CLAUDE_REVIEW=false` pauses model calls and records the operator skip in the run summary only when same-head review history is readable and has no rejection; restore `true` to resume.
- `docs.yml`: deploys to GitHub Pages when the repository is public or `vars.DOCS_PAGES` is `true`, else keeps an
  artifact (ADR 0082).


### Legacy focused plans (diagnostic compatibility only)

`FOCUSED_CI_PLANS` is the administrator-controlled, size-bounded JSON registry. Publish an entry only after
independent source and scope review. Use `<event>:<head>` for a known head. Before a normal main squash or batch
has a commit SHA, use `push-tree:<reviewed-result-tree>` and omit `head`. This key applies only to main push and
still binds the exact reviewed aggregate base, tree and diff. The resulting evidence records the real head SHA.
An entry has these fields.

- `schema` is 1. `event`, `ref`, `base`, `head` and `tree` bind the exact workload. Before opening a PR, use
  `refs/pull/*/merge` as its planning ref and compute the expected tree with `git merge-tree --write-tree BASE HEAD`.
  CI independently binds the real PR number and test merge with ordered parents `[base, head]`. Evidence records
  the actual tested merge commit. Provide an optional exact `commit` only when the GitHub merge SHA already exists.
  GitHub can report older PR and run base SHAs. Each reported SHA must be in the tested base's Git history. The
  protected judge requires the tested base to equal current `main` and rechecks `main` and the merge ref before
  its verdict.
- `diff_sha256` is the SHA-256 of `git diff-tree --no-commit-id -r --raw --no-abbrev --no-renames -z BASE TREE`.
  `changed` is its complete path-to-status map. Rename halves are reviewed as deletion and addition.
- `production` maps every changed and explicitly affected covered Python file to its Git blob ID in that tree.
  `mode` is `pr-scoped` when that map is nonempty, or `python-coverage-not-applicable` for a separately
  reviewed scope with no applicable Python coverage. `config_blob` is the tested `pyproject.toml` Git blob.
- `execution` maps the producer inputs in `scripts/focused_plan.py` to exact tested Git blobs. `selection` maps the
  supported lane names to owning test files or exact node IDs. `case_sha256` maps each lane to the digest of the
  compact sorted JSON array of its expected JUnit `[classname, name]` pairs. Review affected integration and
  native boundaries separately from the Python coverage denominator.

Run `python3 -I scripts/focused_plan.py --suggest BASE` in the checkout to get the advisory affected-selector
result. The selector's full or broad recommendations request an explicit bounded plan. They never schedule tests.
The protected judge replays the detached plan and checks the actual first attempt, job suite, uploaded artifact
identity and digest, exact case inventory, and source opportunities. An ordinary full pull request run counts by its
latest attempt, up to the third: every job passed in it or is kept from the attempt it passed in, `CI OK` ran last, and
the coverage comes from the executions that count. The protected evidence reader accepts a single
authenticated GitHub API delegation to numeric production-results storage, without forwarding credentials or proxies.
The focused integration verifier takes the expected aggregate base from the queue and emits
`focused-main/v1` evidence for the exact current main run. The queue still checks that base and the tested PR source.

The existing release source policy reviews and pins the candidate workflow and recorder before candidate use.
The canonical path also needs hosted qualification of job identities, artifact reads, required checks and queue
freshness before activation.
