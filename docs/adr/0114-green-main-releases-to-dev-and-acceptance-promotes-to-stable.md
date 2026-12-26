---
status: proposed
date: 2026-10-31
implementation: partial
decision-makers: maintainer
amends: 0013, 0031, 0079, 0110, 0172
amends-0013: release pull requests can merge without a person
amends-0031: on Beta and Dev the check looks for that channel's newest release instead of the latest one
amends-0079: workflow code dispatches the upload; candidates upload a wheel only; a candidate's upload takes the attested wheel of the tag's build and no longer waits for the public GitHub release
amends-0110: discovery stays stable, and Dev is opt-in
amended-by: 0209
amends-0172: signing and TestFlight are admitted from a protected v* tag as well as main, and TestFlight uploads in the publish fan-out, before acceptance
related: 0008, 0085, 0094, 0096
---

# 0114: Tested main commits release Dev candidates on demand, and a daily full suite promotes one to stable

## Context and Problem Statement

Users follow one of two channels: `stable`, the default, or `dev`, whose automatic updates also take published release
candidates. The maintainer wants a release candidate (RC) on demand, within about 20 minutes of a request, tested only
where its published bytes can differ from the commit that `main` already tested, and one fully tested stable release a
day. A release candidate is a real release: tag `vX.Y.ZrcN`, a GitHub release marked pre-release and never Latest,
version `X.Y.ZrcN` on PyPI, an iOS build on TestFlight, and the same signing and provenance as stable. Releases are
dispatched; there is no scheduled release chain. How do we release candidates on demand, keep stable users on what
passed the full suite, and stay inside PyPI's storage limit?

Baseline before the amendments, at `main` `2bfae706` (stable 0.9.87):

- **The first Dev release workflow**, since removed, runs after every green `main` and builds and verifies `0.9.88.dev899` in about 2.5
  minutes. Publishing is skipped because `RELEASE_CHANNELS` is unset. The only Dev release ever published is
  `0.9.11.dev357` (a manual dispatch), so the pointer file still names it.
- **`hz system update --channel dev`** reads that pointer. In an isolated profile, hz 0.9.86 stayed on 0.9.86 and
  reported "newest release" although stable 0.9.87 was out, so today Dev falls behind stable.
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

- Dev never falls behind stable, and stable never installs a release candidate.
- The bar for stable does not drop. A candidate's tree passed the focused run that admitted it to `main`; `main`'s full
  runs follow and can withdraw it. Stable runs the full suite again on Linux and macOS.
- Releases use one trust chain: the same tag namespace, signing, notarization, provenance and trusted publishing.
- Releases have no schedule. Something that happened starts each one: a merged, tested `main` commit or a maintainer's
  dispatch.
- PyPI storage lasts. Every release candidate costs storage, and a file name can never be reused.

## Considered Options

- **Release candidates through the stable pipeline, tagged on merged, tested `main` commits; stable cut from a
  candidate** (chosen)
- **Dev as `.dev` GitHub pre-releases with a pointer asset, nothing on PyPI** (this ADR before the amendment): this is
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

Chosen option: **release candidates through the stable pipeline, each on its own release branch from a merged, tested
`main` commit, with stable cut from the base commit of one of them**, because it makes every candidate a real release on
GitHub, PyPI and TestFlight, never holds a merge on `main`, and keeps the full suite as the bar for stable.

**Release branch: one stamp commit on a merged, tested `main` commit.** Every release, candidate or stable, is cut the
same way, and `main` keeps merging while it runs:

1. The base `B` is a merged `main` commit with a tested tree. For a candidate, the candidate base rule below. For
   stable, it is a passed push run and macOS main lane on `B` or, when `B` has none of its own, the full suite on the
   stamp alone; `sm release` prefers a candidate whose base has both. `B` need not be `main`'s head.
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
  content (only the version values and one added changelog section), and the release ref matches the tag. In the
  one script (`scripts/pypi_release.py checkout`), the tag is annotated and `B` descends from a pinned floor, the
  `main` commit that gave the clients this rule, so old code never gets a new version number.

The base rule (the candidate base rule for a candidate; the stable base rule for stable) is required by the cut and
again by Publish before a secret is read. The stamp changes no code, so its tree is tested by the base rule plus the
release's own published-build acceptance.

**Release trust change, chosen by the maintainer; planned, not applied.** Release branches and every setting below
(rulesets, tag `v*` on the environments, the `pypi` tag pattern) are applied only after the owner approved the exact
settings. Signing moves from "`main` only" to "`main` or a protected `v*` tag". A `v*` tag ruleset and a `release/*`
branch ruleset restrict creation, update and deletion to the release identity. The `macos-developer-id` and
`app-store-connect` environments admit tag `v*` beside branch `main`. `release_signing_policy.py` accepts the caller
`publish.yml@refs/tags/vVERSION` on a push of a protected tag, besides today's `release-tag.yml@refs/heads/main`, and
for TestFlight `release-ios.yml` at the tag (or called from Publish), besides today's `release-ios.yml@refs/heads/main`
(ADR 0172). The workflow file of a tag run comes from the tagged commit, so a check inside it cannot protect itself. The
protection is the rulesets plus the release scope check, which keeps workflow and tool files byte-identical to reviewed
`B`. Whoever holds the release identity's token can sign any code. Installed clients already accept the producer ref
`refs/tags/vVERSION` with Publish as the workflow, but they also require the release commit on `main`. Clients from
before this amendment therefore refuse a release-branch build. One transition release, cut the old way, ships the
release source rule to the clients first.

