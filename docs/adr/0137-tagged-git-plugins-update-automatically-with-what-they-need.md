---
status: proposed
date: 2026-11-07
implementation: built
decision-makers: maintainer
amends: 0116
amended-by: 0168
amends-0116: plugins pinned to a tagged GitHub commit update automatically, together with the plugins they need
related: 0094
---

# 0137: Tagged git plugins update automatically, with what they need

## Context and Problem Statement

[ADR 0116](0116-automatic-updates-are-scheduled-by-the-running-app-server.md) leaves every plugin from git to be
updated by hand. A catalog plugin is installed from git, pinned to one commit
(`name @ git+https://github.com/OWNER/REPO@<commit>#subdirectory=plugins/<name>`), so the automatic updater left
exactly the plugins people install most often where they were, without a word. Plugins have their own versions and
their own tags, `<distribution>/vX.Y.Z` ([ADR 0094](0094-plugins-own-features-and-independent-delivery.md)), and one
plugin can need a newer release of another. How do such plugins update as safely as the ones from PyPI, and how do
plugins that need each other move without one of them holding back hz or the rest?

## Decision Drivers

- The same safety as for PyPI: stable releases only, a minimum age, exact versions, verified from metadata, and
  everything put back on any failure.
- A git tag can move; what is installed must be the commit announced.
- One resolver run for everything that moves; nothing is ever run to learn what a plugin needs.
- ADR 0094 independence: one plugin that can't move holds back only the plugins that need it, never hz or others.

## Considered Options

- **Follow the release tags of plugins pinned to a GitHub commit, and move each with the plugins it needs** (chosen)
- Follow the default branch: moves on every commit, no version, nothing to age.
- Keep git plugins by hand (ADR 0116): the catalog's plugins never update by themselves.

## Decision Outcome

Chosen option: **follow the release tags**, because a tag names a version and a commit that can be aged, recorded
and checked again, exactly like hz's own release tag.

