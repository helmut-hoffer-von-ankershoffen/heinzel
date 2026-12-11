# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""The policy that replaces the click on the Apple signing environments (ADR 0172).

`macos-developer-id` and `app-store-connect` have no required reviewer; GitHub admits only protected `main` to them.
Each job that names one runs this check before any step reads a secret:

  release_signing_policy.py publish --reviewed SHA      Developer ID signing and notarization in Publish
  release_signing_policy.py testflight --reviewed SHA   the iOS TestFlight upload in Release iOS

It requires the core repository on a GitHub-hosted runner or one of the owner's ephemeral VM runners (one JIT runner
per job in a fresh VM, destroyed after it: RUNNER_NAME `ghr-HOST-SLOT-YYYYmmdd-HHMMSS` and the marker
HEINZEL_VM_RUNNER=ephemeral-jit its image sets; no other self-hosted runner), protected `refs/heads/main`, a push or
dispatch event, the official caller workflow at `main` (`release-tag.yml` for Publish, `release-ios.yml` for
TestFlight), a run attempt of at most MAX_ATTEMPTS, and the commit an earlier job admitted (`--reviewed`) equal to
the commit this run checked out (Publish) or the release tag's commit on main (TestFlight). Exit 0 admitted, 1
refused with the reason.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

REPOSITORY = "helmut-hoffer-von-ankershoffen/heinzel"
MAIN = "refs/heads/main"
CALLERS = {"publish": "release-tag.yml", "testflight": "release-ios.yml"}
EVENTS = frozenset({"push", "workflow_dispatch"})
MAX_ATTEMPTS = 3  # as scripts/release_candidate.py: the first attempt and two reruns of failed jobs
SHA = re.compile(r"[0-9a-f]{40}")
# The VM runners of the Mac mini, the Mac mini Pro and the MacBook Air (owner rule 12-11).
VM_RUNNER = re.compile(r"ghr-(mini|mini-pro|air)-[0-9]+-[0-9]{8}-[0-9]{6}")
VM_MARKER = ("HEINZEL_VM_RUNNER", "ephemeral-jit")  # set in the VM runner's .env by the golden image


def trusted_runner(env: Mapping[str, str]) -> bool:
    """A GitHub-hosted runner, or one of the owner's ephemeral VM runners; never any other self-hosted runner."""
    if env.get("RUNNER_ENVIRONMENT") == "github-hosted":
        return True
    return (
        env.get("RUNNER_ENVIRONMENT") == "self-hosted"
        and bool(VM_RUNNER.fullmatch(env.get("RUNNER_NAME", "")))
        and env.get(VM_MARKER[0]) == VM_MARKER[1]
    )


class PolicyError(Exception):
    """The run may not use the signing environment."""


def admit(env: Mapping[str, str], surface: str, reviewed: str) -> str:
    """Return the admitted commit.

    Raises:
        PolicyError: Any rule of the policy is broken; the message names the first.
    """
    caller = CALLERS.get(surface)
    attempt = env.get("GITHUB_RUN_ATTEMPT", "")
    sha = env.get("GITHUB_SHA", "")
    rules = [
        (caller is not None, f"unknown signing surface {surface!r}"),
        (env.get("GITHUB_REPOSITORY") == REPOSITORY, "signing runs only in the core repository"),
        (trusted_runner(env), "signing runs only on a GitHub-hosted runner or the owner's ephemeral VM runners"),
        (env.get("GITHUB_REF") == MAIN, "signing runs only from main"),
        (env.get("GITHUB_REF_PROTECTED") == "true", "main is not protected"),
        (env.get("GITHUB_EVENT_NAME") in EVENTS, "signing runs only on a push or a dispatch"),
        (
            env.get("GITHUB_WORKFLOW_REF") == f"{REPOSITORY}/.github/workflows/{caller}@{MAIN}",
            f"signing is called only by {caller} at main",
        ),
        (attempt.isdigit() and 1 <= int(attempt) <= MAX_ATTEMPTS, f"run attempt {attempt or '?'} is past the limit"),
        (bool(SHA.fullmatch(sha)) and bool(SHA.fullmatch(reviewed)), "no exact commit to admit"),
        # Publish signs the commit it runs on; Release iOS runs on main's tip and uploads the tag's commit, which its
        # job binds to main before this check.
        (surface != "publish" or reviewed == sha, "the admitted commit differs from this run's commit"),
    ]
    for ok, reason in rules:
        if not ok:
            raise PolicyError(reason)
    return reviewed


def main(argv: Sequence[str] | None = None) -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("surface", choices=sorted(CALLERS))
    parser.add_argument("--reviewed", required=True)
    args = parser.parse_args(argv)
    try:
        sha = admit(os.environ, args.surface, args.reviewed)
    except PolicyError as exc:
        print(f"error: signing policy: {exc}", file=sys.stderr)
        return 1
    print(f"ok   signing policy: {args.surface} of {sha} admitted")
    return 0


if __name__ == "__main__":
    sys.exit(main())
