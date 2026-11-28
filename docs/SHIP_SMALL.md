# Shipping small changes

A copy fix, a docs correction or a small web UI tweak should reach production without a large model. `scripts/ship.py`
is the golden path for that: one command per stage, one JSON line of output, the next step spelled out, and a script
(not the model) deciding what counts as small. The short version for a model is the skill
[`ship-small`](../.claude/skills/ship-small/SKILL.md); this page is for the people who maintain the rules.

## The stages

| Command | What it does |
| --- | --- |
| `start SLUG` | A worktree `../heinzel-SLUG` on branch `docs/SLUG` from `origin/main` (`--kind fix\|feat\|chore`), dependencies installed |
| `classify --files PATH...` | Before editing: may this file be a small change? |
| `classify` | Reads the real diff: lane `low`, or STOP |
| `check` | Scoped checks for the changed files only: confidential terms, typos, links, generated files, the tests that read Markdown, and for web files biome, types and related tests in one `sm gate run` slot; then remembers the content it vouched for. A test that asserts the changed text stops the change (it needs a bigger edit) |
| `pr "TITLE" --body WHY` | Bring the branch up to date with `main` (rebase before the first push, merge after), commit, `sm gate run -- make pr` (draft, so auto-merge never arms), label `risk: low`, ready, auto-merge verified off. A rejected title lists the allowed scopes |
| `wait` | Waits for `CI OK` at the head; merges `main` in when behind; reruns a known flaky job once |
| `verify` | After the merge: the Docs run of the merge commit is green and the published page shows the new text |
| `merge PR` | Merges a `risk: low` pull request without the orchestrator once `CI OK` and every check are green at its exact head and it is `CLEAN`: it re-classifies the diff from GitHub's data at that head (the label alone merges nothing) and squashes with `--match-head-commit`. `classify` (and `check`, after formatting) records the content it judged; at merge the head's diff against its merge base must be exactly that content, so an update from `main` passes and any other commit escalates as "head changed after it was classified" (a change classified before this record existed runs `classify` again). Not low, not ready or red: refused (the orchestrator queues it with `sm head ship PR`; with `SHIP_ORCHESTRATOR=1`, `merge` queues a not-yet-ready one that way and reports "queued" with exit 4, not "merged") |
| `status`, `escalate "WHY"`, `reset` | Where am I; stop and hand over; the orchestrator clears a stopped change |

Every stage prints its own usage, an example and the exit codes with `--help`. Exit codes: 0 go on with `next`; 1 the stage failed; 2 wrong usage; 3 STOP; 4 still running (run it again). `check`
and `pr` run as detached jobs, so a shell timeout cannot kill a push half way; each call waits at most 100 seconds.

## What is small

Decided by `scripts/ship.py`, from paths first and the diff second. Lane `low` needs all of:

- Every file is on the allowlist: `docs/*.md`, `docs/guides`, `docs/research`, `README.md` (with its derived
  `template/README.md.jinja`), `docs/overrides/*.html`, and web components, pages, layout, splash and `index.css`.
- No file is on the escalation list: kernel and all Python source, tests, `.github`, `.claude`, scripts, template,
  desktop, build and dependency files, root documents the maintainers own, ADRs, generated documents, documents about
  security, authority or publishing. Code paths that mention auth, approvals, permissions, tokens, sessions,
  durable agents, installer, updates, release, security or sandboxes escalate by name.
- Nothing is added, deleted, renamed or binary.
- In Markdown: no code block touched, no inline code or external link added or removed. Relative links must resolve.
- In web code: no network, storage, `innerHTML`, script, credential or URL. An added import is only a static
  `import ... from "./x"` or `"@/x"` of an app file that exists on `main`: no package, no side-effect-only import, no
  `require`, no dynamic `import()`.
- A colocated web test (`*.test.ts` or `*.test.tsx` under components, pages, layout or splash) changes only together
  with its component in the same diff. Everything under `tests/` stays escalated.
- At most 8 files and 80 changed lines.

Anything else stops the change with the reasons; the orchestrator picks a bigger model. The rules are the tables at
the top of the script and are tested in `tests/unit/ship_test.py`; loosen them with data, not with judgement.

## Failure budget

A failed stage prints what went wrong and the literal next step. A stop for "not small" remembers the diff it judged and clears itself when the diff changes into one that classifies as small (an edit reverted); every other stop waits for the orchestrator. The second failure of a change, or any classification
as not small, writes `stopped` into the worktree's git directory: every later stage refuses with exit 3 and prints a
report (directory, branch, PR, failures) for the orchestrator. `SHIP_ORCHESTRATOR=1 ... reset` clears it. Pending calls name the run queue from `sm gate status`: on a busy host the push, not the model, is the slow part.

The pre-push hook is scoped too (`scripts/scoped_checks.py push`): Markdown and site templates alone run the documentation checks and the tests that read documents (seconds), `web/` alone the web checks, Python changes the lint and type checks plus only the unit tests related to the change (config changes run them all); `make check-fast` by hand is the full run; CI always runs the full gate.

## Relation to the rest of the pipeline

- Heavy commands queue through `sm gate run`; without `sm` they run directly, and with `HZ_REQUIRE_GATE=1` they
  refuse in one line instead of running unqueued. `make pr` runs with `NO_PREFLIGHT=1` and hosted CI does the rest.
- `pr` opens a draft, labels it `risk: low`, marks it ready and verifies auto-merge is off. The review-policy work on
  `make pr` and the release workflow stays authoritative: if `make pr` stops arming auto-merge itself, `pr`
  finds nothing to disarm. The label is the hook for risk tiers in review.
- `merge` accepts only a PR whose label and whole diff both say low and whose checks are green at the exact head;
  everything else stays with the orchestrator and `sm head ship`.
- Releases, installer, approvals, durable sessions and the kernel never use this path.
