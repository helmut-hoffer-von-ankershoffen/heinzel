"""Verify that the Mac window buttons share the web title bar row's vertical centre with the sidebar icons."""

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


def test_window_buttons_are_level_with_the_title_bar_row(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    binary = tmp_path / "window-buttons"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-parse-as-library",
            "-swift-version",
            "6",
            "apple/App/WindowButtons.swift",
            "apple/tests/WindowButtonsTests.swift",
            "-o",
            str(binary),
        ],
        cwd=root,
        check=True,
        timeout=scaled(90),
    )
    subprocess.run([str(binary)], check=True, timeout=process_hang())
