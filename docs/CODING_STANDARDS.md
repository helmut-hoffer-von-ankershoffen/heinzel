# Coding standards

These standards apply to Heinzelmännchen and to every plugin scaffolded from its template. Tools enforce most of them; where a
tool and this document disagree, this document wins and the tool configuration is the bug.

Each rule has a reason. If a rule gets in your way, change the rule in a pull request — don't work around it.

## Principles

1. **Explicit beats magic, declared beats discovered-by-convention.** Modules declare `module = Module(...)`;
   operations are decorated; services are registered by type. The kernel finds declarations; it never guesses.
2. **One way to do a thing.** One way to add a command (an operation), one way to inject (by type), one way to fail
   (`HeinzelError`), one way to configure (`HZ_*` settings).
3. **Small, composable pieces.** A module does one thing. A function does one thing. Prefer adding a module over
   growing one.
4. **Heads are views.** Business logic never knows whether it is called from a terminal, an MCP client or HTTP.
5. **Agents are first-class users.** Every operation has a docstring, typed parameters with descriptions, and a
   JSON-serializable result, so an agent can call it as reliably as a person.

## Python

- **Version:** Python 3.15+. Use modern syntax: PEP 695 generics (`def f[T](x: T) -> T`), `X | None`,
  `match` where it reads better than `if` chains.
- **Typing:** everything in `src/` is fully typed and passes `mypy --strict` and `pyright` strict. `Any` is allowed
  only for free-form JSON and forwarded `**kwargs`, with a `# noqa: ANN401` stating which. `cast` needs a reason
  if it isn't obvious. No `# type: ignore` without an error code.
- **Configuration:** `ModuleSettings` subclasses declared with `@module.settings`, every field with a plain `title`
  and `description` and a schema that picks the right control in Settings
  ([SETTINGS_UX](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/blob/main/docs/dev/SETTINGS_UX.md)); never
  read `os.environ` directly in modules.
- **Data:** pydantic models for anything that crosses a boundary (operation results, settings, files).
  Frozen dataclasses with `slots=True` for internal value objects.
- **Errors:** raise `HeinzelError` with a message written for the person or agent who will read it — what went wrong
  and what to do. When the input was wrong, "what to do" is a command line that would work, for the same key or
  argument the user typed (e.g. `hz system config set clock.zones '["Europe/Berlin", "Asia/Tokyo"]'`). Other
  exceptions are bugs. Catch broad exceptions only at isolation boundaries and comment why.
- **Side effects:** no work at import time beyond declarations. No global mutable state except declared module
  objects. Subprocesses take argument lists, never `shell=True`.
- **Names:** say what a thing is (`PluginService`, `installed()`), not how it is built. Private helpers start with
  `_`; modules expose their API through `__init__.py` and `__all__`.
