"""The Mac menu bar window's page column reloads a blank page once, then names why; it never stays blank."""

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


def test_menu_bar_page_column_is_never_left_blank(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    binary = tmp_path / "menu-bar-page-health"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-parse-as-library",
            "-swift-version",
            "6",
            "apple/App/MenuBarPageHealth.swift",
            "apple/tests/MenuBarPageHealthTests.swift",
            "-o",
            str(binary),
        ],
        cwd=root,
        check=True,
        timeout=scaled(90),
    )
    subprocess.run([str(binary)], check=True, timeout=process_hang())
