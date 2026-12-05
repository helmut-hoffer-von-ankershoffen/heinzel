"""Every prominent native button goes through the one helper that keeps its label readable."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
APP = Path(__file__).resolve().parents[2] / "apple/App"


def test_only_the_shared_helper_uses_the_prominent_button_style() -> None:
    # A bare style inherits a container's ink as its label colour: dark text on the dark accent fill.
    uses = [
        (path.name, line.strip())
        for path in sorted(APP.rglob("*.swift"))
        for line in path.read_text(encoding="utf-8").splitlines()
        if "borderedprominent" in line.lower()
    ]
    assert uses == [("WorkspaceDirectoryRow.swift", "content.buttonStyle(.borderedProminent)")], (
        "use .prominentButtonStyle() instead of the bare prominent button style"
    )
