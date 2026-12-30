# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""End a pull request's Mac job when a Linux test of the same run has already failed: exit 3, else 0.

The run is refused whatever the Mac says, and the fix starts a new one. Machines with macOS are few; other pull requests
wait for them. Only a failed test step counts, never an outage or a lost machine, and only one of this attempt: a Mac
job that somebody repeats by itself runs. Whatever cannot be read lets the job go on.

CI runs it with the Mac's own Python, 3.9, before anything is installed: the standard library only, and no newer syntax.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from typing import Any

JOBS = ("Test (", "Coverage tests (", "End-to-end ")
STEPS = ("Unit and integration tests", "Run make test-cover", "Run make test-e2e")
REFUSED = 3
PAGE = 30  # as JOBS_PAGE in scripts/release_candidate.py, where the reason is
PAGES = 17  # at least 500 jobs
TIMEOUT = 15


def refusing(jobs: list[dict[str, Any]], attempt: int) -> list[str]:
    """The Linux jobs in which a test failed in this attempt."""
    return [
        job["name"]
        for job in jobs
        if job["name"].startswith(JOBS)
        and job["conclusion"] == "failure"
        and job["run_attempt"] == attempt
        and any(step["conclusion"] == "failure" and step["name"].startswith(STEPS) for step in job["steps"] or [])
    ]


def read(attempt: int) -> list[dict[str, Any]]:
    """The jobs of this run's attempt, from GitHub."""
    run = f"{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    jobs: list[dict[str, Any]] = []
    for page in range(1, PAGES + 1):
        url = f"{os.environ['GITHUB_API_URL']}/repos/{run}/attempts/{attempt}/jobs?per_page={PAGE}&page={page}"
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}"})  # noqa: S310 - GitHub's own address for this run
        with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:  # noqa: S310 - as above
            found = json.load(answer)
        jobs += found["jobs"]
        if len(jobs) >= found["total_count"]:
            break
    return jobs


def main() -> int:
    """Ask once, say what was found."""
    try:
        attempt = int(os.environ["GITHUB_RUN_ATTEMPT"])
        red = refusing(read(attempt), attempt)
    except Exception as exc:  # noqa: BLE001 - no answer of any shape may cost a pull request its Mac proof
        print(f"Linux's results cannot be read ({type(exc).__name__}: {exc}); the Mac job goes on")
        return 0
    if not red:
        print("no Linux test of this run has failed; the Mac job goes on")
        return 0
    print(
        f"::error title=Not run on the Mac::Linux already refused this run: {', '.join(red)}. "
        "The fix starts a new run; repeating the failed jobs repeats this one too."
    )
    return REFUSED


if __name__ == "__main__":
    sys.exit(main())
