---
status: proposed
date: 2026-10-31
implementation: partial
decision-makers: maintainer
amends: 0013, 0079, 0110
amends-0013: release pull requests can merge without a person
amends-0079: workflow code dispatches the upload, and candidates upload a wheel only
amends-0110: discovery stays stable, and edge is opt-in
related: 0008, 0031, 0085, 0094, 0096, 0172
---

# 0114: Green main releases a candidate for edge on demand, and a daily full suite promotes one to stable

## Context and Problem Statement

Users follow one of two channels: `stable`, the default, or `edge`, whose automatic updates also take published
release candidates. The maintainer wants about one release candidate (RC) an hour, tested only where its published
bytes can differ from the commit that `main` already tested, and one fully tested stable release a day. A release
candidate is a real release: tag `vX.Y.ZrcN`, a GitHub release marked pre-release and never Latest, version
`X.Y.ZrcN` on PyPI, an iOS build on TestFlight, and the same signing and provenance as stable. Releases are
dispatched; there is no scheduled release chain. How do we release candidates every hour, keep stable users on what
passed the full suite, and stay inside PyPI's storage limit?

What works at `main` `2bfae706` (stable 0.9.87):

- **Edge release** (`edge.yml`) runs after every green `main` and builds and verifies `0.9.88.dev899` in about 2.5
  minutes. Publishing is skipped because `RELEASE_CHANNELS` is unset. The only edge release ever published is
  `edge-v0.9.11.dev357` (a manual dispatch), so the `edge.json` pointer still names it.
- **`hz system update --channel edge`** reads that pointer. In an isolated profile, hz 0.9.86 stayed on 0.9.86 and
  reported "newest release" although stable 0.9.87 was out, so today edge falls behind stable.
- **Automatic updates follow `stable` only**. The scheduler, the refresh after the app quits and the web app's automatic
  desktop update all refuse every other channel. The release cache hides only `.dev` versions from stable users, so
  an `rc` version in the cache would be offered to them.
- **The hosted release chain** (`release-chain.yml`) refuses every real run with "hosted release writes require the
  protected freeze and queue integration". It runs only as a dry run: the real cut, the release pull request, its
  merge during the freeze and the queue hand-off run in the local `sm release` driver. Release tag, Publish, PyPI and
  Release tail run in GitHub Actions once the release commit is on `main`.
- **Release tooling accepts only `vX.Y.Z`** (Publish, PyPI, `pypi_release.py`, `release_apps.py`, Release iOS).
  PyPI uploads must hold both the wheel and the sdist. The app composer (`next_app.py`) refuses pre-release cores.
- **TestFlight has never run**. The Release tail dispatches Release iOS only when `HEINZEL_IOS_TESTFLIGHT` is `true`;
  it is unset, and the workflow has no runs.

Measured cost (0.9.87): candidate CI on the release pull request took 33 minutes, Release tag with signing,
notarization and the GitHub release took 7 minutes, and the Release tail took 17 minutes. The tail included PyPI in
2 minutes and sharded acceptance in 2 to 7 minutes per shard. From the candidate to Latest took about 58 minutes. CI
on every `main` push already runs the full Linux suite, and the macOS main lane runs the full macOS set. These runs
took 7 to 21 minutes and 16 to 47 minutes. In the week before 0.9.88, `main` had 73 pushes in 69 distinct hours,
and all 73 were green, an average of about 10 a day.