**Candidate base: the merged commit whose tree was tested.** A candidate does not wait for `main`'s own push run or
macOS main lane on its base. Its base `B` is a merged commit whose tree is tested: a `main` push run passed `CI OK` on
`B` itself; or a `main` push run passed `CI OK` on an ancestor `A` of `B`, and every commit after `A` up to and
including `B` was admitted by a pull request run that passed `CI OK` on a tree with that commit's own git tree hash. One
commit in that range without such a run breaks the chain, and the candidate waits for a push run at or after it and
takes that run's commit as the base. There is no pre-merge batch run in this repository: a batch is 2 to 5 squashes, and
only the last one's push run (`CI batch admission`) carries `CI OK`, so a batch is covered by the push-run case. That
push run keeps the complete Linux selection over the batch's aggregate diff (`ci.yml`: a batch and a push to `main` stay
complete).

The tested tree of a pull request run is `HEAD^{tree}` of the run's checkout, recorded by the run itself and verified
as `scripts/release_candidate.py` does for release branches: recorder bytes equal to `main`'s, a complete job
inventory, and every job of the latest attempt green. The API's `head_sha` of a pull request run is the branch head,
not the merge commit it tested, so it is never used. The receipt's base is that merge's first parent `HEAD^1`, the
`main` commit the run tested on, not the event payload's `base.sha`, which is stale once `main` moved after the branch
was cut; the recorder fails the run when the checkout is not a merge of exactly two present parents whose second is
the pull request's head, and the reader requires GitHub to show the tested commit as exactly `[base, head]`. Only the
merged pull request's newest run on the same tree counts, and a rerun counts as in the release chain: up to the third
attempt, when each job that did not pass on an earlier attempt ran again and passed (amended 22 December 2026).

In every case the cut refuses while `main` is known red at `B`: the newest completed push run or macOS main lane that
covers `B` (on `B` or on the first descendant that kind ran on), or one on an ancestor of `B` after the last commit both
passed on, has failed and no later run of the same kind at or before `B` has passed. While `main` is red, only `B`'s own
passed push run (and macOS lane, if that is what failed) admits a candidate. A failed first attempt counts as red only
after its one retry also failed (see **Unchanged from before**); while the retry runs, the cut and the commit job wait
for it, so a flaky first attempt never spends a signed candidate.

**Trust argument.** Every commit since the last full `main` run was tested on its exact tree by the selection of its
own change; the cut compares tree hashes per commit and refuses on any difference. The stamp `S` adds only version
values and one changelog section, checked by content. The published files are the same bytes everywhere: the wheel
built at the tag has one sha256, recorded in its attestation, and the GitHub release asset, the PyPI upload and the
signed app's payload must all carry it. Signing, once built, is the stable signing: the same Publish jobs, the same
`macos-developer-id` and `app-store-connect` admission, Developer ID signing and notarization for the desktop app,
and iOS signing for TestFlight, for every candidate, never skipped, reused or deferred.

`main`'s push run and macOS lane cover every commit, on it or on the first descendant they run on (batch delegation, the
coalesced macOS lane). If the first run of either kind that covers `B` fails after its one retry (see **Unchanged from
before**), every candidate whose base is after the last commit that kind passed on, up to and including the failing
commit, is withdrawn (see **Withdrawal**) and is never promotable. The same workflow that watches completed `main` runs
does this; a candidate that was already installed is fixed forward. The watcher also marks a candidate that is still a
draft in Publish, so its commit job refuses. The mark is an asset `withdrawn.json` on the draft release, and the
watcher and the commit job share one concurrency group, so no watcher run falls between the commit job's check and its
publication. Stable keeps everything: the stable base rule, the full suite on the stamp
and full acceptance.

**Trigger, on demand and without a schedule.** A candidate is cut when it is asked for: a maintainer's or the release
driver's dispatch, or a merge to `main`. It takes the newest merged commit with a tested tree as `B`, wherever
`main`'s head is by then. A request may name a commit; the cut then waits until a tested base contains it. The
workflow also requires all of these:

- A shipping path changed since the newest candidate. The "releasable" rule stays as it was.
- No promotion window is open (see below). Merges continue during the window; only new candidates wait. The window
  is the one exception to the 20-minute target.

There is no minimum spacing between candidates; the former rule "no candidate was tagged in the last 60 minutes" is
dropped for candidates. One cut runs at a time (a queueing concurrency group, never cancel-in-progress once a tag
exists); requests that arrive meanwhile collapse into one for the newest base. Stable keeps its once-a-day dispatch.
There is no catch-up timer.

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
stable, and is never Latest. Composition starts when the candidate is published (the commit job has run), beside the
upload of its wheel to PyPI, and the app is published only once PyPI serves that very wheel; it is not one of the steps
that define "published". A failed composition raises an alarm; the candidate stays published and is not withdrawn, and
candidate acceptance runs on the core without waiting for the `app-v` pre-release. Stable app releases stay as they are.

**Publish fans out at the tag, and commits once.** One job builds the wheel at the tag and attests it; its sha256 in
the attestation is the anchor every later step verifies before it uses the wheel. Then these run together, none
waiting for another:

- Developer ID signing and notarization of the desktop app and notifier.
- The iOS build and its TestFlight upload as marketing version `X.Y.Z` with a new build number, for **internal
  testers only**. App Store versions take only numbers. External testing is never enabled for a candidate.
