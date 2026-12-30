# AGENTS.md — CI/CD

Rules for every change here. What each workflow, lane and runner does, what runs when and how a merge is judged:
[WORKFLOWS.md](WORKFLOWS.md). Read the entry of the one you change and keep it true.

- `make lint` (actionlint, zizmor) refuses unpinned actions, missing permissions, persisted credentials and untrusted
  `${{ }}` in `run:`. Get a pin with `gh api repos/<o>/<r>/commits/<tag> --jq .sha` and name the tag in a comment.
- A step that reads from GitHub goes through `python3 -I scripts/release_candidate.py ask gh ...`, which asks again after
  an outage. Never repeat a write or a test.
- Run scripts through an interpreter (`bash scripts/x.sh`, `uv run --script scripts/x.py`), never by path: plugins get
  them without the executable bit.
- Workflows shared with plugins are symlinked into `template/`; the template's `ci.yml` is generated from ours
  (`make fix`).
- Review the exact head of a workflow or gate change independently before merging.
- Trusted events run on the owner's Macs, one VM per job, and wait for one: never a hosted fallback (owner, 2026-12-11).
  Fork pull requests never run there. Signing and publishing secrets stay in protected environments, never in a pull
  request's run.
- A lane near its time limit needs cheaper tests, not a higher limit.
- The body of an `integrate/*` pull request is the release summary plus the block that
  `uv run --script scripts/integration_changelog.py --head integrate/NNN --changelog CHANGELOG.md` prints.

## Traps

- A release's acceptance counts only from a run's first attempt: repeat it by a new dispatch, never by a rerun.
- `ci.yml` pins the SHA-256 of `scripts/sonar_scan.py` and `scripts/sonar_gate.py`: put the new digest there after a
  change. Never give `SONAR_TOKEN` to fork or Dependabot runs and never use `pull_request_target` for them. Such a pull
  request stays red until a maintainer reviews it and carries its commits on a branch of this repository.
- A pull request opened with the workflow's own token starts no run: close and reopen it as a person.
- Whether a version is a build, a candidate or a release is answered by `scripts/release_stage.py` alone, never by "rc"
  in its name.
- When a plugin's own browser test is what is outdated, ship it in heinzel-plugins first, then move the pin (`ci.yml`,
  three times, and `CONSUMERS_PLUGINS_REF`).
- A final goes through `sm release drive X.Y.Z` (without `sm`: `make release`), a candidate through `candidate.yml`, and
  a candidate that passed on Beta becomes Stable through `promote.yml`. `release-chain.yml` does only dry runs.
