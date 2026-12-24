---
name: release
description: Cut a Heinzelmännchen release - semantic version from conventional commits, changelog, tag, GitHub release with provenance. Use when asked to release, publish or tag a version.
disable-model-invocation: true
---

# Release

Automation cuts releases from `main`; never edit versions or `CHANGELOG.md` by hand. The workflows and their gates:
[.github/WORKFLOWS.md](../../../.github/WORKFLOWS.md).

1. `main` is green in CI. Preview: `make changelog` shows the unreleased entries, `uv run git-cliff --bumped-version`
   the version they suggest; a staged candidate version ahead of the last tag wins over it.
2. Start it. Every release needs an introduction: a few sentences on what changed for users.
   - A release candidate `vX.Y.ZrcN`: Actions → **Candidate** (`candidate.yml`). It cuts its own release branch and
     tag; `main` stays open.
   - A final: `sm release drive X.Y.Z --intro "What changed for users."` cuts and merges the release PR; run it again to
     resume. Without `sm`: `make release INTRO="What changed for users."` (`BUMP=minor` for a minor release) opens the
     pull request `chore(release): vX.Y.Z`, `make release-local` prepares it on this machine, and a maintainer reviews
     and merges it. Either way **Release tag**, **Publish** and **Release tail** then tag, build, attest, publish, run
     acceptance and mark Latest. From the first 0.9.100 on, a candidate that passed on Beta becomes the release
     unchanged instead.
   - Not Actions → **Release** and not `sm release X.Y.Z`: that workflow does only dry runs today and refuses the rest.
3. Follow it with `gh run watch`.
4. Verify in a throwaway environment, never over an installed hz: `uvx --from heinzel==X.Y.Z hz --version`.
