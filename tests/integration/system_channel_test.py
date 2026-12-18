"""`hz system channel --to ... --yes` through the CLI head in an isolated HZ home, one fresh boot per command.

The setting is `hz.update_channel`; a bare `update_channel` is refused as unknown (bead vdyxb).
"""

import json

import pytest
from typer.testing import CliRunner

from heinzel.heads.cli import build
from heinzel.kernel import boot
from heinzel.modules.system._service import GitHubReleases

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setattr(GitHubReleases, "edge_today", lambda *_a, **_k: ("0.9.98rc1", True), raising=False)


def hz(*args: str):
    """Run one command as its own process would: a fresh kernel reads the saved settings."""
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
