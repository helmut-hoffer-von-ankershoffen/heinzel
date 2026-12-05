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
- Updating from 0.9.66 or later, and talking to its servers and apps, stays supported.
- Data that an older release wrote and nothing has rewritten since is still read where it is.
- Recovery of an update interrupted on a current release is unchanged.
- An installation older than 0.9.66 is not updated in place: uninstall it and install the current release. Settings
  and data stay.

### Consequences

- Good: less code, fewer tests and one supported upgrade path.
- Bad: a forgotten older installation has no guided recovery; the last release before this one still has it.

### Confirmation

The tests of the current update, daemon and uninstall paths pass; no code imports the removed modules.
