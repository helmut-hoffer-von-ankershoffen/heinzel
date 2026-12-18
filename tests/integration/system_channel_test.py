"""`hz system channel --to ... --yes` as a real process in an isolated HZ home (the setting is `hz.update_channel`).

A bare `update_channel` was refused as unknown (bead vdyxb). Each command is its own process, as for a user.
"""

import json
import subprocess
import sys

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.integration


def hz(*args: str) -> tuple[int, dict]:
    done = subprocess.run(
        [sys.executable, "-m", "heinzel", *args, "--json"],
        capture_output=True,
        text=True,
        timeout=scaled(120),
        check=False,
    )
    return done.returncode, json.loads(done.stdout)


def test_the_channel_switches_both_ways_through_the_command_and_stays():
    code, forward = hz("system", "channel", "--to", "edge", "--yes")
    assert (code, forward["channel"], forward["changed"]) == (0, "edge", True), forward
    assert hz("system", "channel")[1]["channel"] == "edge"
    code, back = hz("system", "channel", "--to", "stable", "--yes")
    assert (code, back["channel"], back["changed"]) == (0, "stable", True), back
    assert hz("system", "channel")[1]["channel"] == "stable"


def test_switching_to_the_channel_already_followed_changes_nothing():
    code, again = hz("system", "channel", "--to", "stable", "--yes")
    assert (code, again["channel"], again["changed"]) == (0, "stable", False), again