- The PyPI upload of the attested wheel (wheel only for a candidate). A final version (stable) is uploaded to PyPI only
  by the commit job, after the draft is public, because `uvx heinzel@latest` and the curl installer take a final version
  from PyPI at once. The commit job dispatches `pypi.yml` and waits for its result, so the cleanup sees a failure.
- The assembly of the GitHub release as a **draft**.

The commit point is one last job: when all of them succeeded it makes the draft a public pre-release, never Latest. The
commit job checks the base rule once more, including known red and a watcher mark, before it makes the draft public; a
candidate that fails it is cleaned up like a failed step. Dev reads only public releases, so no channel sees a partly
published candidate. **A candidate is published when that job has run**, and only a published candidate can get the
acceptance marker. If the run ends any other way than success (a failed step, a cancelled or timed-out run), a cleanup
job that runs on every such outcome acts: the draft is deleted (a release that is already public becomes a draft), the
tag and `rcN` are spent and never reused, the PyPI file and the TestFlight build are withdrawn as below, a composed
`app-v` pre-release is deleted, an alarm is raised, and the next request cuts `rcN+1`. No step is skipped, reused from
another candidate or finished later. A candidate is refused, not published without iOS, while `HEINZEL_IOS_TESTFLIGHT`
is not `true`. The alternative, PyPI and TestFlight strictly behind signing inside the commit job, burns no PyPI file on
a notarization failure but puts both uploads on the critical path; the maintainer's decision is the parallel fan-out
with automatic withdrawal.

**Withdrawal, one rule for every case** (a failed publish step, a failed acceptance, the `main` watcher): the GitHub
release and the `app-v` pre-release become drafts (or are deleted before the commit point), the workflow yanks the
PyPI file and expires the TestFlight build, and an alarm is raised. Where PyPI or App Store Connect refuses the
workflow's request, the alarm asks the maintainer to do that step.

For PyPI ([0079](0079-core-pypi-trusted-publishing-is-isolated-from-builds.md)) the registered publisher (`pypi.yml`,
environment `pypi`, version tags only) and the isolation of build and upload stay. A candidate's upload takes the
attested wheel of the tag's build and no longer waits for the public GitHub release; a final version's upload is
dispatched by the commit job after the release is public, with the commit job waiting for its result. The `pypi`
environment's tag pattern must admit `vX.Y.ZrcN`.

Published-build acceptance with the `public` (install) and `update` shards on macOS and Linux runs on a published
candidate. A candidate that passes gets the `acceptance.json` marker, as stable does today, written only when the
candidate is still public and unmarked, so an acceptance that ends after a withdrawal never marks a draft. A candidate
that fails is withdrawn by the same workflow. A draft is invisible to every channel, and uv never picks a pre-release
from PyPI unless asked.

**Target: 20 minutes from the request to a published candidate, 30 at most, when `B` has a receipt.** Without one,
the push run comes first (7 to 21 minutes measured). From the 0.9.89 measurements, Publish with signing and
notarization takes about 8 minutes (5.5 of them signing), with PyPI (about 2) and the iOS build beside it instead of
after it. TestFlight upload is unmeasured; the target is unproven until the first candidate. Over 30 minutes raises an
alarm; no step is skipped to meet it.

**Channels. GitHub releases are the one source**, the same releases that hold the PyPI files:

- `stable`: `uvx heinzel@latest`, the curl installer, `hz system update` and every check without a channel resolve
  only final versions. uv ignores pre-releases unless they are requested. The release cache hides every pre-release
  (`is_prerelease`) from stable, not only `.dev`. The highest stable comes from GitHub's `releases/latest`, which never
  returns a pre-release, and not from a page of the newest releases. Thirty candidates in a row would otherwise push
  every stable release off that page. A plugin release whose core floor has no final release yet is refused in plugin
  CI, because a resolver would otherwise pull a candidate into a stable install.
- `dev`: the highest published GitHub release, a candidate or stable, with its wheel asset and GitHub's sha256 for that
  asset. Dev is never behind stable, by version order. A manual `hz system update` on Dev installs it. **Automatic
  updates on Dev take only a release (candidate or stable) with its acceptance marker**, so an unjudged or failed
  release is never installed unattended. The `auto_update_min_age_hours` age gate (default 6 hours) applies to Dev as
  it does to stable. An installation can lower it in its own settings; the maintainers' fleet sets 0.
- Dev pins: an installation is on Dev only when hz itself installed that wheel for Dev, as recorded in
  its install receipt. A release wheel URL that a person pinned by hand stays pinned.
- Switching: Dev to stable never downgrades. An installed candidate stays until stable is at least as new. A stable
  `X.Y.Z` is cut from a candidate of `X.Y.Z`, and every later commit becomes `X.Y.(Z+1)rcN`, so the first stable at or
  above an installed candidate contains all of its commits. The state schema rule, "fix forward, never revert", stays.
- `main` (newest commit) is unchanged by this decision.

**Stable once a day, from a candidate's base, while `main` keeps merging.** Stable is dispatched with `sm release`,
never on a schedule. Nothing freezes `main`. The promotion window only stops new candidates, so the fleet converges on
one.

1. **Open.** `sm release` picks the newest accepted candidate `vX.Y.ZrcN` as the promotion candidate and opens the
   window with a deadline of 3 hours. Open waits for a running cut and takes its candidate.
