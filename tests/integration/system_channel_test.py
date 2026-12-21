"""`hz system channel --to ... --yes` in an isolated HZ home (the setting is `hz.update_channel`).

A bare `update_channel` was refused as unknown (bead vdyxb). Each command boots its own kernel from the configuration
on disk, as a new `hz` process does, so a switch has to survive into the next command. The commands run in-process:
a separate process escaped the suite's offline fakes and asked PyPI and github.com for edge's release on every call,
which took longer than the test's timeout on a loaded runner (bead jprz3).
"""

import json

import pytest
from typer.testing import CliRunner

from heinzel.heads.cli import build
from heinzel.kernel import boot

pytestmark = pytest.mark.integration


def hz(*args: str) -> tuple[int, dict]:
    result = CliRunner().invoke(build(boot()), [*args, "--json"])
    return result.exit_code, json.loads(result.output)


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
