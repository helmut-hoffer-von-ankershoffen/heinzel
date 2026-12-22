"""Verify that the Mac menu bar panel keeps its content's height instead of collapsing to an empty bar."""

import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="Requires SwiftUI on macOS"),
]


def test_menu_bar_panel_has_its_content_height(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    binary = tmp_path / "menu-bar-panel-frame"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-parse-as-library",
            "-swift-version",
            "6",
            "apple/App/MenuBarPanelFrame.swift",
            "apple/tests/MenuBarPanelFrameTests.swift",
            "-o",
            str(binary),
        ],
        cwd=root,
        check=True,
        timeout=scaled(90),
    )
    subprocess.run([str(binary)], check=True, timeout=process_hang())
