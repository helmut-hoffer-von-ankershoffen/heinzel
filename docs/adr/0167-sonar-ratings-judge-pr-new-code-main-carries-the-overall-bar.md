---
status: proposed
date: 2026-11-28
implementation: built
decision-makers: maintainer (decision), architect (shape)
---

# 0167: Sonar ratings judge a pull request's new code; main carries the overall bar

## Context and Problem Statement

The `Sonar ratings` job read the project-wide reliability, security and maintainability ratings of main's latest
SonarCloud analysis, and `CI OK` requires it on every pull request. Once main fell below A, every pull request failed,
including the one that fixes it. SonarCloud's pull request analyses carry only new-code measures. No ADR covered this
gate. What should a pull request be judged on, and where does the bar for the whole project live?

## Decision Drivers

- A pull request is judged on what it changes, and the fix for a sub-A main can merge.
- A sub-A main stays visible and has an owner; no answer from SonarCloud is never a pass.
- No manual exemption and no verdict that depends on fragile analysis history.

## Considered Options

- **Two parts: the pull request's new code must be A; main's overall ratings warn on a pull request and fail on a
  push to main** (chosen)
- **A ratchet against the base analysis**: the history lookup is fragile and ties the verdict to analysis timing.
- **An exemption label**: manual and easy to abuse.

## Decision Outcome

Chosen option: **two parts**, because the pull request answers for its own code and main still answers for the whole.

- On a pull request the job polls, for a bounded time, until SonarCloud reports an analysis of this pull request's
  head SHA; without one it is a TOOL ERROR. Then the new-code reliability, security and maintainability ratings of
  that analysis must all be A.
- The pull request also adds no open vulnerability or bug (each one is named), and its own security and reliability
  ratings are A, so merging it cannot drop main's overall rating below A (0.9.59: main went to security C while the
  gate passed).
- Main's overall ratings are read too: all A passes; below A passes with a warning that names the rating.
- On a push to main the same job requires the overall ratings to be A and fails red otherwise.

### Consequences

- Good: a sub-A main no longer blocks every pull request, and the fix merges through the normal gate.
- Bad: a sub-A main is no longer stopped by the next pull request; the red main run and the warning must be owned.
- Bad: the pull request job waits for SonarCloud's analysis, up to its polling bound.

### Confirmation

The unit tests of the ratings script pin the four verdicts (new code A with main below A passes and warns, new code
B fails, an added vulnerability or a sub-A own rating fails, a missing or stale analysis is a tool error, a sub-A main
run fails), and the coverage floor tests pin the
job's events and inputs in the CI workflow.

## More Information

**Amendment, 22 December 2026: CI runs the analysis.**

SonarCloud's automatic analysis answered 25 to 45 minutes late or never and blocked two release candidates that were
otherwise green, while a scan of the same commit took two minutes. The analysis therefore moves into CI:

- The `Sonar scan` job of `ci.yml` analyses the exact head on every pull request of this repository and on a push to
  main, and waits for the quality gate, which it fails with. The scanner only uploads: waiting itself, it failed at the
  first error SonarCloud answered. `scripts/sonar_gate.py` then reads the task id the scanner left, asks for that task
  and for the gate of exactly its analysis, and asks again after an error for up to ten minutes. `Sonar ratings` runs
  after it and judges as decided above. The macOS lane, the nightly and dispatched runs are not analysed.
- The job passes its whole configuration as arguments and points the scanner's settings files to `/dev/null`. A
  settings file of the checkout could send the token to another server, start another Java or shrink the scope to
  nothing, so none is read. A `.gitignore` cannot hide tracked code either: the scanner's git filter is off. Sonar's
  default JavaScript and TypeScript exclusions (`dist`, `vendor`, `external`, every `.d.ts` and more) are replaced too:
  only `.git` and the generated `web/src/api/schema.d.ts` are left out, by name. Its guesses for bundles, generated
  code and large files are off; a test refuses tracked files it would take for minified. `.sonarcloud.properties` stays
  only for the local duplication estimate of the ship tool. Coverage stays with the coverage jobs; dependency analysis
  is off, as `Dependency audit` covers it.
- Test code is classified by path: the folders `tests`, `test` and `e2e` and files named `*_test.py`, `conftest.py` or
  `*.test.{ts,tsx,js,mjs}` are test code, judged by Sonar's rules for tests; everything else is product code, including
  `src/heinzel/testing`, which the wheel ships. One pattern list takes test code out of the sources and into the tests,
  so no file is left out, and a test pins the folders, so a new one is a decision. The automatic analysis recognised
  tests by itself; a scan without the list judges them as product code and rated main security E and reliability C.
- SonarCloud's automatic analysis is turned off for the project.
- `SONAR_TOKEN` is visible to that job's scanner step and gate step alone. The job checks out without credentials and
  runs one file of the checkout, `scripts/sonar_gate.py`, only after its bytes match the SHA-256 in `ci.yml`. A person
  who can push a branch here can still change the workflow itself: this is the reviewed-PR trust the other CI secrets
  have.
- The token is a full token of a Sonar account: it may do whatever that account may, in every project, not only submit
  analyses. It expires on 20 March 2027; on that day every pull request and main turn red. The maintainer rotates it at
  least every 90 days and revokes it at the first doubt. Better, and still to do: a separate Sonar user for CI with
  only "Execute Analysis" on this project. The job uses the GitHub environment `sonar`, meant to hold the secret for
  `main` and `refs/pull/*/merge` only, so that a workflow on another branch or tag cannot read it.
- Forks and Dependabot get no secret and so no scan. Their pull requests stay red, because no analysis is never a pass;
  a maintainer carries the reviewed commits on a branch of this repository.

- On a push to main the ratings are read from the analysis of exactly that commit, so overlapping main runs do not
  judge each other's code.

Consequences: a quality gate that fails on main, or a scanner that cannot reach SonarCloud, now fails main's run too.
There is no bypass: wait and rerun the failed jobs. A final is cut only from a main commit whose first attempt was
green, so after an outage it is cut from the next main commit. The unit tests pin when the scan runs, what the ratings
need and that no other job holds the token.

**Amendment, 30 December 2026: the scan rides out a short outage.**

A server error of SonarCloud eleven seconds after the start turned a whole run red. The pinned action now only installs
the scanner. `scripts/sonar_scan.py` starts it with the same arguments, and again at most twice when the last cause the
scanner names is a server error or a lost connection to SonarCloud; every other failure stays red at once. It is the
second file of the checkout that runs with the token, pinned by its SHA-256 like `scripts/sonar_gate.py`.
