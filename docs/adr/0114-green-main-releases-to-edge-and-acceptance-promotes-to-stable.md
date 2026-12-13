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

# 0114: Green main releases a candidate for edge every hour, and a daily full suite promotes one to stable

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
- The bar does not drop. Each release candidate is a commit whose full suite already passed on `main`, and stable
  runs the full suite again on Linux and macOS.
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
- **RCs with sdist**: 23.5 MB per candidate instead of 5.7 MB. Nothing installs a candidate from its sdist.

## Decision Outcome

Chosen option: **release candidates through the stable pipeline, tagged on green `main` commits, with stable cut from
one of them**, because it makes every candidate a real release on GitHub, PyPI and TestFlight without changing `main`,
needs no change to release trust, and keeps the full suite as the bar for stable.

**Trigger, without a schedule.** The candidate workflow runs on each completed CI run on `main`, both the push run
and the macOS main lane. It continues only when **`main`'s head at run start** has passed both. The run is on `main`,
so `GITHUB_SHA` is that head. A candidate is therefore tagged only at `main`'s head and signed exactly like stable
today, through the Release tag and Publish workflows on `main`. Those workflows require the tagged commit to be
`GITHUB_SHA` and an ancestor of `main`. The signing environment and its policy, `main` only, do not change, and no
new ref can reach the signing secrets. The macOS lane is coalesced onto the newest commit, so its completion
usually finds that commit still at the head. If `main` has moved by then, the next completed run tries again. The
workflow also requires all of these:

- A shipping path changed since the newest candidate. The "releasable" rule stays as it was.
- No candidate was tagged in the last 60 minutes.
- No stable release and no promotion window is open (see below).

A commit held back by these limits goes out with the next completed run on `main`. There is no catch-up timer. A
maintainer can dispatch the workflow on `main` at any time, within the same limits.

**Version.** `X.Y.Z` is the next stable version, calculated from conventional commits as today. `N` counts the
candidates of `X.Y.Z`. The tag `vX.Y.ZrcN` points at the green `main` commit itself, and the version is stamped only in
the build checkout. Nothing is committed to `main`. Once a stable `X.Y.Z` is cut, the next candidate is
`X.Y.(Z+1)rc1`. PEP 440 orders `X.Y.ZrcN < X.Y.Z < X.Y.(Z+1)rc1`.

**Focused tests per candidate.** A candidate runs only what its published bytes add to `main`'s full run:

- Build, sign, notarize and attest it with the Publish steps used for stable.
- Upload the wheel only to PyPI.
- Run published-build acceptance with the `public` (install) and `update` shards on macOS and Linux.
- Upload the iOS build to TestFlight as marketing version `X.Y.Z` with a new build number, for **internal testers
  only**. App Store versions take only numbers. External testing is never enabled for a candidate.

The GitHub release is a pre-release, never Latest. A candidate that passes gets the `acceptance.json` marker, as stable
does today. A candidate that fails gets its GitHub release turned back into a draft by the same workflow. A draft is
invisible to every channel, and uv never picks a pre-release from PyPI unless asked. Yanking it on PyPI is optional
and stays a maintainer's step. The composer makes no `app-v` release for a candidate.

Expected time from green `main` to a judged candidate, from the 0.9.87 measurements: about 1 minute to plan, 7 for
Publish, 2 for PyPI and 7 for focused acceptance, plus about 2 for queueing. That is **about 20 minutes**. TestFlight
is not measured because it has never run. Its upload runs after the verdict, outside this time, and is bounded by
the workflow's 120-minute ceiling.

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

**Stable once a day, from a candidate at `main`'s head, with no change to release trust.** Stable is dispatched with
`sm release`, never on a schedule. While the promotion window is open, `main` is frozen with the existing release
freeze. The promotion candidate is the candidate at the frozen head, and stable is cut, signed and verified exactly
as today: the release pull request on `main`'s head, `main_moved`, the Release tag and Publish workflows on `main`,
and the producer refs that installed clients accept. No ref, environment, policy or binding check changes.

1. **Open.** `sm release` turns on the freeze. If the newest accepted candidate is not at `main`'s head, it dispatches
   one there, which takes about 20 minutes. To keep the freeze short, `sm release` opens the window right after a
   candidate passed, while no merge has followed it.
2. **Run in parallel.**
   - The fleet converges on the candidate at its next automatic check (every 30 minutes) and soaks it for 60
     minutes.
   - At the same time, the release pull request is cut from the frozen head and runs full candidate CI on Linux and
     macOS (33 minutes measured).
3. **Merge** once both the fleet gate and the candidate CI pass. The freeze lifts at that merge, as today. The tag,
   Publish, the wheel and sdist on PyPI, composition, full sharded acceptance, Latest and TestFlight (internal testers
   only) then run with `main` open again. The tail took 24 minutes for 0.9.87.

