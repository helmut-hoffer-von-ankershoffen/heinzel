---
status: proposed
date: 2026-11-28
implementation: partial
decision-makers: owner
related: 0008, 0013, 0114, 0134
---

# 0172: Releases run end to end in CI

## Context and Problem Statement

0.9.58 needed an operator at every Apple step: a debug entitlement failed publish after the tag existed, every
candidate run flaked once, a failed and unpublished tag was replaced by hand through local recovery worktrees, the
`macos-developer-id` environment waited for a person to approve, notarization outlived the job's 20 minute wait
(submission `5bc7e4c9-…`, nothing published), the Electron app shipped ad-hoc sealed and not notarized, and the iOS
build reached TestFlight only through `sm release ios` on the Mini. The owner decided (28 Nov 2026) that publishing the
macOS, Electron and iOS apps must be delightful and easy, at best done in CI with little help from `sm`. How does a
merged release PR become a published, accepted, Latest release with no operator step?

## Decision Drivers

- No operator step between the release-PR merge and Latest; `sm` starts and reports, it never drives a stage.
- Every automatic retry is bounded and auditable: it names the known flake, the failed run or the submission it resumes.
- Nothing published is ever replaced; the tested bytes stay the bytes promoted or signed.
- Secrets reach only jobs that checked the release identity first.

## Considered Options

- **CI chain with bounded self-healing and policy-approved signing** (chosen)
- **Keep `sm` as the driver and automate its local steps**: the Mini stays a single point of failure and needs its
  local keys, recovery worktrees and the owner's click.
- **Required reviewer approved by a token in the same run**: keeps the click's form but not its meaning; one more owner
  token with deployment rights.

## Decision Outcome

Chosen option: **CI chain with bounded self-healing and policy-approved signing**. After the release PR merges:

1. **Tag** (`release-tag.yml`). `scripts/release_retag.py` decides from GitHub facts: `create` a missing tag;
   `noop` for a published one; `republish` a tag on this commit whose Publish failed and that has no publication;
   `replace` a tag on an older commit only when every publication surface is absent (no GitHub release, draft
   included; PyPI has no such version; the plugins repository has no `app-vX.Y.Z` when readable, and composition
   needs a published Core wheel), the latest Release tag run of the old commit concluded `failure` with none in
   progress, and the old commit is an ancestor of the new main commit. The replacement tag's annotation and a run
   artifact record the original tag object, its commit and the failed run. Anything else is `refuse`.