- **Docstrings and comments:** see [Comments and docstrings](#comments-and-docstrings).
- **Formatting and lint:** `ruff format` and `ruff check` with `select = ["ALL"]`. Ignored rules are listed with a
  reason in `pyproject.toml`. Line length 120.
- **Logging:** structured events, see [Structured logging](#structured-logging).

## Structured logging

Logs are events with fields, not sentences
([ADR 0138](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/blob/main/docs/adr/0138-log-structured-events-with-stdlib-logging.md)).
The helper is `heinzel.kernel._logging`, on top of stdlib `logging`.

- The message is a stable event name, `area.operation.step` in lower case. Everything that varies is a field:
  `operation`, `step`, `plugin`, `version`, `path`, `outcome` (`ok` | `error` | `skipped`), `duration_ms`,
  `error_type`, `error`, `reason`. Never an f-string, `%`, `+` or `.format` in a logger call.
- Every step of an install, update, plugin install, app open or recovery and first run is wrapped in `step`: one
  start event, one outcome event with its duration. An error carries the same facts as the two-line message the
  person sees.
- One operation, one `correlation_id`: wrap it in `correlate()`; the outermost `step` starts one if none is set.
- No secrets: keys naming a token, secret, password, API key, authorization, cookie, credential or email are
  redacted whatever their value; still, don't log them.
- Levels: `DEBUG` developer detail, `INFO` steps and their ok or skipped outcomes, `WARNING` recovered degradation,
  `ERROR` a failed step. Log files use `JsonFormatter` (one JSON object per line), terminals `TextFormatter`.
- Test the events for the success and the failure case: attach a handler and compare `record_fields(record)`.

```python
from heinzel.kernel._logging import correlate, get_logger, log_event, step

log = get_logger("desktop")

with correlate():
    with step(log, "desktop.install.download", version=version, path=str(target)) as running:
        size = download(url, target)
        running.note(bytes=size)
    if installed == version:
        log_event(log, "desktop.install.copy", outcome="skipped", reason="already installed", version=version)
```

`tests/unit/logging_standards_test.py` fails on a formatted logger call under `src/heinzel` outside its allowlist of
older files, and the allowlist may only shrink.

## Comments and docstrings

Code says *what* and *how*; docstrings say what something is for; comments say *why*. Each rule below is checked by a
tool where one exists, and by the `critic` agent in review otherwise.

| Rule | Checked by |
| --- | --- |
| Every public module, class, function and method has a Google-style docstring | ruff `D` |
| The first line is one sentence that works as help text: operations' first lines *are* the CLI help, the MCP tool description and the OpenAPI summary | ruff `D`, `critic` |
| `Raises:` lists what a caller can catch, including exceptions raised by callees; `Yields:` says what a generator yields | ruff `DOC501`, `DOC402` (pydoclint) |
| `Args:` only where names and types don't say it all; operation parameters are described with `Field(description=...)` instead, because every head shows it | `critic` |
| `Returns:` only when the type and summary line don't make it obvious | `critic` |
| Comments explain *why* — a constraint, a trade-off, a link to an ADR or an upstream issue — never *what* the next line does. If a *what* comment seems needed, rename or extract instead | `critic` |
| No commented-out code; delete it, git remembers | ruff `ERA001` |
| TODOs are `# TODO(owner): what and why`, ideally with an issue link; they are debts, not decoration | ruff `TD` |
| Every `noqa` and `type: ignore` names its rule and says why: `# noqa: BLE001 - isolate broken plugins` | ruff `PGH`, mypy `ignore-without-code`, `critic` |
| No change-log comments ("added X", "fixed Y"); that's what commits and CHANGELOG.md are for | `critic` |
| Markdown follows the [Documentation](#documentation) rules: first sentence is the point, short sentences, links instead of repetition | `docs-reviewer` |

## Architecture rules

These keep the modulith a modulith. See [ARCHITECTURE.md](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/blob/main/docs/ARCHITECTURE.md) and the [ADRs](adr/README.md).

| Layer | May import | Must not import |
| --- | --- | --- |
| `heinzel.kernel` | stdlib, pydantic, pluggy, rich (types only) | `heinzel.heads`, `heinzel.modules` |
| `heinzel.modules.*` | `hz` (public API), its own submodules | `heinzel.heads`, other modules' private `_` files |
| `heinzel.heads.*` | `heinzel.kernel`, typer/rich (CLI) | `heinzel.modules` (heads discover, never import) |
| plugins | `hz` (public API only) | `heinzel.kernel._*`, `heinzel.modules.*`, `heinzel.heads.*` |

- A module talks to another module through services injected by type, never through private imports.
- An operation is a thin function: validate input via types, call a service, return a model.
- Services hold the logic and are unit-testable without any head.
- `render=` hints are the only presentation code a module may contain.

## Tests

We follow the test taxonomy of a public SDK (Martin
Fowler's solitary vs. sociable distinction). Every test carries **exactly one** marker; the suite refuses others.
The `heinzel.testing` pytest plugin enforces the markers and the timeouts below, in Heinzelmännchen and in plugins.

| Marker | What it tests | Collaborators | Network | Timeout |
| --- | --- | --- | --- | --- |
| `unit` | One layer of one module in isolation | Mocked, except shared kernel utilities | Never | 5 s of CPU time; a hang ends after 60 s |
| `integration` | Interactions across layers (head → kernel → module → service) or between modules | Real objects, real file I/O, real subprocesses; external services mocked | Never | 15 s of CPU time; a hang ends after 60 s |
| `e2e` | Complete workflows as a user runs them (`uv tool install`, `hz system plugin add`) | Everything real | Yes | 120 s, or longer set on the test; ≥ 5 min ⇒ also `long_running` |

A unit test is judged by the CPU time it used, with the child processes it waited for, so a stalled machine turns none
red. When only its wall time is over 5 s, it runs once more with fresh fixtures: over 5 s again and it fails, for it
sleeps or waits; otherwise it passes and the summary names it. On your own machine, at a load of more than 1.5 per CPU,
it is only named: there CI tells. `@pytest.mark.timeout(N)` on a unit test sets N in place of the 5 s.

An integration test is judged the same way, with its 15 s or its own N. It may run processes side by side, so it is too
slow only when both its CPU time and its wall time are over the limit.

A process that a unit or integration test runs to its end gets `timeout=process_hang()` from `heinzel.testing`: that limit
ends a hang and never judges speed. A short limit belongs only to the code under test. Then nothing may have to win a race
against it: let the limit pass when the test says so, with a clock of its own.

GitHub's Linux takes up to three times the CPU time of a Mac. So the end of every run names the tests above 30 % of their
limit, and in Core, whose `pyproject.toml` sets `hz_cheap_tests`, a new or changed one above 40 % fails on your machine.
A test that `origin/main` has like this, in any file, is only named. Simulate fewer hours, take larger steps or share one
fixture, and keep what the test proves. Never raise its limit for that.

- File names end in `_test.py` and mirror `src/`: `tests/unit/kernel/kernel_test.py` tests `src/heinzel/kernel/_kernel.py`.
- Arrange–act–assert, one behaviour per test, names that state the behaviour:
  `test_disabled_modules_and_their_submodules_are_blocked`.
- Assert on outcomes (return values, JSON output, files), not on implementation details.
- Coverage: ≥ 90 % branch coverage for unit + integration. New code should be fully covered; an uncovered line
  needs a reason.
- Tests don't read the wall clock: inject a fixed clock (`clock=` on services). An assertion on elapsed time (linear
  time, a budget) is a performance test: it carries `@pytest.mark.perf` besides its level, `make check-fast` and
  `make test` skip it, and `make test-perf` runs it in CI.
- No sleeping, no ordering dependencies, no shared mutable fixtures. Tests run on macOS and Linux, Python 3.15.

### Quarantine

A flaky test gets its root cause fixed; it is never loosened, skipped, given a higher limit or rerun until green.
In the core repository (plugins have no quarantine), while the fix is being built, an entry in `tests/quarantine.toml` takes the test out of the required jobs, so one
known flake cannot block every merge and release:

- An entry names one test (`tests/<level>/<file>_test.py::<name>`, or a parametrized case), a bead that tracks the
  fix, `added`, `until` (at most 7 days after `added`) and a one-line `reason`. At most 8 entries.
- Every ordinary pytest run leaves such a test out and names it in its summary; `HZ_QUARANTINE=only` runs only the
  quarantined tests, `HZ_QUARANTINE=include` runs everything. A test named by node id on the command line always runs.
- CI's `Quarantine (<os>)` jobs run them where the full suite runs (main, daily, dispatch, release candidates), retry
  a failure up to 3 times and report each result in the job summary and the `quarantine-report-<os>` artifact. They
  never block and are not part of `CI OK`.
- Past `until` the test is back in the required jobs and the required `Quarantine registry` job (`make
  quarantine-check`) fails until the test is fixed or the entry removed. A malformed registry fails every test run.
- Removing the entry is part of the fix. Adding, extending or editing an entry needs an independent review.

## Commits, branches and releases

- [Conventional Commits](https://www.conventionalcommits.org): `type(scope): summary` in the imperative; the whole
  first line ≤ 72 characters (a squash merge may append ` (#12)`). Types: `feat`, `fix`, `perf`, `refactor`, `docs`,
  `test`, `build`, `ci`, `chore`, `style`, `revert`. Breaking changes: `!` after the type or a `BREAKING CHANGE:`
  footer. Commitizen's `schema_pattern` in `pyproject.toml` enforces this in the commit-msg hook, `make commits`
  and CI.
- Security fixes use the `security` scope (`fix(security): ...`); commits that resolve a `CVE-…` or `GHSA-…` name it
  in the body. Both land in the changelog's **Security** section. Breaking changes (`!` or a `BREAKING CHANGE:`
  footer) land in **Breaking changes**, with the footer's explanation.
- Scopes are optional; Heinzelmännchen's are `kernel`, `cli`, `heads`, `ai`, `system`, `setup`, `heinzel`, `workflow`,
  `team`,
  `org`, `plugin`, `template`, `ci`, `docs`, `adr`, `agents`, `dx`, `security`, `release`, `deps`, `web`, `chat`,
  `graph`, `report`, and the
  first-party plugins `clock`, `github`, `atlassian`, `google`, `zoom`. A plugin's scopes are its own module and area names.
- One logical change per commit; the body says *why*.
- `main` changes only through pull requests ([ADR 0013](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/blob/main/docs/adr/0013-pull-request-based-development-and-releases.md)).
  They are squash-merged; the PR title must be a conventional commit and becomes the commit on `main`.
- The text of a `feat`, `fix` or `perf` pull request has the line `What is new: <one sentence for the person who uses
  hz>`, or `What is new: nothing`. hz shows these sentences as "What's new". `scripts/pr.sh` wants the line, CI only
  says that it is missing ([the rule](dev/WHAT_IS_NEW.md)). The sentence says what a person can do, or no longer has to
  put up with, without our words for parts of the program.
- Releases are pull requests too, opened by the Release workflow; merging one tags and publishes it.
- An integration pull request (a release assembled on an `integrate/*` branch, one squash commit) lists every
  change in its body so the changelog gets one entry each: put the release summary first, then the block
  `uv run --script scripts/integration_changelog.py --head integrate/NNN --changelog CHANGELOG.md` prints. The
  release script expands it (`scripts/changelog_combines.py`); a published section is corrected in a PR with
  `changelog_combines.py CHANGELOG.md --version X.Y.Z --body SHA=FILE`. The block lists user-facing changes
  without tracker codes and counts build, CI, test and tooling changes in one Maintenance entry; `--code ID`
  strips a leading tracker code the script cannot recognize. A change undone on the branch is left out with the
  change that undid it: git reverts are found; name a hand-made undo with `--drop "TITLE"` (both commits). The
  block keeps the reviewed list as `- Drops ...` lines; `--body FILE` reads them back from the current PR body.
- Versions follow [SemVer](https://semver.org) and are derived from commits by git-cliff. While on 0.x, `feat`
  bumps the minor version, everything else the patch version.

## Security

- No secrets in code, tests, fixtures or logs. Configuration comes from `HZ_*` environment variables.
- Dependencies have lower bounds and are locked in `uv.lock`; `make audit` (pip-audit) must pass.
- GitHub Actions are pinned to commit SHAs, run with least-privilege `permissions`, never persist credentials,
  and pass [zizmor](https://docs.zizmor.sh).
- Release artifacts carry build provenance attestations.
- Subprocesses: argument lists only, executables resolved with `shutil.which`, user input never interpolated into a
  shell string.
- See [SECURITY.md](../SECURITY.md) for reporting vulnerabilities.

## Documentation

- [INTENT.md](../INTENT.md) states why Heinzelmännchen exists; change it only with the maintainers.
- Every significant decision is an [ADR](adr/README.md) in MADR format, numbered, never rewritten once accepted — superseded.
- README explains how to use Heinzelmännchen; AGENTS.md how to work on it; this file how to write code for it.
- Docs are part of the change: a pull request that changes behaviour updates the docs in the same commit.

## CLI progress and prompts

Typer renders with Rich, so long commands use the shared helpers in `heinzel.heads.cli._progress` and never print nothing for more than a second.

- Progress and prompts go to stderr; stdout carries only the result. A redirected stderr gets no ANSI codes and no spinner.
- A failure prints `Error: <message>` on stderr and exits 1. Under `--json` it is one line of JSON on stderr instead,
  `{"error": ..., "code": ...}`, the body REST and the web stream answer for the same failure; stdout stays empty.
  Tests read either shape with `heinzel.testing.cli_error_message(result)`, never by matching `Error:` or the object.
- `StepReporter(err_console, header=..., rows=...)` folds the steps of a long operation into labelled rows: one download row with a bar, size and elapsed time, then check-marked rows with a 10-character past-tense label and one fact each. Redirected, with `NO_COLOR` or under `CI` it prints the same words without art, bar or colour (`Downloading 48.2 MB ... done (7 s)`, `ok` for the check mark). Pass it to code that must stay UI-free as a `Reporter` (`heinzel.heads._desktop_report`); background callers use `SILENT`. `hz app`'s words all live in `heinzel.heads._desktop_messages`.
- `ConsoleProgress.task(...)` is the kernel's `Progress` for operations (a spinner or a bar for `rich.progress.track`-style loops). Use `track(items, description=...)` or `typer.progressbar(..., length=...)` for a loop over known work.
- Prompts are the exception: every answer has a flag (`--yes`, `--no-launch`) that works without a terminal. `confirm(console, question, yes=flag, flag="--yes")` asks only on a terminal and otherwise raises an error naming the flag, never blocking on stdin.
- Network steps have timeouts and retry with a visible note; errors say what happened and what to do next.
- An error the person sees is two lines: what happened, in the words of the person (app, folder, download, open), and the one command or action that fixes it. Internal names (receipt, bundle, metadata, journal, seal, lock) and exception text go under `--details` only. Every folder is a full path with its plain name. Progress that can take over two seconds shows a bar or a step line; a command never leaves the cursor blank. `tests/unit/heads/desktop_error_copy_test.py` enforces it on every `DesktopInstallationError` message.

## Mobile UI

Every screen and overlay must remain usable at phone portrait and landscape sizes, including a software keyboard,
pinch zoom and device safe areas. New UI uses the shared `AnchoredPopover` for dropdowns, `viewport-overlay` for
modal backdrops, and `lib/viewport.ts` / `lib/placement.ts` for measured overlays. Full-height layouts use the shell's
scale-normalized visual height. Form fields on touch devices retain at least 16px text; do not disable user zoom.
The shared search field keeps this minimum before autofocus for every input mode and preserves larger UI font tokens.
Keep that intrinsic rule independent of pointer detection; custom font-size utilities beside text colours can be
discarded by class merging.
Keep one scroll owner per pane, make flex children shrink with `min-h-0` / `min-w-0`, and scroll oversized content
inside its pane. Settings rows wrap to the available pane width; native selectors must cap their intrinsic width,
including long provider labels. Exercise advanced settings as well as basic settings in the mobile sweep.
An expanded menu must not hide its own trigger or dismiss control. A pointer press inside the workspace stops its active
programmatic scroll, so that reveal animation cannot carry the pressed control away before release.

Scrollbars are styled once in `web/src/index.css`: thin, transparent track, thumb shown only on hover or focus inside the
scroll container. Do not add per-component scrollbar styles or hide scrolling with `overflow: hidden`.

Put `data-private` on an element that shows a secret outside a password field, such as a new token: "Suggest a change"
paints it black in its picture and never names it (`web/src/features/point/names.ts`).

`mobile-standards.test.ts` rejects layout-viewport heights and independent absolute dropdowns. The mobile browser
sweep discovers static router paths and settings sections automatically; add interactive flows there when introducing a
new panel, menu or control. Right-side content uses `WorkspacePanels` descriptors with stable ids: one selected
view, mounted state preserved while hidden, and Page available on phones; see ADR 0089. Exercise both navigation widths, chat, terminal, all settings, footer panes, safe areas,
zoom and visual-only keyboard shrink at the six phone viewports. Inspect saved screenshots as well as assertions.
Run `HZ_SCREENSHOTS=/tmp/hz-mobile-proof uv run pytest tests/e2e/web_ui_test.py -q` (each of the six viewports and the
phone flows is its own test case with its own server and a screenshot subdirectory); also run the mobile test with
`PLAYWRIGHT_BROWSER=webkit` after installing WebKit with `uv run --script scripts/web_build.py exec playwright-core install webkit`.
These are browser-engine emulations; physical iPhone Safari remains a separate verification when available.

## Actions

Actions follow [design/README.md](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/blob/main/design/README.md#actions),
the single source: chrome as at most three ghost icons in the title row; content actions in one bottom row under a
divider, the first with icon and words, the rest named icons, destructive last and red; dialogs right-aligned with
words. Use `PaneActions`, `PaneAction` and `PaneTitle` (also in the plugin SDK) or `FooterItem actions={…}`; never a
text link as an action or a hand-drawn row. `assertActionStructure` and `web/src/lib/paneActionsStandards.test.ts`
enforce this.
