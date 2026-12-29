"""Read the actual Makefile's E2E commands without building or running a fixture."""

import os
import shlex
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def workers(cpus: int | None = None, platform: str = sys.platform, suite: str = "") -> str:
    """Tests side by side: 3, but 2 on a Mac with fewer than 6 cores (GitHub's, and our smallest VMs, have 3).

    web-7 times how soon a change is seen: one at a time.
    """
    if suite == "web-7":
        return "1"
    return "2" if platform == "darwin" and (cpus or os.sysconf("SC_NPROCESSORS_ONLN")) < 6 else "3"


def lane_commands(suite: str = "", *given: str) -> list[list[str]]:
    """Expand the real recipe, including its README split, while leaving every dependency unexecuted."""
    result = subprocess.run(
        ["make", "--no-print-directory", "-n", "test-e2e", f"SUITE={suite}", "STEPS=e2e-lane-steps", *given],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    [line] = [line for line in result.stdout.splitlines() if line.startswith("e2e-lane-steps ")]
    return [shlex.split(step.partition("=")[2]) for step in shlex.split(line)[1:]]
