# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""The release's hold gate and its status ledger (ADR 0172).

  release_control.py gate STAGE
      exit 0 unless the repository variable RELEASE_HOLD (passed as the environment variable) holds STAGE: `all`,
      or a comma or space separated list naming it. A held stage exits HELD before it writes anything; a rerun of
      the job, or a dispatch, after the owner clears RELEASE_HOLD resumes it.
  release_control.py status STAGE STATE --commit SHA --description TEXT
      post the commit status `release/STAGE` (pending, success, failure) on the release commit, linking this run.

Statuses are a display and an audit trail: anyone with write access can set one, so no irreversible step ever reads
them as proof; every such step re-reads its primary fact (tag, release assets, PyPI, App Store Connect).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

HELD = 78
STAGES = frozenset(
    {
        "tag",
        "sign-swift",
        "sign-electron",
        "github",
        "tail",
        "pypi",
        "compose",
        "acceptance",
        "verdict",
        "ios",
        "rerun",
    }
)
STATES = frozenset({"pending", "success", "failure"})
SHA = re.compile(r"[0-9a-f]{40}")
DESCRIPTION = 140  # GitHub's limit for a status description


class ControlError(Exception):
    """The command cannot run as asked."""


def held(stage: str, hold: str) -> bool:
    """RELEASE_HOLD names this stage, or all stages.

    Raises:
        ControlError: The stage or a held name is unknown (a typo must not silently release).
    """
    if stage not in STAGES:
        msg = f"unknown release stage {stage!r}"
        raise ControlError(msg)
    names = {name for name in re.split(r"[,\s]+", hold.strip()) if name}
    unknown = names - STAGES - {"all"}
    if unknown:
        msg = f"RELEASE_HOLD names unknown stages: {', '.join(sorted(unknown))}"
        raise ControlError(msg)
    return "all" in names or stage in names


def status_payload(stage: str, state: str, description: str, env: Mapping[str, str]) -> list[str]:
    """The `gh api` fields of one commit status.

    Raises:
        ControlError: Unknown stage or state.
    """
    if stage not in STAGES or state not in STATES:
        msg = f"unknown stage {stage!r} or state {state!r}"
        raise ControlError(msg)
    url = f"{env.get('GITHUB_SERVER_URL', 'https://github.com')}/{env['GITHUB_REPOSITORY']}/actions/runs/{env['GITHUB_RUN_ID']}"
    text = " ".join(description.split())[:DESCRIPTION]
    return [
        "-f",
        f"state={state}",
        "-f",
        f"context=release/{stage}",
        "-f",
        f"description={text}",
        "-f",
        f"target_url={url}",
    ]


def post_status(  # noqa: PLR0913 - the runner is injected for tests
    stage: str,
    state: str,
    commit: str,
    description: str,
    *,
    env: Mapping[str, str],
    run: Callable[[list[str]], int] | None = None,
) -> None:
    """Post one commit status on the release commit.

    Raises:
        ControlError: The commit is no full SHA or gh failed.
    """
    if not SHA.fullmatch(commit):
        msg = "a status needs the release commit's full SHA"
        raise ControlError(msg)
    argv = ["gh", "api", "--method", "POST", f"repos/{env['GITHUB_REPOSITORY']}/statuses/{commit}"]
    argv += status_payload(stage, state, description, env)
    call = run or (lambda args: subprocess.run(args, check=False, timeout=60, capture_output=True).returncode)  # noqa: S603
    if call(argv):
        msg = f"posting release/{stage} failed"
        raise ControlError(msg)


def notary_text(record: str) -> str:
    """` notary ID STATUS` from a notary record (apple/scripts/notary.py), or nothing when there is none."""
    path = Path(record)
    if not record or not path.is_file():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    submission, state = str(data.get("id", "")), str(data.get("status", ""))
    return f" notary {submission} {state}" if re.fullmatch(r"[0-9a-f-]{36}", submission) else ""


def main(argv: Sequence[str] | None = None) -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    gate = sub.add_parser("gate")
    gate.add_argument("stage")
    status = sub.add_parser("status")
    status.add_argument("stage")
    status.add_argument("state")
    status.add_argument("--commit", required=True)
    status.add_argument("--description", required=True)
    status.add_argument("--record", default="", help="a notary record whose submission id and status join the text")
    args = parser.parse_args(argv)
    try:
        if args.command == "gate":
            if held(args.stage, os.environ.get("RELEASE_HOLD", "")):
                print(f"held: RELEASE_HOLD holds {args.stage}; clear it and rerun this job to resume", file=sys.stderr)
                return HELD
            print(f"ok   release stage {args.stage} not held")
            return 0
        description = args.description + notary_text(args.record)
        post_status(args.stage, args.state, args.commit, description, env=os.environ)
    except (ControlError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"ok   release/{args.stage} {args.state}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
