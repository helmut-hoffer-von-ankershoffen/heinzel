---
status: proposed
date: 2026-12-25
implementation: built
decision-makers: maintainer
amends: 0114
amends-0114: a manual update on Dev installs the newest release that passed its tests, not the newest release; any other one only by its number
related: 0110, 0180
---

# 0209: Dev offers only what passed its tests, and says what it left out

## Context and Problem Statement

Every release gets an acceptance marker, `acceptance.json`, once it was installed, started and updated on real
machines; for the candidates 0.9.99rc70 to rc75 that took 14 to 30 minutes. Automatic updates on Dev install only a
release whose marker accepts it. The button and `hz system update` did not ask: they took the newest release. So hz
offered 0.9.99rc75 to everybody on Dev although its marker said that it failed, and nothing on the screen or in the
terminal told them. What may Dev offer, and what does it say about the rest?

## Decision Drivers

- Nobody gets a version that is known to be broken without having asked for it by name.
- "Failed" and "not tested yet" are different news: one is over, the other ends in half an hour.
- Every place in hz names the same version: the button, the command, Settings, Doctor and the notice.
- A person on Dev may still try any build. That is what Dev is for.

## Considered Options

- **Offer the newest release that passed, and say what was left out and why** (chosen)
- **Offer the newest release and warn**: every update on Dev becomes a question, and most people press Yes.
- **Delete or hide a failed release on GitHub**: whoever installed it loses the address its receipt names, and nobody
  can look at what failed.
- **Hold only what failed and offer what is still being tested**: for half an hour after each release hz would offer
  exactly what nobody has tried yet.

## Decision Outcome

Chosen option: **offer the newest release that passed, and say what was left out and why**, because it needs no
question and hides nothing.

- A release's tests have three answers. **Passed**: its marker accepts it, for exactly the wheel the release publishes.
  **Failed**: its marker refuses it or names another wheel. **Still being tested**: it has no marker and was published
  less than 45 minutes ago. Older without a marker counts as failed: nobody could test it. GitHub's Latest needs no
  marker, for a release becomes Latest only after its tests, and neither does what the signed channel file names. Any
  other final release is asked for its marker like a candidate: it is published, without the pre-release flag, before
  its tests ran.
- One function gives the newest release that passed, with the newer ones it left out and why
  (`services/install/_passed.py`). The plan and its token, the update, `hz system channel` and the release cache use
  it, and through the cache Settings, Doctor, the notice and the hint on the command line.
- **Stable** takes GitHub's Latest and nothing else, also by hand. The package index has a final release before its
  tests ran, so hz gives uv exactly that version, on the way back from Beta or Dev and with the pins kept as well; hz
  stays where the person asked the index for a range without it. A newer final release that is still being tested or
  failed is named in the same words. When nobody can say which release is Latest, hz installs nothing newer and says
  when it asks again.
- Automatic updates keep their own path and their own reasons (ADR 0114). They ask for the same marker.
- The screen and the command say it in one line: "0.9.99rc75 did not pass its tests, so it is left out." or
  "0.9.99rc76 is still being tested, it can come in about half an hour."
- `hz system update 0.9.99rc76` installs exactly that version, on Dev only. It says in one sentence what its tests said
  and that it was asked for by its number. In a terminal it asks first; without one it needs `--yes`. On Beta and Stable
  it is refused. With an active signed channel file only what that file names can be installed.
- When GitHub can't be asked for the marker of a newer release, hz says so and offers nothing newer than what is
  installed. It does not offer an older one instead, for that would hide the question. Plugins update all the same.
- This rule never goes back to an older version. Who already has a release that failed keeps it, is told so, and gets
  the next one that passes.
- A refusal is never kept for good: a marker can be replaced by an accepting one after a repeated test.

### Consequences

- Good: hz no longer offers a version its own tests refused, and says what happened to it.
- Good: "is there something new?" has the same answer everywhere.
- Bad: a new build reaches a person on Dev up to half an hour later, unless they name it.
- Bad: a look by hand costs one more request for each release that did not pass, eight at most. They go to the release's
  files on github.com, which don't count against the hourly limit of its API. After eight in a row that did not pass,
  only Latest is offered, not an older candidate that passed.

### Confirmation

Unit tests ask a made-up release server on 127.0.0.1 once for each statement above, for the plan, the update, the
channel report and the release cache. The tables of deciding functions hold the function to refusing every missing, odd
or unreadable marker. For Stable real uv updates from a local package index that already has a newer final release.

## More Information

How a release gets its marker: ADR 0114 and [the workflows](../../.github/WORKFLOWS.md).