PyPI at 0.9.87: `heinzel` uses 1.559 GB in 103 releases. 0.9.87 has a 5.66 MB wheel and a 17.82 MB sdist. All 13
plugins together use 0.082 GB; their newest wheels are 0.01 to 0.20 MB. A project's default limit is
[10 GB](https://docs.pypi.org/project-management/storage-limits). The `heinzel` project's own limit can be read only
in the maintainer's PyPI settings. A file name can never be uploaded again, even after deletion.

TestFlight ([overview](https://developer.apple.com/help/app-store-connect/test-a-beta-version/testflight-overview),
[TestFlight](https://developer.apple.com/testflight/)): a build can be tested for 90 days; up to 100 internal and
10,000 external testers; with external testers "a review is required only for the first build". No upload count or
rate limit is published on those pages; it is unknown.

## Decision Drivers

- Edge never falls behind stable, and stable never installs a release candidate.
- The bar does not drop. Each release candidate is a tree that already passed the CI that admitted it to `main`, and
  stable runs the full suite again on Linux and macOS.
- Releases use one trust chain: the same tag namespace, signing, notarization, provenance and trusted publishing.
- Releases have no schedule. Something that happened starts each one: a green `main` or a maintainer's dispatch.
- PyPI storage lasts. Every release candidate costs storage, and a file name can never be reused.

## Considered Options

- **Release candidates through the stable pipeline, tagged on green `main` commits; stable cut from a candidate**
  (chosen)
- **Edge as `.dev` GitHub pre-releases with a pointer asset, nothing on PyPI** (this ADR before the amendment): this is
  not a real release. It skips PyPI and TestFlight, uses a separate trust path, and its pointer falls behind stable.
- **A release pull request per candidate** (`chore(release): vX.Y.ZrcN` merged to `main`): this means 24 release
  pull requests a day, an hourly freeze of `main` and full candidate CI on each one (33 minutes measured). It also
  needs the hosted freeze and queue integration that is not built.
- **The existing release chain on a schedule** (`AUTO_CUT`): the maintainer declined scheduled releases.
- **Stable from a frozen `main` head** (this ADR before the second amendment): no trust change, but merges wait about
  1.5 to 3 hours a day. The maintainer declined any merge pause for releases.
- **Build-time version on a `main` commit, signed from `main`**: the version would be stamped only in the build
  checkout. A dispatch on `main` signs `main`'s head at dispatch time, so a promotion candidate that `main` has moved
  past cannot be signed without the same freeze. Its wheel would also differ from the tagged tree. The maintainer
  chose the release branch instead.
- **RCs with sdist**: 23.5 MB per candidate instead of 5.7 MB. Nothing installs a candidate from its sdist.

## Decision Outcome

Chosen option: **release candidates through the stable pipeline, each on its own release branch from a green `main`
commit, with stable cut from the base commit of one of them**, because it makes every candidate a real release on
GitHub, PyPI and TestFlight, never holds a merge on `main`, and keeps the full suite as the bar for stable.

**Release branch: one stamp commit on a green `main` commit.** Every release, candidate or stable, is cut the same
way, and `main` keeps merging while it runs:

1. The base `B` is a merged `main` commit with a tested tree. For a candidate, that is a passed `CI OK` of the pull
   request or merge-queue batch run that merged it, on a tree identical to `B`'s, or `B`'s own push run (see
   **Candidate base** below). For stable, it is `B`'s own `CI OK` and macOS main lane. `B` need not be `main`'s head.
2. The release identity creates `release/vX.Y.ZrcN` or `release/vX.Y.Z` at `B` and pushes one commit `S` on it. `S`
   is titled `chore(release): vVERSION`. It changes only the version lines and the new `CHANGELOG.md` section, the
   release scope that `release_chain.py` `verify_scope` already enforces for release pull requests.
3. The release identity pushes the annotated tag `vVERSION` on `S`. The tag push starts Publish on
   `refs/tags/vVERSION`. Signing, notarization and attestation run there, so `GITHUB_SHA` is `S` for the whole run,
   however far `main` moves meanwhile.

**The release source rule** replaces "the tagged commit is an ancestor of `main`" in every binding check: Publish,
`pypi_release.py`, `release_latest.py`, the macOS signing admission, Release iOS, PyPI and the installed clients'
producer check. A release commit is admitted when either of these holds:

- it is an ancestor of `main` (every release before this amendment), or
- it has exactly one parent `B`, `B` is an ancestor of `main`, the diff from `B` stays inside the release scope as
  content (only the version values and one added changelog section), and the release ref matches the tag.

The base rule (the tested-tree receipt for a candidate; `CI OK` and the macOS lane on `B` for stable) is required by
the cut and again by Publish before a secret is read. The stamp
changes no code, so its tree is tested by `B`'s runs plus the release's own published-build acceptance.

**Release trust change, chosen by the maintainer.** Signing moves from "`main` only" to "`main` or a protected `v*`
tag". A `v*` tag ruleset and a `release/*` branch ruleset restrict creation, update and deletion to the release
identity, and the `macos-developer-id` environment admits tag `v*` beside branch `main`.
`release_signing_policy.py` accepts the caller `publish.yml@refs/tags/vVERSION` on a push of a protected tag, besides
today's `release-tag.yml@refs/heads/main`. The workflow file of a tag run comes from the tagged commit, so a check
inside it cannot protect itself. The protection is the rulesets plus the release scope check, which keeps workflow
and tool files byte-identical to reviewed `B`. Whoever holds the release identity's token can sign any code.
Installed clients already accept the producer ref `refs/tags/vVERSION` with Publish as the workflow, but they also
require the release commit on `main`. Clients from before this amendment therefore refuse a release-branch build. One
transition release, cut the old way, ships the release source rule to the clients first.

**Candidate base: the merged commit whose tree was tested.** A candidate does not wait for `main`'s own push run or
macOS main lane. Its base `B` is a merged commit for which one of these holds:

- the pull request run or merge-queue batch run that admitted it passed `CI OK`, and the tree it tested has the same
  git tree hash as `B` (the change was tested on top of the `main` it merged onto, or the batch was the merge), or
- `B`'s own push run passed `CI OK` (the fallback when the trees differ).

**Trust argument.** The tested tree equals the released tree: the cut compares tree hashes and refuses on any
difference, and the stamp `S` adds only version values and one changelog section, checked by content. The published
files are the same bytes everywhere: the wheel built at the tag has one sha256, and the GitHub release asset, the PyPI
upload, the attestation and the signed app's payload must all carry it. Signing is unchanged: the same Publish jobs,
the same `macos-developer-id` admission, Developer ID signing and notarization for the desktop app, and the same iOS
signing for TestFlight, for every candidate, never skipped, reused or deferred. `main`'s push run and macOS lane still
run on every commit. If either fails on `B` after its candidate is out, that candidate is turned back into a draft, as
a failed acceptance is, and is never promotable. Stable keeps everything: `B`'s own `CI OK` and macOS lane, the full
suite on the stamp and full acceptance.

**Trigger, on demand and without a schedule.** A candidate is cut when it is asked for: a maintainer's or the release
driver's dispatch, or a completed `CI OK` that admitted a merge. It takes the newest merged commit with a tested tree
as `B`, wherever `main`'s head is by then. The workflow also requires all of these:

- A shipping path changed since the newest candidate. The "releasable" rule stays as it was.
- No promotion window is open (see below). Merges continue during the window; only new candidates wait.

There is no minimum spacing between candidates; the former rule "no candidate was tagged in the last 60 minutes" is
dropped for candidates. Stable keeps its once-a-day dispatch. There is no catch-up timer.

**Version and changelog.** `X.Y.Z` is the next stable version, calculated from conventional commits since the newest
stable tag's base. `N` counts the candidates of `X.Y.Z`. Versions come from tags (`git tag --list 'v*'`), never from
`main`'s version file and never from `git tag --merged`, because release tags are not on `main`. Once a stable
`X.Y.Z` is cut, the next candidate is `X.Y.(Z+1)rc1`. PEP 440 orders `X.Y.ZrcN < X.Y.Z < X.Y.(Z+1)rc1`. A candidate's
`CHANGELOG.md` section lists the commits since the previous release's base and also goes into its release notes.

**Back to `main`, never blocking.** After a stable release is published, the chain opens an ordinary pull request,
`chore(release): record vX.Y.Z`, which applies the stable stamp's version and changelog section to `main`'s head. It
goes through the queue like any change and holds nothing. If it is late or conflicts, it is regenerated, and no
release depends on it. Candidates are not written back. Their notes live in their GitHub releases.

**Desktop app pre-release per candidate.** The composer (`next_app.py`) makes an `app-vX.Y.ZrcN` pre-release for every
candidate. It composes the candidate's core with the plugin versions that pass its checks, the same way as for
stable, and is never Latest. Stable app releases stay as they are.

**Publish fans out at the tag.** A candidate runs only what its published bytes add to the tested tree. When the tag
is pushed, these start together, and none waits for another:

- Build, sign, notarize and attest it with the Publish steps used for stable, and create the GitHub pre-release.
- Upload the wheel only to PyPI.
- Sign and notarize the desktop app (Developer ID) and compose the `app-vX.Y.ZrcN` pre-release.
- Build the iOS app and upload it to TestFlight as marketing version `X.Y.Z` with a new build number, for **internal
  testers only**. App Store versions take only numbers. External testing is never enabled for a candidate.

Each step that needs the wheel takes it from the one build at the tag and checks its sha256. **A candidate counts as
published when all four are done**: the GitHub pre-release, the PyPI wheel, the signed and notarized desktop app, and
the TestFlight upload accepted by App Store Connect (Apple's processing after that is outside the count). If one
fails, the candidate is not published. Published-build acceptance with the `public` (install) and `update` shards on
macOS and Linux runs once the GitHub release and PyPI are done; it gates the acceptance marker, not publication.

The GitHub release is a pre-release, never Latest. A candidate that passes gets the `acceptance.json` marker, as stable
does today. A candidate that fails gets its GitHub release turned back into a draft by the same workflow. A draft is
invisible to every channel, and uv never picks a pre-release from PyPI unless asked. Yanking it on PyPI is optional
and stays a maintainer's step. A failed candidate's `app-v` pre-release goes back to draft with it.

Expected time from the tag to a published candidate, from the 0.9.89 measurements: about 8 minutes for Publish with
signing and notarization (5.5 of them signing), with PyPI (about 2) and the iOS build running beside it instead of
after it. TestFlight upload time is not yet measured.

**Channels. GitHub releases are the one source**, the same releases that hold the PyPI files:

- `stable`: `uvx heinzel@latest`, the curl installer, `hz system update` and every check without a channel resolve
  only final versions. uv ignores pre-releases unless they are requested. The release cache hides every pre-release
  (`is_prerelease`) from stable, not only `.dev`. The highest stable comes from GitHub's `releases/latest`, which never
  returns a pre-release, and not from a page of the newest releases. Thirty candidates in a row would otherwise push
  every stable release off that page. A plugin release whose core floor has no final release yet is refused in plugin
  CI, because a resolver would otherwise pull a candidate into a stable install.
- `edge`: the highest published GitHub release, a candidate or stable, with its wheel asset and GitHub's sha256 for
  that asset. Edge is never behind stable, by version order. A manual `hz system update` on edge installs it.
  **Automatic updates on edge take only a candidate with its acceptance marker**, so an unjudged or failed candidate
  is never installed unattended. The `auto_update_min_age_hours` age gate (default 6 hours) applies to edge as it
  does to stable. An installation can lower it in its own settings; the maintainers' fleet sets 0.
- Edge pins: an installation is on edge only when hz itself installed that wheel for the edge channel, as recorded in
  its install receipt. A release wheel URL that a person pinned by hand stays pinned.
- Switching: edge to stable never downgrades. An installed candidate stays until stable is at least as new. A stable
  `X.Y.Z` is cut from a candidate of `X.Y.Z`, and every later commit becomes `X.Y.(Z+1)rcN`, so the first stable at or
  above an installed candidate contains all of its commits. The state schema rule, "fix forward, never revert", stays.
- `main` (newest commit) is unchanged by this decision.

**Stable once a day, from a candidate's base, while `main` keeps merging.** Stable is dispatched with `sm release`,
never on a schedule. Nothing freezes `main`. The promotion window only stops new candidates, so the fleet converges on
one.

1. **Open.** `sm release` picks the newest accepted candidate `vX.Y.ZrcN` as the promotion candidate and opens the
   window with a deadline of 3 hours.
2. **Run in parallel.**
   - The fleet converges on the candidate at its next automatic check (every 30 minutes) and soaks it for 60
     minutes. A Mac that is mid-soak on an older candidate finishes that soak first, which is about 2.5 hours in the
     worst case.
   - At the same time, the chain cuts `release/vX.Y.Z` from the candidate's base `B`, with the stable stamp. The full
     suite runs on Linux and macOS on that stamp commit (33 minutes measured), as candidate CI runs on a release pull
     request today. Publish requires `CI OK` on the stamp commit itself before it tags and signs. A ruleset cannot gate
   a push by the release identity that it lets through.
3. **Tag** `vX.Y.Z` on the stamp once both the fleet gate and the full suite pass. Publish on the tag, the wheel and
   sdist on PyPI, composition, full sharded acceptance, Latest and TestFlight (internal testers only) follow, as
   today. The tail took 24 minutes for 0.9.87. Then the chain opens the write-back pull request to `main`.

The stable stamp and the candidate's stamp have the same base `B` and differ only in the version values and the
changelog heading. The release source rule checks that by content. The window closes on the tag, on a failed gate or
full suite, at its deadline, or on `sm release --abort`. A closed window without a tag leaves no stable release for
that day. Nothing waits on `main` in any of these cases.

**Fleet receipt: a candidate is promotable only after the maintainers' own installations ran it.** Besides the full
suite, every installation in the maintainers' edge fleet must have installed the promotion candidate through hz's own
automatic update, with no manual step, and run it healthy. Today the fleet is three Macs. The fleet list, with opaque
installation ids and private addresses, lives in the maintainers' private configuration, never in this repository.

- **hz writes the receipt itself.** After every update, hz records an update receipt in its state directory. The
  receipt holds these fields:
  - the version before and after;
  - the trigger (`automatic` or `manual`);
  - whether hz's own background service owns the running daemon and web server;
  - the installation id;
  - a health soak.

  For the soak, hz runs its doctor checks shortly after the restart and then every 10 minutes for 60 minutes.
  **During its soak, an installation takes no automatic update**: it holds the version it is soaking, so a newer
  candidate never resets or fails a soak. The soak passes only when the service stayed up under hz's ownership and no
  check failed. hz knows its service ownership and its doctor results. A shell over ssh sees neither reliably, so the
  receipt comes from hz and not from a remote command.
- **hz publishes it in a readable way.** A new read-only system operation returns the newest receipts. Like every
  operation, it is also a REST endpoint, readable with a read-only token over the maintainers' private network.
  Nothing is pushed anywhere, and an installation outside the fleet publishes nothing new.
- **The stable gate reads it.** `sm release` reads every fleet installation's receipts during the promotion window. For
  each installation, it requires a passed soak of the promotion candidate, with trigger `automatic` and hz's service
  as the owner. It keeps every receipt it has read, so a single successful read is enough. No ssh update or remote
  shell takes part. If the gate is not met by the window's deadline, the window closes without a stable release, and
  the gate names each installation that is missing and the last state it reported.
- **When a Mac is off or asleep**, its automatic update and soak run once it wakes: hz's scheduler catches up on wake,
  and the soak starts then. The receipt stays on disk, so a Mac that sleeps after its soak is read when it is next
  reachable. No quorum applies; only the maintainer's recorded word can waive a missing receipt.

**PyPI budget.** A candidate costs 5.7 MB, and a stable release 23.5 MB. About 10 releasable green hours a day, as
measured, plus one stable release use about 80 MB a day. That leaves about 105 days of the 8.4 GB still free under a 10
GB limit. With no spacing rule there is no daily ceiling; 24 candidates a day, about 160 MB a day, would leave about 53
days. Candidates stop, and stable continues, once the project passes 80% of its limit. Ways to extend the runway, in
order:

1. Ask PyPI for a larger limit.
2. Make the wheel and sdist smaller; the wheel has grown from 2.5 MB to 5.7 MB since 0.9.9.
3. Delete old candidates on PyPI. This frees space, but the file names can never be reused, and it needs the
   maintainer's PyPI sign-in.

**Unchanged from before:** `CI OK` on the release's base gates every release (for a candidate, on the identical
tree that the admitting run tested); a failed `main`
run is retried once, failed jobs only. Plugins release on merge through **Release one plugin**. Feature flags, the trust
guarantees of [0079](0079-core-pypi-trusted-publishing-is-isolated-from-builds.md) apart from the candidate upload, and
default discovery from [0110](0110-one-versionless-launcher-installs-and-opens-the-standard-app.md) stay. The repository
variable `RELEASE_CHANNELS` stays the switch. When unset, the candidate workflow builds and verifies but publishes
nothing. `edge` turns on candidates. Only a maintainer sets it.

**Build steps, one pull request each, in this order.** Steps 1 to 4 need no setting change. Step 1 must be in a
stable release before the first release-branch release.

1. **Clients accept release-branch builds**: the installed desktop client's producer check (`_desktop_release.py`)
   and `pypi_release.py` take the release source rule. This ships in one more stable release cut the old way.
2. **One release source rule** in one script used by Publish, `pypi_release.py`, `release_latest.py`, the macOS
   signing admission, Release iOS and PyPI: an ancestor of `main`, or one stamp commit on a `main` ancestor with the
   release scope checked by content and `CI OK` on its parent.
3. **Signing policy for protected tags**: `release_signing_policy.py`, `admit-macos-release` and the Publish signing
   jobs accept `publish.yml@refs/tags/vVERSION` on a push of a protected tag. The code merges dark: no tag can reach
   the environment until the settings below change.
4. **Release tooling accepts `vX.Y.ZrcN`**: version and tag patterns change in Publish, PyPI, `pypi_release.py`
   (wheel-only for a candidate), `release_apps.py`, the desktop client and the iOS release (internal testers only).
   The GitHub release is a pre-release and never Latest. A failed candidate is turned back into a draft.
5. **Settings, by the maintainer**: the `release/*` and `v*` rulesets, tag `v*` on `macos-developer-id`, and no
   required reviewer there. Apply the `v*` ruleset only after the last release tagged by Release tag on `main`.
6. **The release chain cuts a release branch**: the stamp on `release/vVERSION`, the tag pushed by the release
   identity, Publish on the tag, the tail as today, and the write-back pull request. The release pull request, its
   freeze, the `Release freeze` check and the queue's freeze file go away. Version numbers come from tags.
7. **Edge follows releases** and **release lookups scale**: edge is the highest published GitHub release with its
   digest. Stable hides every pre-release and reads `releases/latest`. Edge pins are only installs that hz recorded.
8. **Automatic updates follow edge**: they require the acceptance marker, apply the age gate and hold the version
   during a soak.
9. **Focused acceptance**: `acceptance.yml` takes a shard selection, and a candidate runs `public` and `update`.
10. **The candidate workflow** replaces `edge.yml`. It picks the newest base with a tested tree, applies the limits,
    cuts the release branch, waits for the verdict, writes the marker or the draft, composes the `app-v` pre-release and
    dispatches TestFlight. It runs dark until `RELEASE_CHANNELS=edge`.
11. **Update receipt and soak**: hz records the receipt, holds automatic updates during the soak and serves the
    receipts through a read-only operation.
12. **Promotion window and fleet gate** in `sm release`: the window stops candidates only, has a 3-hour deadline and
    uses the private fleet list.
13. **PyPI budget guard** at 80%, then retire the `edge.json` pointer and the `edge-v` tags.

**Files the on-demand amendment touches** (named here, changed by the build steps above, none by this ADR):

- Candidate base and trigger: `.github/workflows/edge.yml` (the candidate workflow), `.github/workflows/ci.yml` (the
  `CI OK` result and tested tree a candidate reads), `scripts/release_candidate.py`, `scripts/release_channel.py`,
  `scripts/release_chain.py`, `scripts/release_policy.py` and `scripts/release_policy.json`, and the `sm release`
  driver.
- No spacing rule: no file holds the 60-minute rule yet; `.github/workflows/edge.yml` and
  `scripts/release_candidate.py` must not add it.
- Fan-out at the tag: `.github/workflows/publish.yml`, `.github/workflows/pypi.yml`,
  `.github/workflows/release-ios.yml`, `.github/workflows/release-tail.yml`, `scripts/pypi_release.py`,
  `scripts/release_apps.py`, `scripts/release_testflight.py`, and the app composer `next_app.py` (outside this
  repository).
- Signing admission (unchanged in substance, admitted from the tag): `scripts/release_signing_policy.py`,
  `.github/workflows/release-tag.yml`, the `macos-developer-id` environment.
- Release branches, no merge pause: `.github/workflows/release-chain.yml`, `.github/workflows/release-freeze.yml`,
  `scripts/release_chain.py`, `scripts/merge_gate.py`, the `release/*` and `v*` rulesets.

### Consequences

- Good: no release holds a merge on `main`, for candidates or for stable.
- Good: edge users get a signed, notarized, attested release about every hour that `main` changes, on the same paths
  as stable (PyPI, GitHub, TestFlight).
- Good: every release has a real version in its files, tag, GitHub release and changelog, and `main` gets them back
  by an ordinary pull request.
- Good: edge is never behind stable, by version order and not by a pointer.
- Bad: signing is reachable from protected `v*` tags as well as `main`. A leaked release identity token can sign any
  code. Today that also needs a reviewed, green merge to `main`.
- Bad: release tags are not on `main`, so tools that use `git tag --merged` or `git describe` on `main` must read
  tags directly.
- Bad: one transition release must ship the client change before the first release-branch release.
- Bad: the stable bytes are rebuilt with the final version. They are not the candidate's bytes. The full suite and
  acceptance of the final bytes cover that.
- Bad: candidates use PyPI storage that can never be reused for the same names. The runway is weeks to months unless
  the limit grows.
- Bad: no candidate is published during the promotion window, at most 3 hours a day.
- Bad: a candidate can be published before `main`'s own push run and macOS lane finish on its base, so edge can get
  a tree that only a focused pull request selection tested. A later failure there drafts the candidate; stable never
  promotes it.
- Bad: the candidate path cannot be tested without publishing. The first real candidate must be a deliberate
  dispatch.

### Confirmation

`tests/unit/release_channel_test.py` and `tests/unit/ci_test.py` pin the candidate trigger, the version and tag rules
and the activation variable. `tests/unit/pypi_release_test.py` pins the wheel-only candidate and the final-only sdist.
Update tests prove these rules: stable never selects a pre-release; edge never falls behind stable; automatic
updates on edge take only an accepted candidate and hold the version during a soak; a hand-pinned wheel stays put;
and leaving edge never downgrades.
Release source tests prove that a stamp commit is admitted only with one parent on `main`, a diff limited to version
values and one changelog section, and the matching tag. A workflow, script or dependency change on a release branch is
refused by Publish, `pypi_release.py` and the installed client alike.

## More Information

Sources: [PyPI storage limits](https://docs.pypi.org/project-management/storage-limits),
[uv pre-release handling](https://docs.astral.sh/uv/concepts/resolution/#pre-releases),
[PyPI trusted publishers](https://docs.pypi.org/trusted-publishers/security-model/),
[TestFlight overview](https://developer.apple.com/help/app-store-connect/test-a-beta-version/testflight-overview).

Open: the `heinzel` project's actual PyPI limit; TestFlight's upload limits and processing time. Decided: candidates
go to internal TestFlight testers only.

Amended 2026-12-13: the maintainer chose two channels. Edge is the newest release candidate, published as a real
release on GitHub, PyPI (wheel only) and TestFlight (internal testers), about hourly with focused tests. Stable is one of those candidates,
promoted once a day after the full suite on Linux and macOS. This replaces the `.dev` GitHub-only edge releases, their
pointer and automatic stable promotion.

Amended again on the same day: the maintainer declined any merge pause for releases and chose a release
branch. Every release, candidate or stable, is one stamp commit on a
`release/vVERSION` branch from a green `main` commit, tagged there and signed from the protected tag. Version and
changelog return to `main` by an ordinary pull request. This replaces the frozen-head stable cut.

Amended a third time on the same day: release candidates are cut on demand. A candidate's base is a merged commit
whose pull request or batch run passed `CI OK` on the identical tree, without waiting for `main`'s push run and macOS
lane; a later failure there drafts it. The 60-minute spacing rule is dropped for candidates. At the tag, the GitHub
release, PyPI, desktop signing and notarization, and the iOS build with its TestFlight upload start together, and a
candidate counts as published when all are done. Merges never pause for a release. Stable keeps its full suite,
acceptance and fleet gate.
