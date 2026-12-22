---
name: release
description: Cut a Heinzelmännchen release - semantic version from conventional commits, changelog, tag, GitHub release with provenance. Use when asked to release, publish or tag a version.
disable-model-invocation: true
---

# Release

Automation cuts releases from `main`; never edit versions or `CHANGELOG.md` by hand. The workflows and their gates:
[.github/AGENTS.md](../../../.github/AGENTS.md).

1. `main` is green in CI. Preview: `make changelog` shows the unreleased entries, `uv run git-cliff --bumped-version`
   the version they suggest; a staged candidate version ahead of the last tag wins over it.
2. Start it. Every release needs an introduction: a few sentences on what changed for users.
   - A release candidate `vX.Y.ZrcN`: Actions → **Candidate** (`candidate.yml`). It cuts its own release branch and
     tag; `main` stays open.
   - A final: Actions → **Release** (`release-chain.yml`) with `version` and `intro`. It opens and merges the release
     PR, tags and publishes, runs acceptance and marks Latest. Dispatch it again to resume.
   - By hand, when the chain can't: `make release INTRO="What changed for users."` (`BUMP=minor` for a minor release)
     opens only the pull request `chore(release): vX.Y.Z`; `make release-local` prepares it on this machine. A
     maintainer reviews and merges it; **Release tag** tags the merge and **Publish** builds, attests and publishes.
3. Follow it with `gh run watch`.
4. Verify in a throwaway environment, never over an installed hz: `uvx --from heinzel==X.Y.Z hz --version`.
