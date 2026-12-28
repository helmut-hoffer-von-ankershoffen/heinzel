# AGENTS.md

Heinzelmännchen (`hz`) runs on a person's own computer, drafts a team's busywork and asks before anything leaves it. It is
a Python kernel plus modules: each operation is a CLI command, MCP tool and REST endpoint; a web app and native Apple apps
sit on top. The package and import name is `heinzel`, the command `hz`. Scope: [INTENT.md](INTENT.md).

## Where things are

| You change | It is in | Read first |
| --- | --- | --- |
| A command, tool or module | `src/heinzel/modules/` | skills `add-operation`, `add-module` |
| Kernel, services, types | `src/heinzel/kernel/`, `services/`, `spec/` | [kernel/AGENTS.md](src/heinzel/kernel/AGENTS.md), [ARCHITECTURE](docs/ARCHITECTURE.md) |
| CLI, REST, MCP or web server | `src/heinzel/heads/` | [ARCHITECTURE](docs/ARCHITECTURE.md) |
| The web app | `web/` | [design](design/README.md), [Mobile UI](docs/CODING_STANDARDS.md#mobile-ui) |
| A setting | the module's `ModuleSettings` class | [SETTINGS_UX](docs/dev/SETTINGS_UX.md), [SETTINGS_RESTART](docs/dev/SETTINGS_RESTART.md) |
| Mac, iPhone and iPad app | `apple/` | [apple/README.md](apple/README.md) |
| A plugin: Google, GitHub, Weather, Clock ... | not here: `plugins/heinzel-<name>/` in [heinzel-plugins](https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins) | its AGENTS.md, [PLUGIN_AUTHORING](docs/PLUGIN_AUTHORING.md) |
| Tests | `tests/` | [tests/AGENTS.md](tests/AGENTS.md) |
| CI and releases | `.github/`, `scripts/` | [.github/AGENTS.md](.github/AGENTS.md) |

Code, tests and commits follow [CODING_STANDARDS](docs/CODING_STANDARDS.md).

## Commands

`make setup` first; `make doctor` names what is missing and the fix. Try the CLI with `uv run hz ...`. Never pipe a make
target into `tail` or `grep` (`VERBOSE=1` streams everything).

| Task | Command |
| --- | --- |
| Fix lockfile, format, lint, generated docs, ATTRIBUTIONS.md, template files | `make fix` |
| Edit loop, seconds | `make check-fast` |
| Everything CI checks offline | `make check` |
| Tests by level | `make test-unit` / `make test-integration` / `make test-e2e` |
| Render, test, audit the plugin template (`AUDIT=0`: offline) | `make template-test` |
| Open the pull request: maintainers with `sm` | `sm ship WORKTREE --live` |
| Open the pull request: everybody else (`DRAFT=1`, `BODY_FILE=path`) | `make pr TITLE="feat(scope): ..."` |
| Why CI failed | `make ci-logs` |
| Repeat a failure only GitHub shows, in one job | `sm ci one dispatch BRANCH --test ID --kind e2e --os ubuntu-24.04 --throwaway --wait --cleanup` |

## Never

- Skip a hook, check or test, or weaken a rule, type check, limit or threshold. Fix the cause. When the same check fails
  twice, read its log and record the cause before pushing again.
- Push to `main`, stack pull requests or rebase a pushed branch: branch from `origin/main`, update with
  `git merge origin/main`.
- Name an employer, customer, colleague or internal project in files, commits, titles or comments: the repository is
  public. Never quote a term that `scripts/check_confidentiality.py` reports.
- Edit `CHANGELOG.md` or version numbers (the release process owns them), generated files (`docs/MODULES.md`,
  `CLI_REFERENCE.md`, `MCP_REFERENCE.md`, `CONFIGURATION.md`, `web/src/api/schema.d.ts`, the ADR index: `make fix`) or
  anything in `template/` that is a symlink or generated: edit the original.
- Import, install or test a concrete plugin in core (ADR 0094).
- Touch a branch someone else started before you read `gh pr view N` and `gh pr checks N`. Work in your own clone or
  worktree, one writer per set of files.

## Rules

- A new kind of let, head or dependency, or a change against an ADR in [docs/adr/](docs/adr/), needs a new ADR first
  (skill `write-adr`). The pull request that builds one adds its number to `implemented-by`, sets `implementation` to
  what the code now does and runs `make docs`. Numbers collide between open pull requests: take the next free one on
  `main` before merging and fix every reference.
- The pull request's title becomes the squash commit and drives changelog and version. Give a new dependency a reason in
  the commit body.
- Review a change that is not trivial (skill `review`) and resolve every Critical and Required finding.
- A standard set by a maintainer, a correction or a repeated instruction becomes the strongest check that can express it
  (skill `codify`).
- A new interaction in the web app extends the route/settings mobile sweep; fix contrast and target sizes in tokens and
  components, never by relaxing a rule.
- Big work merges dark: a flag in `src/heinzel/spec/_feature_flags.py`, checked with `feature_enabled`, both deleted
  when it ships (ADR 0115). What a person may still switch off moves to `SWITCHES` there and gets a yes-or-no setting of
  the same name, on by default. A flag hides behaviour, not schema changes.
- Sonar security findings: [docs/dev/SONAR_SECURITY.md](docs/dev/SONAR_SECURITY.md).

## Release and CI policy (owner decisions)

What the gates must allow; changed only on the owner's word. What each workflow does:
[.github/WORKFLOWS.md](.github/WORKFLOWS.md).

- Three channels: Dev, Beta and Stable (the default). Every build and candidate is published for Dev, and hz offers and
  installs only what passed its tests; on Dev a person can still name another version by its number (2026-12-26). Until
  0.9.99 is final (it gets a final of its own), candidates are `X.Y.ZrcN` and reach Dev only. 0.9.100 follows 0.9.99;
  from then on a candidate is built once under the plain next number and goes to Beta, a fix takes the next number, and
  the candidate that passes goes to Stable as the very same files, nothing rebuilt. Stable gets a release almost daily,
  only when a candidate passed. Plugins the same (2026-12-22).
- A candidate is a real, signed release from a tested commit of main, cut on demand or by the maintainers' own timer,
  with focused tests that always include install and update on macOS (2026-12-13, 2026-12-22). It is never Latest.
- A release needs the full suite (2026-12-22). Latest comes only after first-attempt acceptance. A started release runs
  on without a person, behind the same gates (2026-11-22). No scheduled releases: `AUTO_CUT` stays off (2026-12-22).
- To merge, a pull request needs `CI OK` and the Sonar gate on its exact head. No review is required (2026-11-28), Gate
  review is off (2026-11-27), and merges never pause for a release (2026-12-22), though the local driver of a final
  still freezes them today.
- An ordinary pull request runs the Linux tests its change can affect (2026-12-12), and the Mac and in-place upgrade
  jobs only when a selector picks them (2026-11-23). Main and finals run everything.
