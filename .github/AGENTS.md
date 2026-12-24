# AGENTS.md — CI/CD

Rules for every change here. What each workflow, lane and runner does: [WORKFLOWS.md](WORKFLOWS.md). Read the entry of
the one you change and keep it true.

- Pin actions to full SHAs with the tag as a comment (`gh api repos/<o>/<r>/commits/<tag> --jq .sha`).
- Set `permissions: {}` at the top and least privilege per job; set `persist-credentials: false`.
- Pass untrusted `${{ }}` into `run:` only via `env:`.
- Run scripts through an interpreter (`bash scripts/x.sh`, `uv run --script scripts/x.py`), never by path: plugins get
  them without the executable bit.
- Matrices of a pull request use `fail-fast: false`. `make lint` runs actionlint and zizmor.
- Workflows shared with plugins are symlinked into `template/`; the template's `ci.yml` is generated from ours
  (`make fix`).
- Review the exact head of a workflow or gate change independently before merging.

## Macs

- Apple silicon only, checked by the bootstrap and `make ci-macos-arm`: an unexpected architecture fails closed.
- Trusted events run on the owner's Macs, one VM per job, and wait for one: never a hosted fallback (owner, 2026-12-11).
  Fork pull requests and dispatches by others run on hosted `macos-latest`, never on the owner's Macs.
- Jobs with signing or publishing secrets run there only for a push or an owner dispatch on `main` or a `v*` tag, never
  for a pull request. The secrets stay in protected environments, the identity in a temporary keychain.
- Job limits follow measurements (`tests/fixtures/ci/`). A lane near its limit needs cheaper tests, not a higher limit.

## What runs when

| Event | Scope |
| --- | --- |
| Push to main, nightly, dispatch, `release/*` and `integrate/*` pull requests | everything, Linux and macOS |
| Ordinary pull request | the Linux tests its change can affect; Mac jobs only when it can behave differently on macOS (owner, 2026-12-12) |

- **Doubt means everything:** CI, build, dependency, script, kernel, fixture and unknown paths, deleted or renamed
  files, 200 or more files or a failed selector take the full run. A test the selection misses fails on main: fix the selection
  with that fix (`tests/unit/ci_focus_test.py`).
- A green lane of a pull request does not mean that its suite ran: the job summary says so. `CI OK` passes what the
  selection skipped and fails on a selected job that failed, was cancelled or did not run.
- Required to merge: `CI OK` and `SonarCloud Code Analysis`.

## Traps

- A release's acceptance counts only from a run's first attempt: repeat it by a new dispatch, never by a rerun.
- `Sonar scan` is the only job with `SONAR_TOKEN` and runs no code of the checkout except `scripts/sonar_gate.py`, whose
  SHA-256 `ci.yml` pins: put the new digest there after a change. Never give the token to fork or Dependabot runs and
  never use `pull_request_target` for them: such a pull request stays red. A maintainer reviews it and carries its
  commits on a branch of this repository with its own pull request.
- A pull request opened with the workflow's own token starts no run: close and reopen it as a person.
- Whether a version is a build, a candidate or a release is answered by `scripts/release_stage.py` alone, never by "rc"
  in its name.
- When a plugin's own browser test is what is outdated, ship it in heinzel-plugins first, then move the pin (`ci.yml`,
  three times, and `CONSUMERS_PLUGINS_REF`).
- `release-chain.yml` does only dry runs and `release-freeze.yml` is switched off. A final goes through
  `sm release drive X.Y.Z` (without `sm`: `make release`, which runs `prepare-release.yml`), a candidate through
  `candidate.yml`, and a candidate that passed on Beta becomes Stable through `promote.yml`.