**Expected freeze:** about 1.5 hours when a passed candidate is already at the head. That is up to 30 minutes for the
next check, plus the 60-minute soak, and the candidate CI runs inside the soak. If a candidate must be made first, it
is about 2 hours. **The freeze closes itself.** The window carries a deadline of 3 hours, written when it opens. The
freeze check passes once the deadline is past, and the queue loop re-runs the held pull requests' freeze checks when
the window closes. So a Mac that is asleep, a failed gate or a stopped driver can never keep `main` frozen. It closes
early on any of these: the merge, a failed candidate CI or fleet gate, or `sm release --abort`. A closed window
without a merge leaves no stable release for that day.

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
measured, plus one stable release use about 80 MB a day. That leaves about 105 days of the 8.4 GB still free under a
10 GB limit. The ceiling of 24 candidates a day, about 160 MB a day, leaves about 53 days. Candidates stop, and stable
continues, once the project passes 80% of its limit. Ways to extend the runway, in order:

1. Ask PyPI for a larger limit.
2. Make the wheel and sdist smaller; the wheel has grown from 2.5 MB to 5.7 MB since 0.9.9.
3. Delete old candidates on PyPI. This frees space, but the file names can never be reused, and it needs the
   maintainer's PyPI sign-in.

**Unchanged from before:** `CI OK` on the exact `main` commit gates every release; a failed `main` run is retried
once, failed jobs only. Plugins release on merge through **Release one plugin**. Feature flags, the trust guarantees
of [0079](0079-core-pypi-trusted-publishing-is-isolated-from-builds.md) apart from the candidate upload, and default
discovery from [0110](0110-one-versionless-launcher-installs-and-opens-the-standard-app.md) stay. The repository
variable `RELEASE_CHANNELS` stays the switch. When unset, the candidate workflow builds and verifies but publishes
nothing. `edge` turns on candidates. Only a maintainer sets it.

**Build steps, one pull request each.** Steps 1 to 6 come before the first published candidate.

1. **Edge follows releases**: edge is the highest published GitHub release, with its digest. Stable hides every
   pre-release.
2. **Release lookups scale**: stable's highest version comes from `releases/latest`. Edge reads a short page of
   releases, well under the read limit; one page of 30 is about 860 KB of the 1 MB limit. Edge pins are only
   installs that hz recorded as edge, so a hand-pinned wheel stays put.
3. **Automatic updates follow edge**: the scheduler, the refresh after the app quits and the web app's automatic
   desktop update. They require the acceptance marker, apply the age gate and hold the version during a soak.
4. **Release tooling accepts `vX.Y.ZrcN`**: version and tag patterns change in Publish, PyPI, `pypi_release.py`
   (wheel-only for a candidate; the tag's commit is a green `main` commit), `release_apps.py` and the iOS release
   (internal testers only). The GitHub release is a pre-release and never Latest. A failed candidate is turned back
   into a draft.
5. **Focused acceptance**: `acceptance.yml` takes a shard selection, and a candidate runs `public` and `update`.
6. **The candidate workflow** replaces `edge.yml`. It covers the trigger on both CI runs, only at `main`'s head, the
   version rule, the tag, Publish, PyPI, focused acceptance, the marker or draft, and the TestFlight dispatch. It runs
   dark until `RELEASE_CHANNELS=edge`.
7. **Stable from a candidate**: the next candidate moves to the next version after a cut. Plugin CI refuses a core
   floor that has no final release. The release chain itself does not change.
8. **Update receipt and soak**: hz records the receipt, holds automatic updates during the soak and serves the
   receipts through a read-only operation.
9. **Promotion window and fleet gate** in `sm release`: the freeze with its 3-hour deadline and the private fleet
   list.
10. **PyPI budget guard** at 80%, then retire the `edge.json` pointer and the `edge-v` tags.

### Consequences

- Good: edge users get a signed, notarized, attested release about every hour that main changes, on the same paths as
  stable (PyPI, GitHub, TestFlight).
- Good: signing, the producer refs and every binding check stay as they are. Candidates and stable are both signed
  from `main`'s head.
- Good: edge is never behind stable, by version order and not by a pointer.
- Bad: the stable bytes are rebuilt with the final version. They are not the candidate's bytes. The full suite and
  acceptance of the final bytes cover that.
- Bad: candidates use PyPI storage that can never be reused for the same names. The runway is weeks to months unless
  the limit grows.
- Bad: merges wait while `main` is frozen, about 1.5 to 2 hours a day, and at most 3. No candidate is published in
  that window. A Mac that stays off makes the window close without a stable release, unless the maintainer waives
  it.
- Bad: a commit held back by the hourly limit waits for the next green `main`. In a quiet hour, that can be the next
  day.
- Bad: the candidate path cannot be tested without publishing. The first real candidate must be a deliberate
  dispatch.

### Confirmation

`tests/unit/release_channel_test.py` and `tests/unit/ci_test.py` pin the candidate trigger, the version and tag rules
and the activation variable. `tests/unit/pypi_release_test.py` pins the wheel-only candidate and the final-only sdist.
Update tests prove these rules: stable never selects a pre-release; edge never falls behind stable; automatic
updates on edge take only an accepted candidate and hold the version during a soak; a hand-pinned wheel stays put;
and leaving edge never downgrades.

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