2. **Run in parallel.**
   - The fleet converges on the candidate at its next automatic check (every 30 minutes) and soaks it for 60
     minutes. A Mac that is mid-soak on an older candidate finishes that soak first, which is about 2.5 hours in the
     worst case.
   - At the same time, the chain cuts `release/vX.Y.Z` from the candidate's base `B`, with the stable stamp. The full
     suite runs on Linux and macOS on that stamp commit (33 minutes measured), as candidate CI runs on a release pull
     request today. The chain tags only after `CI OK` on the stamp commit; Publish checks it again before a secret is
     read. A ruleset cannot gate a push by the release identity that it lets through.
3. **Tag** `vX.Y.Z` on the stamp once both the fleet gate and the full suite pass. Publish on the tag fans out and
   commits as for a candidate (Developer ID signing and notarization, TestFlight for internal testers, the draft
   release), except that the commit job dispatches the PyPI upload of the final wheel and sdist (`pypi.yml`) after the
   draft is made public and waits for its result (stable has no 20-minute target). The commit job makes it a public
   release that is not yet Latest. If stable's publish or acceptance fails, `vX.Y.Z` is spent and withdrawn, there is no
   stable release that day, and the next stable takes the next version, with a new window and a new fleet soak.
   Composition starts after the commit job; full sharded acceptance follows, and only then is the release marked Latest.
   The tail took 24 minutes for 0.9.87. Then the chain opens the write-back pull request to `main`.

The stable stamp and the candidate's stamp have the same base `B` and differ only in the version values and the
changelog heading. The release source rule checks that by content. The window closes on the tag, on a failed gate or
full suite, at its deadline, or on `sm release --abort`. A closed window without a tag leaves no stable release for
that day. Nothing waits on `main` in any of these cases.

**Fleet receipt: a candidate is promotable only after the maintainers' own installations ran it.** Besides the full
suite, every installation in the maintainers' Dev fleet must have installed the promotion candidate through hz's own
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

**PyPI budget.** A candidate costs 5.7 MB, and a stable release 23.5 MB. About 10 merges a day, as
measured, plus one stable release use about 80 MB a day. That leaves about 105 days of the 8.4 GB still free under a 10
GB limit. With no spacing rule there is no daily ceiling; 24 candidates a day, about 160 MB a day, would leave about 53
days. Candidates stop, and stable continues, once the project passes 80% of its limit. From
then on a promotion warns before it starts, and it refuses a wheel that no longer fits under the limit. Ways to extend the runway, in
order:

1. Ask PyPI for a larger limit.
2. Make the wheel and sdist smaller; the wheel has grown from 2.5 MB to 5.7 MB since 0.9.9.
3. Delete old candidates on PyPI. This frees space, but the file names can never be reused, and it needs the
   maintainer's PyPI sign-in.

**Unchanged from before:** a failed `main` run is retried once, failed jobs only. Plugins release on merge through
**Release one plugin**. Feature flags, the trust guarantees of
[0079](0079-core-pypi-trusted-publishing-is-isolated-from-builds.md) apart from the candidate upload and the place of
the final upload (dispatched by the commit job), and default discovery from
[0110](0110-one-versionless-launcher-installs-and-opens-the-standard-app.md) stay. The repository variable
`RELEASE_CHANNELS` stays the switch. When unset, the candidate workflow builds and verifies but publishes nothing.
`rc` turns on candidates. Only a maintainer sets it. (The candidate base changed: see **Candidate base**.)

