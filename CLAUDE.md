# CLAUDE.md

@AGENTS.md

## Claude Code

Decide technical questions yourself. Ask only about product direction, anything irreversible or outward-facing
(publishing, deleting, force-pushing, spending), credentials, and conflicts between instructions. Never ask which model,
agent or tool to use.

| Work | Who |
| --- | --- |
| Anything a make target or script does | the tool, not a model |
| Why CI or a check failed | `ci-triage` |
| Sweeping searches across many files | built-in `Explore` |
| Correctness, tests, security, docs, CI/CD, design review | skill `review` picks the reviewers |
| Design decisions and ADRs | `architect`; a whole area before a release: skill `raise-the-bar` |
| Whole-repo consistency audit | `consistency-auditor`; the loop: skill `self-audit` |
| What did the maintainer have to point out | `correction-miner` |

Use the cheapest tier that does the job well; keep each agent's frontmatter model and effort unless a skill says
otherwise. A subagent that edits gets its own worktree unless it is the only writer. Check its result before you build
on it.

Hooks (`.claude/settings.json`) lint the Python you write, block `--no-verify`, `--force`, pull requests not
targeting `main` and checks piped into a push, and refuse to end a turn while `make check-fast` fails. Fix the cause;
never work around a hook.
