# How CI/CD works, workflow by workflow

A reference: read the entry of the workflow you change. The rules for every change are in [AGENTS.md](AGENTS.md).

## Where macOS jobs run

Only on Apple silicon. Never add Intel macOS labels or runners; keep the bootstrap architecture check and
`make ci-macos-arm`, so an unexpected architecture fails closed. Preserve the full ARM coverage (Python versions, native,
browser, the native Mac app, release acceptance) and its limits.

- Trusted events (push, schedule, `workflow_run`, a pull request of this repository, a dispatch by the owner or this
  repository's workflows) run on the owner's Macs, one ephemeral VM per job, and wait for a VM: never a hosted
  fallback (owner, 2026-12-11). Fork pull requests and dispatches by others run on hosted `macos-latest`. The
  owner's switch `SELF_HOSTED_MAC=off` sends everything to hosted runners.
- `runs-on` is the routing expression in `tests/_mac_runner.py`. CI jobs ask for `self-hosted` + `heinzel-mac-ci`, which
  every host registers; release jobs for `self-hosted` + `heinzel-mac`, which only a host allowed to run them registers
  (owner, 2026-12-11: the Mac mini, the Mac mini Pro and the MacBook Air). The hosts give a freed machine to a waiting
  release job first, so a release's own Mac acceptance shards ask for `heinzel-mac` too; those of a pull request's dry
  run are CI jobs. The long jobs `macos-web` and `macos-supervised` also ask for `heinzel-mac-fast`, which the slower
  Air does not register, while the variable `MAC_FAST_LABEL` is `on`. Host labels such as `mini-pro` are for diagnostics
  only.
- The hosts serve waiting jobs in this order: a release, main, batches, single pull requests, schedules. It is a head
  start of up to 90 minutes, not a wall, so nobody waits for ever. GitHub gives a new machine any waiting job its labels
  allow, so a job also names its urgency while the variable `MAC_ORDER_LABELS` is `on`: `heinzel-mac-batch`,
  `heinzel-mac-pr` or `heinzel-mac-later` (a schedule); main and a release's pull request name none. A machine started
  for main's job then lacks the other three. Set the variable only when every host registers them, or jobs wait for ever.
- Jobs with signing or publishing secrets (`publish.yml`, `release-ios.yml`) run there only for a push or an owner
  dispatch on `main` or a `v*` tag of this repository, never for a pull request. The secrets stay in protected
  environments, the signing identity goes into a temporary keychain, and the VM is destroyed after the job.
- A run uses at most six Mac jobs: `macOS tests` (integration sessions 1, 3, 5 and 7, `macos_specific`; a pull request's
  selected tests), `macOS unit and integration tests` (a quarter of the unit tests, integration sessions 2, 4 and 6) and `macOS
  unit tests` (the other three quarters), both only when the whole Mac suite runs, `macOS web end-to-end` (`web-1`, `web-3`,
  `web-5`, `web-6`, `web-8`), `macOS supervised and web end-to-end` (`supervised`, `web-2`, `web-4`, `web-7`, `web-9`) and `macOS apps and CLI end-to-end`
  (`cli`, Notifier, Apple build). A job's `if` is the union of its parts, each step tests its own part, and a failed
  part does not stop the next. The matrices `setup`, `test`, `e2e` and `electron` are Linux only.
- The `macos_specific` tests are unit and integration tests too, so when the whole Mac suite runs its sessions run them,
  and the step of that name only launches the built Notifier (`MACOS_ONLY=e2e`). Otherwise it runs all of them.
- A Mac job of an ordinary pull request ends at once, red, when a Linux test of its run has already failed
  (`scripts/linux_refused.py`): the run is refused and its fix starts a new one. An outage does not count, and a Mac job
  that somebody repeats by itself runs. `batch/*`, `release/*` and `integrate/*` pull requests and main run in full.
- A Linux job checks out one commit. One that reads history fetches main's and its own with `scripts/fetch_history.py`,
  `--tags` where it reads tags: no `fetch-depth: 0`, which brings every branch (330 MiB instead of 40). The script limits
  each try and repeats one that fails or gets no answer once, which the job's page says. The secret scan takes all.
- Job caps follow the measured p95 in `tests/fixtures/ci/macos_sessions.toml` (`tests/unit/ci_macos_budget_test.py`).

## What runs when

| Event | Scope |
| --- | --- |
| Push to main, nightly, dispatch, `release/*` and `integrate/*` pull requests | everything, Linux and macOS |
| Ordinary pull request | the Linux tests its change can affect; Mac jobs only when it can behave differently on macOS (owner, 2026-12-12) |

- **Doubt means everything.** CI, build, dependency, script, kernel, fixture and unknown paths, a deleted or renamed
  file, 200 or more files, or a failed selector take the full run (`scripts/ci_focus.py` on `scripts/affected.py`).
  Only clearly platform-neutral changes skip the Mac (`[select] neutral` in `contexts.toml`, `platform_neutral` in
  `scripts/contexts.py`).
- A focused run measures the selected tests once. Below 350 test files, Coverage runs them directly. At 350 or more,
  the four Coverage tests jobs share the files by their measured Linux costs. Coverage checks each part's selection
  and combines the four measurements. Both paths require 90 percent of the changed executable lines under
  `src/heinzel/`. Main and full runs enforce the whole-project floor. Every lane keeps its job name and records in
  its summary when another job ran its tests.
- The in-place upgrade job, like the macOS unit and integration tests, runs on a pull request only when the upgrade
  selector picks update, lifecycle, kernel, spec or upgrade paths; it always runs on main and on release commits (owner,
  2026-11-23).
- When the selector picks them, macOS unit and integration run only the tests of the changed paths that can behave
  differently on a Mac (owner, 2026-12-13): installer, updater, daemon and launchd, lifecycle, launcher, the Apple and
  desktop apps, build, CI and lock files, and Python that names subprocess, signals, sockets, `os.kill`, home or temp
  paths (`mac_relevant` in `scripts/ci_focus.py`, `[select] mac_python` in `contexts.toml`). This holds even when Linux
  runs everything. The same doubts run the full Mac suite, and so do Mac-relevant paths that select no test; only a
  change without a Mac-relevant path runs none.
- The macOS-specific tests start for a path of `[select] macos` or `mac_python_paths`, the Apple build for one of
  `[select] apple_paths`.
- `Plugins in the browser` runs the browser tests of the standard app's plugins on the pull request's wheel when the web
  app, the web server or the plugin interface changed: what the composition runs after publishing. The plugins come from
  the pinned heinzel-plugins commit, the same as the Consumer jobs'. When a plugin's own test is what is outdated, ship
  that test in heinzel-plugins first, then move the pin (`ci.yml`, three times, and `CONSUMERS_PLUGINS_REF`).
- `CI OK` passes a job the selection skipped and fails on a selected job that failed, was cancelled or did not run. It
  names a job no runner took as abandoned: an infra failure.
- A test the selection misses fails on main: fix the selection with that fix (`tests/unit/ci_focus_test.py`).
- A red nightly or main macOS lane blocks the next final release. An `integrate/*` pull request runs a release's
  complete matrix but records no candidate source.
- PR matrices use `fail-fast: false`. The pre-push hook is capped at lint, types and related tests (every failure in one
  pass, target 120 s, never the whole unit suite).

## Each workflow

- Required to merge: `CI OK` from GitHub Actions and `SonarCloud Code Analysis` from the Sonar integration.
- An ordinary full pull request run counts by its latest attempt, up to the third: every job passed in it or is kept from
  the attempt it passed in, `CI OK` ran last, and the coverage comes from the executions that count.
- `ci.yml` tests on Linux in twelve `Test` jobs side by side: six unit lanes (`unit-1` to `unit-6`) and six integration
  lanes (`integration-1` to `integration-6`, `make test-parallel TEST_LEVELS=integration-1`), cut by each file's measured
  cost (`lane_costs.toml` of the level), each one session of at most 7 minutes. A lane that fails, is cancelled or hits
  its limit makes `CI OK` red. A lane near 7 minutes needs cheaper tests or new costs, not a higher limit.
- `ci.yml`: two `Web component tests` jobs (`make test-web WEB_PART=1/2`) run the web app's Vitest suite, each file in
  one of them, in every full run in which `Lint, contracts and types` runs.
- `ci.yml`: four `Coverage tests` jobs (`make test-cover`) measure a full run; the `Coverage` job combines them
  (`make coverage-combine`), fails unless all four passed and alone judges 90 percent. `Coverage floor`
  (`scripts/coverage_floor.py`) judges the total this run measured at its own merge commit; `TOOL ERROR` means the
  judge broke. There is no `merge-gate` workflow and no separate `merge-gate` or `coverage-floor` check. Forks are
  read-only.
- `ci.yml` `Sonar scan` (core only, ADR 0167): analyses the exact head on SonarQube Cloud, up to twice more when
  SonarCloud answered with a server error or not at all (`scripts/sonar_scan.py`), then `scripts/sonar_gate.py`
  waits for that analysis and its quality gate; `Sonar ratings` judges it. On every pull request of this repository and
  every push to main; not in the macOS lane, a schedule or a dispatch.
  - It is the only job with `SONAR_TOKEN` (environment `sonar`, a full account token, rotated at least every 90 days)
    and must run no code of the checkout except `scripts/sonar_scan.py` and `scripts/sonar_gate.py`, whose SHA-256
    `ci.yml` pins and checks first: after a change put the new digest there. No other `run` step, no local
    action, no install, no cache.
  - Its `args` are the whole configuration: change the scope in `ci.yml`, never through a `sonar-project.properties`.
    SonarCloud's automatic analysis stays off; with both on, the scanner refuses to run.
  - A fork or Dependabot pull request gets no secret, so `CI OK` is red and the Sonar check never appears. The way
    through: a maintainer reviews the change, then carries its commits on a branch of this repository with its own pull
    request. Never use `pull_request_target` for it and never give the token to fork or Dependabot runs.
  - SonarCloud down for minutes: red, and nothing goes around it. Wait, then rerun the failed jobs. A final is cut only
    from a main commit whose first attempt was green: cut from the next main commit.
  - A pull request opened with the workflow's own token starts no run and has no scan: close and reopen it as a person.
- `moved-clock.yml` (`scripts/moved_clock.py`): once a day runs the unit and integration level 2, 40 and 400 days
  ahead and names the tests that fail only then, as warnings and in the one issue "Tests that will fail on another day".
  Never on a pull request: the merge queue waits for every check on a head, also one that nothing requires.
- `update-prs.yml`: core keeps tested PR heads for the merge queue; plugin repositories update behind branches and
  approve the resulting CI runs. Closed code-scanning threads are resolved in both.
- `pr-text.yml` ("Pull request text", core only, `scripts/changelog_news.py`): says in a notice when the text of a
  `feat`, `fix` or `perf` has no line `What is new: ...` ([the rule](../docs/dev/WHAT_IS_NEW.md)). It stays green, so the
  merge queue never waits for a text. A run of its own, so that editing the text runs it again and nothing else.
- `acceptance.yml`: `contents: read`, no secrets, publishes nothing; uploads `result.json`, which promotion reads. Its
  macOS shards lend the harness (never hz) the job's read-only token, because our Macs share one address and its 60
  anonymous GitHub requests an hour; the Linux shards must stay without one, the reducer checks it. A
  candidate run (release wheel URL + sha256 + profile URL) is labelled `CANDIDATE_*`, never a public-path pass. A pull
  request's dry run takes the newest published candidate, accepted or not, when it is newer than PyPI's latest, else the
  public path; no release counts its receipt.
- A final is cut and merged by the local driver, `sm release drive X.Y.Z`; `release-tag.yml`, `publish.yml` and
  `release-tail.yml` then run in Actions.
- `prepare-release.yml` (`make release`): the way without `sm`. It opens the release PR `chore(release): vX.Y.Z` and
  dispatches CI on it (token-made PRs trigger none); a maintainer reviews and merges it.
- `release-chain.yml` ("Release", core only, `scripts/release_chain.py`, ADR 0172):
  **today only a dry run.** A real run, `probe` and so `sm release VERSION` stop with an error until the protected freeze
  and the queue integration are built. A PR touching the chain runs it as a dry run; a dispatch with `dry_run`, `version` and
  `cut_sha` replans that cut and prints plan, gate and candidate verdict. Built for later: cut on a first-attempt green
  main tip, candidate CI (full, at most 3 attempts), merge as the owner only if main has not moved, tag and Publish. The
  schedule does nothing unless `vars.AUTO_CUT` is `true`, which the owner decided against.
- `release-tail.yml` ("Release tail", core only): everything after the tag of a final or a candidate: PyPI, compose at
  the wheel asset (an rc's app is composed beside the upload and published only once PyPI serves that wheel), the
  sharded `acceptance.yml` on both OSes, the verdict, the marker `acceptance.json`, then, for a final, Latest. One
  concurrency group per version, so tails overlap; a marker waits until every older release is terminal.
  **A verdict counts only from a run's first attempt: repeat acceptance by a new dispatch, never by a rerun.** A
  rejected marker is replaced only by a person's dispatch from a main that moved since and accepts the same wheel and
  profile; the rejection stays as `acceptance-run-RUN.json`.
- `release-page.yml` ("Release page", core only, `scripts/release_page.py`): after an accepted release it turns
  superseded candidates into drafts, so that installed versions, which read only the first page of the public list, find
  Stable there. A dispatch by hand is safe: it hides nothing while the page fits.
- `release-rerun.yml`: reruns failed jobs: on any branch, on attempts 1 and 2, a job no runner took or a failed fetch; on
  any branch but a release one, once, a job whose test sessions ran out of their time and named no failing test: its
  machine was too slow; on main, once, a stray failure of at most two jobs; on a release candidate, once, a known flake
  (`.github/known-flakes.toml`).
- `release-control.yml`: the operator's surface of a release (status, hold, resume, retry, waive, abort, replace-tag), only
  for actors in `vars.RELEASE_OPERATORS`.
- `release-freeze.yml`: its job is switched off and always shows as skipped.
- `candidate.yml` (core only, `sm release build`): cuts one candidate `vX.Y.ZrcN` on `release/vX.Y.ZrcN` from the newest
  tested main commit (`scripts/release_cut.py`, ADR 0114): stamp, Publish's release source check, then the branch and
  the tag in one atomic push with `RELEASE_DEPLOY_KEY` (environment `release`, hosted runner, push job, its last step
  only). A dry run until `release_cut.py ready` reads back `RELEASE_CHANNELS=rc`, rulesets B1/B2 on the exact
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
- `channel-proof.yml` (core only): on a clean Linux machine a published hz on Stable, a person who chooses Dev, and from
  there only hz's own automatic updater, then the way back (`scripts/acceptance/channels.py`). After every release tail,
  from the accepted candidate before and from today's Stable. Red means that people who choose Dev get no update. When
  only GitHub's used-up hourly limit for the machine's address kept hz from the test, it runs once more on a fresh machine.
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
- `fuzz.yml`: core only.
- `claude-review.yml` ("Gate review"): switched off since 2026-11-27, so no check of that name appears. When it is on,
  it asks a model only when gate paths change and then requires `VERDICT: APPROVE`; bots, forks and drafts need a
  human or agent review. `CLAUDE_REVIEW=false` pauses the model calls. It reads the prior owner decisions from the
  section "Release and CI policy (owner decisions)" of the root AGENTS.md: keep that heading.
- `docs.yml`: deploys to GitHub Pages when the repository is public or `vars.DOCS_PAGES` is `true`, else keeps an
  artifact (ADR 0082).

## Legacy focused plans

Switched off: `ci.yml` sets `focused_mode` to empty, so the job `Focused tests` never runs and the variables
`FOCUSED_CI_PLANS*` select nothing. The format and its judge live in `scripts/focused_plan.py` and
`scripts/focused_gate.py`. Don't publish new entries.