2. **Candidate rerun** (`release-rerun.yml`, `scripts/release_rerun.py`). When the release PR's CI run fails on
   attempt 1, CI reruns its failed jobs once, only when every failed job (the `CI OK` aggregate aside) matches an
   in-date entry of `.github/known-flakes.toml` by job name and log signature (bead id, `added`, `until` at most
   7 days later, as sm's KNOWN registry). Attempt 2 leaves attempt 3 of the publisher's `MAX_ATTEMPTS = 3`
   (`scripts/release_candidate.py`) for a person; an UNKNOWN failure is never rerun automatically.
3. **Publish** (`publish.yml`). The Swift app and the Electron app are both signed with the Developer ID identity,
   hardened runtime and explicit entitlements, notarized with the notary key, stapled and checked with
   `codesign --verify --deep --strict` and `spctl --assess` after extraction. Electron gets only
   `com.apple.security.cs.allow-jit` (V8 maps JIT pages under the hardened runtime); it loads no unsigned native code,
   so it needs neither `allow-unsigned-executable-memory` nor `disable-library-validation`. Notarization is
   resumable (`apple/scripts/notary.py`): the submission id is recorded before any wait, a wait that outlives its
   budget exits 75 and keeps the signed bytes and the record as an artifact, and a resume job waits for that same
   submission (rerunnable as failed jobs) instead of re-signing. Then the GitHub release, then PyPI.
4. **Tail** (`release-tail.yml`). Standard compose, official acceptance on both OSes, then the iOS TestFlight job on
   a macOS runner (`apple/scripts/testflight-release`, `scripts/release_testflight.py`): one build per version,
   archive with the tag's `ExportOptions-testflight.plist` signing, `widget_configuration.py archive` check, upload,
   processing wait (30 minutes), internal-group assignment, What to Test from the release notes; an existing build of
   the version is confirmed, never uploaded twice. The verdict, marker and Latest wait for TestFlight to finish but
   not for its success: an Apple outage never withholds an accepted release, and a failed TestFlight job is red and
   rerunnable alone.
5. **Signing approval by policy.** `macos-developer-id` and `app-store-connect` have no required reviewer; their
   deployment policy admits only the protected `main` branch. Before secrets are used, each signing job runs
   `scripts/release_signing_policy.py`: core repository, protected `refs/heads/main`, caller
   `release-tag.yml@refs/heads/main` (or `release-tail.yml@refs/heads/main` for TestFlight), event `push` or
   `workflow_dispatch`, run attempt at most 3, and the promote job's admitted commit equal to `GITHUB_SHA`.

What `sm` keeps: `sm release VERSION` starts the release (dispatches Prepare release or the chain), `sm status` and
`sm why VERSION` read the stages from GitHub (now including notarization, Electron and TestFlight), and `sm` reports
alarms. What it no longer does: approve the signing environment, rerun a candidate with a waiver, delete or recreate a
tag, run recovery-pr or recovery-merge worktrees, or upload iOS builds from the Mini (`sm release ios` stays a manual
fallback until the CI job has published one release).

**Owner setup** (GitHub settings and secrets; CI never changes them):

- Environment `macos-developer-id`: remove required reviewers and the wait timer; deployment branches and tags:
  selected, branch `main` only. Keep its secrets `HEINZEL_MAC_CERTIFICATE_B64`, `HEINZEL_MAC_CERTIFICATE_PASSWORD`,
  `HEINZEL_MAC_NOTARY_KEY_B64` and variables `HEINZEL_MAC_SIGNING_TEAM`, `HEINZEL_MAC_NOTARY_KEY_ID`,
  `HEINZEL_MAC_NOTARY_ISSUER`. The Electron job uses the same ones.
- New environment `app-store-connect`, branch `main` only, no reviewer, secrets `ASC_KEY_P8_B64` (the `heinzel-mini`
  API key, App Manager role), `HEINZEL_IOS_CERTIFICATE_B64` and `HEINZEL_IOS_CERTIFICATE_PASSWORD` (Apple
  Distribution `.p12`), `HEINZEL_IOS_PROFILE_B64` ("Heinzel iOS App Store Mini") and `HEINZEL_IOS_WIDGETS_PROFILE_B64`
  ("Heinzel iOS Widgets App Store Mini"); variables `ASC_KEY_ID`, `ASC_ISSUER_ID`. Repository variable
  `HEINZEL_IOS_TESTFLIGHT=true` turns the job on.
- Tag rulesets on `v*`, if any: allow GitHub Actions to delete and create release tags (the replacement path).
- Actions settings: workflows may rerun jobs with `GITHUB_TOKEN` (`actions: write`, the default for this repository).

### Consequences

- Good: a release needs no click after the merge; the 0.9.58 failures each have a bounded automatic path.
- Good: Electron users get a notarized app; Gatekeeper accepts both Mac apps.
- Bad: signing secrets are available to any job on protected `main` that names the environment; review of workflow
  changes on main and the policy step replace the click.
- Bad: the known-flake registry must be kept current in Core; an expired entry turns a flake back into a stop.

### Confirmation

Unit tests drive every decision of `release_retag.py`, `release_rerun.py`, `release_signing_policy.py`,
`release_testflight.py`, `notary.py` and `sign-electron.py` with fake `gh`, App Store Connect, `notarytool`,
`codesign` and `spctl`; actionlint and zizmor check the workflows. The first hosted release proves the Apple steps.

## More Information

Lessons: the 0.9.58 retrospective (lessons 1 to 12). The hosted chain (`release-chain.yml`) still keeps release
writes off until the protected freeze and queue integration land; these jobs run on the existing Release tag and
Publish path today and in the tail once it is enabled. Open: the chain's own candidate step still requires a first
attempt and must take the rerun evidence of `release_candidate.py`.
