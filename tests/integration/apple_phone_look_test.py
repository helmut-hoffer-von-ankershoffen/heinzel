"""The iPhone and iPad app's own screens at the largest text size, and what it tells the page about its surroundings."""

import platform
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.timeout(func_only=True),  # The compiler has its own bounded deadline.
    pytest.mark.skipif(sys.platform != "darwin", reason="Native rendering requires SwiftUI and WebKit"),
]
ROOT = Path(__file__).resolve().parents[2]


def _probe(tmp_path: Path, *arguments: str) -> str:
    binary = tmp_path / "probe"
    command = ["xcrun", "swiftc", "-parse-as-library", "-swift-version", "6", *arguments, "-o", str(binary)]
    subprocess.run(command, cwd=ROOT, check=True, timeout=scaled(120))
    done = subprocess.run([str(binary)], capture_output=True, text=True, check=False, timeout=process_hang())
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_quiet_buttons_take_a_finger_and_a_sheet_says_what_is_true(tmp_path: Path) -> None:
    # Mac Catalyst measures the iPhone's views without a simulator; whole screens need one (apple/tests/README.md).
    sdk = subprocess.run(
        ["xcrun", "--sdk", "macosx", "--show-sdk-path"],
        capture_output=True,
        text=True,
        check=True,
        timeout=process_hang(),
    ).stdout.strip()
    said = _probe(
        tmp_path,
        "-target",
        f"{platform.machine()}-apple-ios18.0-macabi",
        "-sdk",
        sdk,
        "-Fsystem",
        f"{sdk}/System/iOSSupport/System/Library/Frameworks",
        "apple/App/AttentionSheet.swift",
        "apple/App/PageSurroundings.swift",
        "apple/App/WorkspaceDirectoryRow.swift",
        "apple/App/WorkspaceInformationSurface.swift",
        "apple/tests/PhoneLookTests.swift",
    )
    assert "PASS: quiet buttons take a finger, and the sheet says only what is true" in said
    assert "PASS: the offline line leaves the page its room" in said
    assert "PASS: the page follows the text size" in said


def test_the_page_leaves_room_for_window_buttons_and_follows_the_text_size(tmp_path: Path) -> None:
    said = _probe(tmp_path, "apple/App/PageSurroundings.swift", "apple/tests/PageSurroundingsTests.swift")
    assert "PASS: the page knows its surroundings" in said