**Built today** (`main` `26ba3fa2`, 0.9.89): Dev follows the newest release candidate or stable, and an
automatic update waits for another installation change (#1230). Publish creates the GitHub release only after all
Developer ID jobs. `release-tail.yml` uploads to PyPI after the public release, composes a final only after PyPI
serves the tag's exact Core wheel (a candidate beside its upload), and dispatches TestFlight only after acceptance and
only when `HEINZEL_IOS_TESTFLIGHT` is `true` (unset; TestFlight has never run). Publish, `pypi.yml` and Release iOS
hold no source rule of their own: each runs `scripts/pypi_release.py checkout`, which accepts `vX.Y.Z` by the release
source rule (steps 2 and 3 are built; `vX.Y.ZrcN` is step 4). `release_signing_policy.py` admits Publish at a protected `refs/tags/vX.Y.Z` only on the
tag's push, for a release-branch stamp, with the base rule on its parent; Release iOS, which runs on `main`
without the base rule, takes only a release commit on `main` (`--on-main`); no tag reaches an environment and
`admit-macos-release` still refuses a tag run until steps 5 and 6. `ci.yml` records a tested
tree (`release-candidate-source`) only for release branches, not for ordinary pull requests. **Planned, not applied
(steps 1 to 17 below):** release branches (no merge pause) and the `release/*` and `v*` rulesets, tag `v*` on
`macos-developer-id` and `app-store-connect` and `vX.Y.ZrcN` in the `pypi` environment's tag pattern need the owner's
approval of the exact settings before any of them is applied. Also planned: everything else in this decision, including
the candidate base rule, the fan-out with its commit job, the `main` watcher, the candidate
workflow, the receipts and the promotion window.

**Build steps, one pull request each, in this order.** Steps 1 to 4 need no setting change. Step 1 must be in a
stable release before the first release-branch release.

1. **Clients accept release-branch builds**: the installed desktop client's producer check (`_desktop_release.py`)
   and `pypi_release.py` take the release source rule. This ships in one more stable release cut the old way.
2. **One release source rule** in one script used by Publish, `pypi_release.py`, `release_latest.py`, the macOS
   signing admission, Release iOS and PyPI: an ancestor of `main`, or one stamp commit on a `main` ancestor with the
   release scope checked by content and the base rule on its parent.
3. **Signing policy for protected tags**: `release_signing_policy.py`, `admit-macos-release` and the Publish signing
   jobs accept `publish.yml@refs/tags/vVERSION` on a push of a protected tag, and the TestFlight admission accepts
   `release-ios.yml` at the tag (or called from Publish). The code merges dark: no tag can reach
   the environment until the settings below change.
4. **Release tooling accepts `vX.Y.ZrcN`**: version and tag patterns change in Publish, PyPI, `pypi_release.py`
   (wheel-only for a candidate), `release_apps.py`, the desktop client and the iOS release (internal testers only).
   The GitHub release is a pre-release and never Latest. A failed candidate is turned back into a draft.
5. **Settings, by the maintainer**: the `release/*` and `v*` rulesets, tag `v*` on `macos-developer-id` and
   `app-store-connect`, `vX.Y.ZrcN` in the `pypi` environment's tag pattern, and no required reviewer there. Apply
   the `v*` ruleset only after the last release tagged by Release tag on `main`.
6. **The release chain cuts a release branch**: the stamp on `release/vVERSION`, the tag pushed by the release
   identity, Publish on the tag, the tail as today, and the write-back pull request. The release pull request, its
   freeze, the `Release freeze` check and the queue's freeze file go away. Version numbers come from tags.
7. **Dev follows releases** and **release lookups scale**: Dev is the highest published GitHub release with its
   digest. Stable hides every pre-release and reads `releases/latest`. Dev pins are only installs that hz recorded.
8. **Automatic updates follow Dev**: they require the acceptance marker, apply the age gate and hold the version
   during a soak. The marker must name the digest of the wheel installed, and a wheel replaced under its tag after a
   Mac first saw it holds that version for good. Residual: whoever can write releases can replace a wheel and its
   marker together before any Mac saw either; only verifying the wheel's attestation closes that, on stable too.
9. **Focused acceptance**: `acceptance.yml` takes a shard selection, and a candidate runs `public` and `update`.
10. **Tested-tree receipt on pull request runs**: `ci.yml` records `HEAD^{tree}` of every pull request run's checkout,
    verified like `release-candidate-source` (recorder bytes, job inventory, every job of the latest attempt green).
11. **Publish fans out and commits once**: one attested wheel build, the four parallel steps, the commit job that makes
    the draft public after it checks the base rule again (known red after the retry, watcher mark; one concurrency group
    with the watcher), the PyPI upload of a final version only after that, composition only after it, and the cleanup on
    every outcome other than success (delete the draft and any `app-v` pre-release, yank PyPI, expire TestFlight,
    alarm).
12. **The `main` watcher**: on every completed push run and macOS main lane, after the one retry, it withdraws every
    candidate (and its `app-v` pre-release) whose base the failing run covers, marks a candidate still in Publish so
    its commit job refuses, and the cut refuses while `main` is known red at its base, counting descendant runs.
13. **PyPI budget guard** at 80%, merged before `RELEASE_CHANNELS=rc` can be set, since there is no daily ceiling.
14. **The candidate workflow** replaces that first workflow. It picks the newest base by the candidate base rule, applies the
    limits and one cut at a time, cuts the release branch and tag; Publish fans out and commits; the workflow writes the
    marker after acceptance of a candidate that is still public and unmarked, or withdraws it. It runs dark until
    `RELEASE_CHANNELS=rc`.
15. **Update receipt and soak**: hz records the receipt, holds automatic updates during the soak and serves the
    receipts through a read-only operation.
16. **Promotion window and fleet gate** in `sm release`: the window stops candidates only, has a 3-hour deadline and
    uses the private fleet list.
17. Retire the pointer file and the tags with a prefix of their own.

**Files the on-demand amendment touches** (named here, changed by the build steps above, none by this ADR):

- Candidate base and trigger: `.github/workflows/candidate.yml` (the candidate workflow), `.github/workflows/ci.yml` (the
  tested-tree receipt on pull request runs), `scripts/release_candidate.py`, `scripts/release_channel.py`,
  `scripts/release_chain.py`, `scripts/release_policy.py` and `scripts/release_policy.json`, and the `sm release`
  driver.
- No spacing rule: no file holds the 60-minute rule yet; `.github/workflows/candidate.yml` and
  `scripts/release_candidate.py` must not add it.
- Fan-out and commit point: `.github/workflows/publish.yml`, `.github/workflows/pypi.yml`,
  `.github/workflows/release-ios.yml`, `.github/workflows/release-tail.yml`, `scripts/pypi_release.py`,
  `scripts/release_apps.py`, `scripts/release_testflight.py`, and the app composer `next_app.py` (outside this
  repository).
- Signing admission (from the tag as well as `main`): `scripts/release_signing_policy.py`,
  `.github/workflows/release-tag.yml`, `.github/workflows/release-ios.yml`, the `macos-developer-id`,
  `app-store-connect` and `pypi` environments.
- Release branches, no merge pause: `.github/workflows/release-chain.yml`, `.github/workflows/release-freeze.yml`,
  `scripts/release_chain.py`, `scripts/merge_gate.py`, the `release/*` and `v*` rulesets.

### Consequences

- Good: no release holds a merge on `main`, for candidates or for stable.
- Good: Dev users get a signed, notarized, attested release within about 20 minutes of a request, on the same paths
  as stable (PyPI, GitHub, TestFlight).
- Good: every release has a real version in its files, tag, GitHub release and changelog, and `main` gets them back
  by an ordinary pull request.
- Good: Dev is never behind stable, by version order and not by a pointer.
- Bad: signing is reachable from protected `v*` tags as well as `main`. A leaked release identity token can sign any
  code. Today that also needs a reviewed, green merge to `main`.
- Bad: release tags are not on `main`, so tools that use `git tag --merged` or `git describe` on `main` must read
  tags directly.
- Bad: one transition release must ship the client change before the first release-branch release.
- Bad: the stable bytes are rebuilt with the final version. They are not the candidate's bytes. The full suite and
  acceptance of the final bytes cover that.
- Bad: candidates use PyPI storage that can never be reused for the same names. The runway is weeks to months unless
  the limit grows.
- Bad: no candidate is published during the promotion window, at most 3 hours a day; the one exception to the
  20-minute target.
- Bad: a candidate can be published before `main`'s own push run and macOS lane cover its base, so Dev can get a
  tree that only focused pull request selections tested (pull requests skip macOS e2e and Electron). The first
  failing run that covers it drafts the candidate; stable never promotes it; an installed one is fixed forward.
- Bad: the candidate path cannot be tested without publishing. The first real candidate must be a deliberate
  dispatch.

### Confirmation

`tests/unit/dev_build_test.py` and `tests/unit/ci_test.py` pin the candidate trigger, the version and tag rules
and the activation variable. `tests/unit/pypi_release_test.py` pins the wheel-only candidate and the final-only sdist.
Update tests prove these rules: stable never selects a pre-release; Dev never falls behind stable; automatic
updates on Dev take only an accepted candidate and hold the version during a soak; a hand-pinned wheel stays put;
and leaving Dev never downgrades.
Release source tests prove that a stamp commit is admitted only with one parent on `main`, a diff limited to version
values and one changelog section, and the matching tag. A workflow, script or dependency change on a release branch is
refused by Publish, `pypi_release.py` and the installed client alike.
Planned with steps 10 to 14: candidate base tests prove that a range with one commit lacking a tree-identical
receipt is refused, that a known red `main` at `B` refuses the cut (including a failed run on a descendant that
covers `B`), that the first failing covering run withdraws every candidate in its range, that a failure during
Publish makes the commit job refuse, and that only the commit job makes a candidate public, after all four publish
steps, with the `app-v` pre-release composed only after it.

## More Information

Sources: [PyPI storage limits](https://docs.pypi.org/project-management/storage-limits),
[uv pre-release handling](https://docs.astral.sh/uv/concepts/resolution/#pre-releases),
[PyPI trusted publishers](https://docs.pypi.org/trusted-publishers/security-model/),
[TestFlight overview](https://developer.apple.com/help/app-store-connect/test-a-beta-version/testflight-overview).

Open: the `heinzel` project's actual PyPI limit; TestFlight's upload limits and processing time. Decided: candidates
go to internal TestFlight testers only.

Amended 2026-12-13: the maintainer chose two channels. Dev is the newest release candidate, published as a real
release on GitHub, PyPI (wheel only) and TestFlight (internal testers), about hourly with focused tests. Stable is one of those candidates,
promoted once a day after the full suite on Linux and macOS. This replaces the `.dev` GitHub-only Dev releases, their
pointer and automatic stable promotion.

Amended again on the same day: the maintainer declined any merge pause for releases and chose a release branch. Every
release, candidate or stable, is one stamp commit on a `release/vVERSION` branch from a merged, tested `main` commit,
tagged there and signed from the protected tag. Version and changelog return to `main` by an ordinary pull request. This
replaces the frozen-head stable cut.

Amended a third time on the same day: release candidates are cut on demand, with no minimum spacing. A candidate's base
is a merged commit whose tree is tested: its own passed push run, or a passed push run on an ancestor with every later
commit admitted by a pull request run on its exact tree, never while `main` is known red there, checked again by the
commit job. The first failing `main` run that covers a base withdraws its candidates. At the tag, desktop signing and
notarization, the iOS build with its TestFlight upload, the PyPI upload and the draft GitHub release run together; one
commit job makes the candidate public only when all succeeded. Merges never pause for a release. Stable keeps its full
suite, acceptance and fleet gate.

**Amendment, 18 Dec (owner decision): on Dev a new release installs at once.** An installation on Dev checks every
minute, not every 5, and installs a new accepted release at that check: `auto_update_min_age_hours` is 0 on Dev unless
a settings file or variable sets it, and nothing soaks after an automatic install (the updater's 60-minute hold of the
next candidate is gone; a plan saved with one loads and ignores it). Every integrity check stays: the acceptance
marker bound to the wheel's digest, the digest first seen, the digest asked again before installing, the trial
start and the rollback. The release is found through PyPI and github.com's download redirect (`_release_index`), so a
check each minute spends no GitHub REST budget. Stable is unchanged: every 30 minutes, 6 hours, accepted releases only.

**Amendment, 22 Dec: the standard installer follows the kept channel.** `hz-install` reads `update_channel` from the
settings an uninstall keeps, in the user's scope as the updater does: a project's `hz.toml` has no say. On Dev (and on
`main`, which has no published app) it installs the app profile of the newest release candidate that is published and
has an acceptance marker bound to its wheel's digest, which must also be the profile's Core. The digest first seen and
a minimum age set by hand hold back automatic updates only, not an installation a person starts. Without a candidate, or once stable is newer, it installs the latest
stable. An unreadable setting or candidate list stops the installation; it never becomes stable silently. On either
channel it refuses to install an app older than the version that last wrote the kept data, unless a person names a
profile, and prints the command for the fitting one. Without settings the installer stays on stable (ADR 0110).

**Amendment, 22 Dec: an unknown stored channel reads as stable.** A newer hz can store a channel an older one has never
heard of, and an update can roll back to the older one. `update_channel` therefore loads any value it does not know as
`stable`, so the other settings always load. Doctor says so (`update channel`, degraded), `hz-install` says so on
stderr and installs stable, and `hz system config set` still refuses to write such a value. Files that cannot be read
at all still stop the installation. A channel is only offered once the release before it has this rule.

Amendment (22 December 2026), a candidate carries the plain number and its files become the release:

After 0.9.99 a candidate is built once as `X.Y.Z` (first 0.9.100), goes to the channel Beta as a GitHub pre-release and
is not on PyPI. The one that passes becomes the Stable release with the same files; a fix takes the next number, so a
failed candidate leaves a gap (`scripts/release_version.py`). Builds are `X.Y.Z.devN`. Stable is then no longer cut and
rebuilt from a candidate's base. "Build, candidate or release?" is answered by `scripts/release_stage.py` from the
release branch and the release's record, because the name no longer says it. The repository variable
`RELEASE_CHANNELS` switches this on with `beta`; until then candidates stay `X.Y.ZrcN` as described above.

A plain tag used to be refused at signing in its own tag run. It is now admitted only with `beta` switched on, only as
the stamp at the head of its release branch (never a commit of `main`), only before it is published, and then through
the same source rule, base rule and protected-tag checks as a candidate `X.Y.ZrcN`.

**Promotion** (`promote.yml`, `scripts/release_promote.py`): a release operator dispatches it, or `sm` does. It refuses
and names whatever is missing of these, each about exactly this version: Publish's provenance for every file, the Mac
apps like the wheel; the one complete CI run on the candidate's commit; the accepted `acceptance.json`; the standard app
that was accepted with it; 24 hours on Beta since then (an urgent fix with a recorded reason: at least 60 minutes);
a copy of a Stable installation updated to it and back, in a run of `.github/workflows/stable-update.yml` that an
operator started; the fresh installs of that acceptance run; start, quiet CPU and memory not more than 10% worse than Stable's, measured beside it in that same run; no open P0 or P1 as the caller read it within the hour; and a number above Latest. Then it writes
`promotion.json` with the proofs, who promoted it and every file's digest, clears the pre-release flag and sets Latest
in one call, but never while Latest is newer. After that `pypi.yml` uploads the same wheel at the tag, without the
source distribution, and the plugins repository makes the same `app-vX.Y.Z` its Latest. Nothing is rebuilt or signed. A
stopped promotion goes on when it is started again. Unless a promotion that counts was made already, every proof is
judged again: a record or a cleared flag that somebody put there by hand is never taken over.

PyPI can not be undone, so `pypi.yml` does not believe the record because it lies on the release. It asks for the
`promote.yml` run on `main` by a release operator whose judging and writing jobs passed and whose own artifact is this
record, byte for byte (`promoted_by` in `scripts/release_stage.py`). That run is still going then: it waits for PyPI.

A run counts only when it ran main's own code (`ran_on_main`): its commit is in the history of the protected `main` and
not older than the commit the judged version was cut from. GitHub shows a tag called `main` like the branch, and an old
run can be started again. The same rule holds for the release tail, the update from Stable and a build's acceptance.

**Channel file, the writing side** (`channel-file.yml`, `scripts/release_feed.py`; the contract is
`docs/CHANNEL_FILE.md`): written after an accepted verdict, after a promotion and daily, and signed with an Ed25519 key
of its own in the GitHub environment `release-channel`, which admits `main` only. It names a version only when main's own
run accepted it and the wheel carries our publishing workflow's provenance for the tag's commit. A channel never goes back while its
release is public, and nothing is signed on top of a file this key did not sign. The repository variable `CHANNEL_FILE`
switches it on. The first file is online before the release whose hz knows the key, because that hz no longer asks
elsewhere.

**Builds** get a small acceptance of their own (`accept-build.yml`, a few minutes): the published Stable updates in
place to the build's published wheel on Linux and macOS, serves and answers. Its `acceptance.json` has the scope
`build` and names no app, and the release tooling takes it for `X.Y.Z.devN` only. Without it no build is offered.

`dev-build.yml` makes them from main's head, at most one an hour and only when something that ships changed, in place of
the first Dev workflow and its own tags. A build has no Mac app: hz keeps the signed and notarized app of the last candidate or
release. hz takes an app only from Publish or Release tag, a Dev install needs no notarization, and signing every hour
would hand the Developer ID key to code that only focused tests have seen. Builds beyond the newest 10 are deleted once
they are 3 days old, by their exact tag shape, and only while `DEV_CLEANUP` is `on`. The tag is pushed with the release deploy key: a build's tag is a `v*` tag,
and every pattern that a signing environment admits must be created by that key alone.

**Amendment, 22 Dec (owner decision): three channels, Dev, Beta and Stable.** What each takes is one function
(`services/install/_channels.py`) that the updater, the installer and the release cache share:

| Channel | Stored as | Takes |
| --- | --- | --- |
| Stable | `stable` | final versions `X.Y.Z` GitHub does not flag as a pre-release, as before |
| Beta | `beta` | those, and accepted `X.Y.Z` that GitHub flags as a pre-release |
| Dev | `dev` | everything: also builds `X.Y.Z.devN` and today's `X.Y.ZrcN` |

- Dev was called Edge until 0.9.99, and stored under that name. hz reads the old name in a settings file, in
  `HZ_UPDATE_CHANNEL` and in the updater's saved plan as Dev. It stores `dev` only when the running hz is the installed
  uv tool, that tool is recorded as verified after its trial start, and no rollback copy or other open change is left
  (`updater/_earlier_names.py`): an earlier hz that comes back by itself finds its own word. An hz up to 0.9.99rc32
  that a person installs again later doesn't know `dev`: it follows Stable, doctor says so, and nothing is downgraded.
  0.9.98 and earlier don't start with it until the line `update_channel` is taken out of the settings file. Reading the
  old name ends with the release that raises the update floor (ADR 0180) to 0.9.100 or later. People read Dev
  everywhere, and a build as `0.9.100-dev.31`.
- A flagged `X.Y.Z` counts on Beta and Dev only once its acceptance marker names its wheel's digest. Automatic updates
  ask the same of every release on both channels, a build included.
- Versions decide by order and nothing downgrades. Leaving Dev for Beta or Stable waits until that channel is as new
  and says so.
- Beta and Dev install the release's own wheel from GitHub. Builds and plain candidates are not on PyPI, so GitHub's
  list of releases names them. It is asked at most every 10 minutes per computer, a failure included, because GitHub
  allows 60 anonymous requests an hour per address. PyPI still finds `rcN` within a minute on Dev. Beta is looked at
  every 30 minutes, like Stable, and installs at once.
- The desktop app of a flagged `X.Y.Z` installs only when the release's acceptance marker accepts that version.
- A build `X.Y.Z.devN` has no Mac app (decided 22 Dec): signing and notarizing each one would hand the Developer ID key
  to code that only focused tests have seen. hz keeps the installed app, says so in one line and never calls it behind.
  The app follows the next candidate or release. For those a missing app stays an error.

**Amendment, 22 Dec: going back to Stable keeps automatic updates.** Beta and Dev install the release's own wheel, and
on Stable such an installation used to count as pinned, so it never updated itself again. It does now: it stays until
Stable is newer, and then automatic updates move it to the package index. A release wheel a person named with
`hz system update --source` is a pin and is never undone. uv's receipt looks the same for both, so hz notes each wheel
it is told to install and each one it chooses (`services/install/_chosen_wheel.py`). Earlier versions noted neither. A
wheel without a note counts as hz's own while Beta or Dev is followed, as before. On Stable it does so only when the
updater's saved plan names a release seen on Dev; else it stays a pin. That frees most installations already stuck, once
they run a version with this rule. One that was only ever updated by hand, without the web server, needs one more
`hz system update`.

GitHub's list is read on, at most 6 pages, until it names a stable release, so many builds never hide Beta's candidate;
an answer that took more pages is kept longer. A build has no app profile, so it comes back as its wheel alone, installed
with `uv tool install`.

**Amendment, 22 Dec: nothing depends on the address of a deleted build.** Dev builds are deleted after a few days, but
uv asks the address in its receipt again whenever a plugin changes. hz therefore keeps the wheel it runs, verified by its
sha256, in its cache (`services/install/_own_wheel.py`) and hands uv that file. The receipt keeps naming the release. One
wheel is kept, replaced once a newer hz started, and removed by an uninstall or a move to the package index. If the
address can't be put back into uv's records, the tool folder is restored from a copy taken before the command. Without a
good copy a plugin change stops, changes nothing and names `hz system update`, which moves hz to the newest accepted
version of its channel. After an uninstall on Dev, `uvx heinzel@latest` asks for the newest accepted build and names its
command, never the old one, and says how the plugins come back.

**Amendment, 22 Dec: a signed channel file for Beta and Dev.** One file at a fixed address names the newest version on
each, the sha256 of its wheel and the withdrawn versions ([the format and the signing step](../CHANNEL_FILE.md)). An
Ed25519 key inside hz verifies it before use. A rising serial number refuses an older file, an expiry of at most 14 days
refuses a frozen one. hz downloads only from its fixed repository, and installs only when the signed file, the release's
`acceptance.json` and the downloaded bytes all name the same hash. So neither a leaked key alone nor write access to the
releases alone can bring in another wheel. Someone who has both still can.

hz takes the newer of the file and Stable, so Dev and Beta never fall behind Stable as the earlier pointer file did.
Missing, invalid, older or expired, nothing is taken from it: hz stays on its version and says why, and never falls back
to a way that checks less. Stable does not read it. Until a public key is shipped, hz does not ask for it, and Beta and
Dev are found as described above.

Amended 2026-12-25: a manual `hz system update` on Dev installs only what passed its tests, as automatic updates do.
A release that failed, or is still being tested, is left out and named ([0209](0209-dev-offers-only-what-passed-its-tests.md)).
