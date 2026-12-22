"""Verify that the Apple shell names the default browser for the Browser panel's "Open in …" action."""

import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="Requires AppKit's NSWorkspace"),
]


def test_default_browser_is_named_with_its_icon(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    binary = tmp_path / "default-browser"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-parse-as-library",
            "-swift-version",
            "6",
            "apple/App/DefaultBrowser.swift",
            "apple/tests/DefaultBrowserTests.swift",
            "-o",
            str(binary),
        ],
        cwd=root,
        check=True,
        timeout=scaled(90),
    )
    subprocess.run([str(binary)], check=True, timeout=process_hang())