- **Announce.** A plugin pinned to a full commit of a GitHub repository is asked through the GitHub API (the gh login,
  or the plugin settings' token), in bounded requests: one listing of its tags `<distribution>/v`, then the commit
  the newest stable one names and its date. Pre-releases, development releases and other tag shapes are ignored. The
  release counts once it is as old as `auto_update_plugin_min_age_hours`, by the later of its commit date and, for an
  annotated tag, the tag's date. The commit is recorded with the news. The project table at that commit must name the
  tag's version. A failed check keeps the news from before, as for PyPI.
- **Apply.** `system.apply-announced` installs such a plugin at exactly the recorded commit, asks only it again
  (`--refresh-package`, `--reinstall-package`) and holds everything else as ADR 0116 does. Before anything is
  installed, its tag must still name the recorded commit, or nothing is installed and one message says so.
  Afterwards its metadata must name the announced version and its `direct_url.json` the recorded commit, or the tool
  folder is put back. The receipt names the new commit: the plugin stays pinned.
- **Plugins that need plugins.** What each installed plugin requires of another is read from its metadata
  (`Requires-Dist`); what a new release requires, from PyPI's release JSON or the project table at the tagged commit.
  A release that needs another plugin newer moves only together with that plugin's own release, in the same uv run,
  dependencies first in the news. If that release can't move (too new, held back, not released), the plugin that needs
  it waits too, and so does a release an installed plugin doesn't allow; one line in the log and in the Updates
  status (`plugins_held`) says so. Only that closure waits: hz and unrelated plugins update as before.
- Plugins from a git branch, another host, a folder or a URL, and git plugins whose repository has no such tags, stay
  updated by hand; the Updates pane names only those.

### Consequences

- Good, because catalog plugins update by themselves with the same checks as PyPI plugins and hz.
- Good, because plugins that need each other never land half updated, and never hold back hz.
- Bad, because a lightweight tag set today on an old commit counts as old as the commit: git records no date for it.
- Bad, because whether a new plugin release allows the new hz is still left to uv: a conflict puts everything back.

### Confirmation

Unit tests fake GitHub's answers: tag listing, a moved tag refused, a release too new, pre-releases ignored, a
dependency closure announced together, a dependent held when its dependency can't move, and hz and unrelated plugins
unaffected; the apply tests check the commit installed and verified.

**Amendment, 12 Nov: an update run by hand follows the same releases, once the person agrees.**
`hz system update` and the app's **Update all** used to keep every plugin at the exact version or commit
`hz system plugin add` recorded ("pinned; newer releases not checked"), although automatic updates already moved the
same plugins. A pin made by an add records what was installed; it is not a decision to stay there. So an update a
person agreed to (the question on a terminal, `--yes`, or the app's confirmation) asks the same sources: a plugin
pinned to a commit of a GitHub repository goes to the commit of its newest stable release tag, and one pinned to an
exact index version follows the index from then on. It never moves back, and never guesses: a plugin whose repository
tags no releases, or whose releases can't be asked, stays and the plan says why.

Without agreement (a script,
`--json`, the REST API without `yes`) pins stay as before, and `--keep-pins` keeps them on purpose. The update shows
its plan first (`--preview` shows only that) and can bring an installed desktop app along with `hz app install`.

**Amendment, 28 Nov: a tagged release is as old as its published GitHub Release.** Git dates are set by whoever
makes the commit or the tag, so a backdated commit aged at once. A tagged release now counts from the
`published_at` of its GitHub Release (`/releases/tags/<distribution>/v<version>`), never earlier than its commit or,
for an annotated tag, the tag. A tag without a published Release (none, or a draft) is not announced, and the Updates
status says so in `plugins_held`; an update run by hand still offers it once a person agrees. A recorded commit must
be exactly 40 hexadecimal characters (a trailing newline is refused). This supersedes "by the later of its commit date
and the tag's date" above, and the consequence about lightweight tags.

**Amendment, 28 Nov: a moved or unreadable plugin tag holds only its closure.** Before anything is installed, the
tag of each announced plugin is asked again. A plugin whose tag now names another commit, or can't be asked, is taken
out of the news together with every announced plugin whose release needs it (the same closure as at announce time),
with one line each in `plugins_held`; hz and the other plugins apply. Only a moved tag of hz itself fails the plan,
and so does a plugin tag when nothing else is left to apply. This replaces "nothing is installed and one message says
so" under Apply for plugins.

**Amendment, 13 Dec (owner decision 12-13): on edge, our own attested plugin releases install at once.** Plugins
should not wait a day on the maintainers' edge installations. On the `edge` channel, a release of a plugin from the
package index counts as old enough at once (minimum age 0) when all of these hold: the first-party plugin repository
`heinzel-plugins` has a published GitHub Release (no draft, no pre-release) on its tag `<distribution>/v<version>`;
every file PyPI has of that version is one of that Release's files (the same SHA-256, none yanked); and every such
file has, in that repository's attestation store (one full page of provenance statements per file), a SLSA v1
statement that names exactly that SHA-256, the repository (by name and by GitHub's numeric repository and owner ids),
`.github/workflows/release.yml` at `refs/heads/main`, a GitHub-hosted runner, that workflow as builder, a run of that
repository as invocation and its `main` as source.

Anything else fails closed to `auto_update_plugin_min_age_hours`: a third-party plugin, a
plugin pinned to a git commit (no attestation covers a commit), a missing, unreadable or mismatched attestation, and
every plugin on `stable`. A release that is already old enough is never asked about its attestation.

Applying holds
each announced plugin at its exact version. Only a plugin that took this path gets its own resolver cutoff
(`--exclude-newer-package`): the upload time of the last file the check verified, carried in the plan and rounded up
to the second, so a file added to that version after the check (PyPI allows it) is never installed; every other plugin
keeps the minimum age's cutoff, as on stable. What they need still resolves within it. The residual window is files
uploaded in the same second as the last verified one; pinning the attested SHA-256 values into the install, or
verifying the downloaded file, closes it and is planned with the Sigstore step.

Automatic updates now run on `edge` for plugins:
hz itself on edge moves too since ADR 0114 step 8: an accepted release, old enough, after the soak, from its own wheel
bound by its digest; an announcement without hz keeps an installation on edge's release wheel that wheel.

On edge the server looks every 5 minutes (plus up to 1 minute at random) instead of every 30;
it asks PyPI per plugin, GitHub only for tagged plugins (cached 10 minutes by `gh api`) and for a release new enough to
need its attestation, so the GitHub request budget is not at risk. A release is noticed within about 6 minutes of its
PyPI upload and installs after the 30-second countdown once nothing is busy.

Built: the statement check against GitHub's attestation API, the edge gate, the edge cadence and the apply options.
**What the check proves, plainly:** the statement's fields (workflow, ref, runner, repository, builder) are read from
the statement body, which whoever stores it chooses; GitHub's API does not vouch for them, because anyone with write
access to the repository can store an attestation, and an unsigned hand-written statement passes today's check. The
gate therefore means "PyPI has these files AND someone with write access to `heinzel-plugins` published a Release with
them and stored a statement for them" instead of "PyPI upload AND 24 hours": a real second factor against an attacker
who has only a PyPI account, not against one who also has write access to the plugin repository.

Only the Sigstore
signature and certificate check (`gh attestation verify` with the repository, signer workflow, `main` and
hosted-runner requirements) makes the fields authenticated. It is planned and must come before the path is offered on
`stable` or to any installation that is not the owner's own, and before a second repository is trusted. Until then
the path stays on `edge` on the owner's Macs. GitHub's answers are cached 10 minutes (`gh api`), so a withdrawn
Release may be trusted that long.

Also planned, an owner setting that is not applied here: immutable releases for
`heinzel-plugins`, because a Release's assets can be changed today, which would let a changed asset pass the
"PyPI's files are the Release's files" check. Planned besides: automatic updates of hz itself on edge (ADR 0114 step 8). The `stable` channel is unchanged.

**Amendment, 18 Dec (owner decision): on edge, no wait for a new first-party plugin release and no attestation.** On
`edge` a new release of a followed plugin (pinned to a GitHub commit whose repository tags its releases) installs at the
next check, from the commit its tag names, only when that repository is one of the maintainer's, matched whole by owner
and name: `heinzel`, `heinzel-plugins`, `heinzel-media` and `heinzel-acme`. It still needs its published GitHub
Release, a commit whose project says the tag's version, the tag asked again before installing, the metadata check after
it and the rollback. A followed plugin from any other repository waits the minimum age on edge too. A first-party
release from PyPI installs at once when PyPI's files are exactly files of the published GitHub Release of
`heinzel-plugins` on its tag, asked at the check and again before installing; the build attestation is no longer asked.

Its statement was never signature-checked, so it proved only write access to the repository, which the Release's own
digests prove as well. Every other release, and every release on `stable`, waits `auto_update_plugin_min_age_hours` (24) as before. The check
runs every minute on edge (ADR 0114, amended 18 Dec).

**Amendment, 22 Dec: the newest release that is old enough and fits, not only the newest one.** A plugin with eight
releases in 25 hours stayed where it was on `stable` for four days, because the minimum age was measured for its newest
release alone. Automatic updates now look from the newest release back to the installed one, on PyPI and at release
tags, and take the first that is old enough, that hz allows (the hz installed with it, `Requires-Dist: heinzel`) and
that can move with what it needs of other plugins. The next one follows once it is old enough. They never step back.

- **Withdrawn while it waited:** a release that is yanked, or whose tag or GitHub Release is gone, a draft or a
  pre-release, is passed over. Whoever replaces a faulty release has to withdraw it: a newer version alone says nothing
  against the one before, for every quick release would look the same.
- **Requests:** PyPI's one answer lists all releases. Of a tag that waits, GitHub is asked once for its Release and
  again when it is due; at most 12 tags of a plugin are new at one check. What a release needs is read once.
- **What the status says:** the release that comes next and the newest one, each with its time, and why the newest
  release that is old enough but doesn't fit waits. A release hz doesn't allow is no longer left to uv, which undid
  the whole update for it.
- **hz itself** follows the same rule on `beta` and `edge` when a person set a minimum age, or while the newest release
  has no verdict; `stable` did already. Once a signed channel file is used, only the releases it names count.

**Amendment, 22 Dec: `stable` stays calm.** Each automatic update restarts hz, so following a plugin with eight
releases a day would restart it eight times a day, and hz's own releases restarted it five times on 13 December. On
`stable` what is new, hz and plugins together, waits until 12 hours have passed since the last automatic update that
worked. hz checks again when they are over, and what installs is the newest release of each that is old enough then,
so nothing is lost. A new hz goes at that moment and takes the plugins along. Plugins without one wait at most 12 more
hours for a good moment: with an hz release that will be old enough by then, or once nobody has asked hz to do anything
for 15 minutes (requests that change something count, an open page that only reads doesn't).

- **Never held:** hz and all plugins when the installed version of what moves was withdrawn (yanked or deleted on PyPI;
  a tagged plugin's GitHub Release gone or a draft); `beta` and `edge`; a person who clicks Update or runs
  `hz system update`. If PyPI or GitHub can't say whether a version was withdrawn, the update waits.
- **What the status says:** from when hz or plugin updates install, and that Update in the footer installs them now.
- The time of the last update is kept in the state file, so a restart does not start or end the wait.
