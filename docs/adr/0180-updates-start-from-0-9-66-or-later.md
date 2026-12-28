---
status: accepted
date: 2026-12-05
implementation: built
decision-makers: maintainer
supersedes: 0132
---

# 0180: Updates start from 0.9.66 or later

## Context and Problem Statement

Heinzel carried recovery consoles and fallbacks for installations written by releases before 0.9.66: legacy daemon
retirement ([ADR 0132](0132-explicit-legacy-daemon-retirement.md)), two one-off recoveries of interrupted updates and
answers for older servers and apps. Every installation is on 0.9.66 or later (owner, 5 Dec 2026). Should that support
stay?

## Considered Options

- **Remove it and support updates from 0.9.66 or later** (chosen).
- Keep it: code and tests that no installation can reach, and each module move has to keep them working.

## Decision Outcome

Chosen option: **remove it**, because nothing left to upgrade can use it.

- The `heinzel.heads.daemon_recovery` console, its kernel ports and its three recoveries are removed.
- Also removed: the `hz ui --supervised` vector of older service launchers, the cleanup of servers that apps before
  0.9.54 left, the fold of append-only check-in delivery records (no release wrote them; it read only what
  check-ins wrote before their first release), the move of a tick install to the resident
  service with the 0.9.58 unit text, the workspace menu the apps added for older servers, and the in-place update
  shims for releases before 0.9.66. The update checks read the manifest of 0.9.66.
- Also removed: recognising a web launcher of releases before 0.9.16 (the launcher transition stays, for a launcher
  without the recovery binding), the `heinzel.team_repository` setting and the `[workflow]`, `HZ_WORKFLOW__*` and
  `workflow` command names, the recovery of a notice store a writer from before durable notices overwrote
  (`system notify recover` is now `hz system notify resolve`, which only resolves notices whose condition holds),
  the apps' message for an hz without `ui attach`, the Mac app's fallbacks for hosts before 0.9.59, the footer slot
  only apps before 0.9.58 asked for, and the band site's previous address in the apps. The web app's content
  security policy still admits that address: apps from 0.9.66 on stream the film from it.
- Also removed: the token-only form of the pending-mutation marker (0.9.66 writes the process and boot with the
  token) and the update renderer's answers for models older than those of 0.9.66. Release acceptance updates from
  the 0.9.66 app straight to the release under test: the 0.9.43 bridge is gone, and the harness knows the foreground
  command of 0.9.66 and later only. The wait for anonymous GitHub quota stays: the 0.9.66 updater asks GitHub's
  release list once and, without quota, keeps its Core while it updates the plugins. Since 0.9.53 an update moves a
  plugin pinned to an exact version to its newest release, so the case expects the user's plugin there.
- Kept, because they refuse and support nothing older: the installer's answer to an app profile of the earlier
  format, and the start command's "predates this installer".
- Kept, because a current tool uses it: the hidden foreground flags of `hz ui` (`--port`, `--browser/--no-browser`).
  The plugin tools' screenshot capture starts the app with `hz ui --no-browser --port 0`; the flags go once it starts
  it with `hz ui serve`.
- A running 0.9.66 process imports two names from the new files while it finishes its update: the module
  `lifecycle._historical_launcher` and `notify._store.recover`. Both stay importable and unused until updates no
  longer start from a release that imports them.
- A web server or background service of 0.9.98 can go on for hours with its files replaced, while a meeting or work holds
  its restart. Its manifests are read too, and it keeps working: new files ask only what it holds. `RESTART_FIRST` says
  what has to wait for the restart: the meeting countdown, an update from a chosen source and the Mac app's cookie
  import. `updater._plugin_attestation` stays importable and unused for it, like the two names above.
- A turn of a Heinzel never begins in a process whose files another one has replaced (`_own_files.py`): old classes and
  new files side by side ended it in the middle, and what the person wrote later waited behind it. The question stays
  sent, hz restarts at once and answers it. A process that updates itself has loaded all of hz before and goes on. One
  before 0.9.99rc40 knows no such restart: it says that hz has to be started again, and the question is answered then.
- Updating from 0.9.66 or later, and talking to its servers and apps, stays supported.
- Removing a reader never deletes what it read: such files stay where they are, unread.
- Recovery of an update interrupted on a current release is unchanged.
- An installation older than 0.9.66 is not updated in place: uninstall it and install the current release. Settings
  and data stay.

### Consequences

- Good: less code, fewer tests and one supported upgrade path.
- Bad: a forgotten older installation has no guided recovery; the last release before this one still has it.

### Confirmation

The tests of the current update, daemon and uninstall paths pass; no code imports the removed modules.
