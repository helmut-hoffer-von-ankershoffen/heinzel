"""The Mac app asks this Mac's hz about its own update while its window shows another computer."""

import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="Requires AppKit"),
]


@pytest.mark.timeout(120)  # A cold Swift compiler.
def test_the_app_asks_seldom_and_restarts_only_unseen_and_unused(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    binary = tmp_path / "app-follower"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-parse-as-library",
            "-swift-version",
            "6",
            "apple/App/AppFollower.swift",
            "apple/tests/AppFollowerTests.swift",
            "-o",
            str(binary),
        ],
        cwd=root,
        check=True,
        timeout=scaled(90),
    )
    result = subprocess.run([str(binary)], capture_output=True, text=True, check=False, timeout=process_hang())
    assert result.returncode == 0, result.stderr
