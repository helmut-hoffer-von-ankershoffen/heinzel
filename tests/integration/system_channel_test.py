"""`hz system channel --to ... --yes` in an isolated HZ home (the setting is `hz.update_channel`).

A bare `update_channel` was refused as unknown (bead vdyxb). Each command boots its own kernel from the configuration
on disk, as a new `hz` process does, so a switch has to survive into the next command. The commands run in-process:
a separate process escaped the suite's offline fakes and asked PyPI and github.com for edge's release on every call,
which took longer than the test's timeout on a loaded runner (bead jprz3).
"""

from typing import Any, cast

import pytest

from heinzel.kernel import boot
from heinzel.testing.heads import operate

pytestmark = pytest.mark.integration


def channel(**arguments: object) -> tuple[int, dict[str, Any]]:
    """`hz system channel` through the CLI head, on a kernel booted afresh from the configuration on disk."""
    outcome = operate("cli", boot(), "system.channel", **arguments)
    return outcome.status, cast("dict[str, Any]", outcome.payload)


def test_the_channel_switches_both_ways_through_the_command_and_stays():
    code, forward = channel(to="edge", yes=True)
    assert (code, forward["channel"], forward["changed"]) == (0, "edge", True), forward
    assert channel()[1]["channel"] == "edge"
    code, back = channel(to="stable", yes=True)
    assert (code, back["channel"], back["changed"]) == (0, "stable", True), back
    assert channel()[1]["channel"] == "stable"


def test_switching_to_the_channel_already_followed_changes_nothing():
    code, again = channel(to="stable", yes=True)
    assert (code, again["channel"], again["changed"]) == (0, "stable", False), again
