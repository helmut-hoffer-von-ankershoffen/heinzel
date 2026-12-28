"""The Apple app's screenshot (ADR 0233) and camera for a chat, with a script in the place of the Mac's own tool.

No test takes a picture of a screen, opens a camera or opens a question of macOS. What only a person can
see: the dragging itself, the system's window picker, the camera, and the questions for the right to both.
"""

import platform
import plistlib
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.timeout(func_only=True),  # The compiler has its own bounded deadline.
    pytest.mark.skipif(sys.platform != "darwin", reason="Requires AppKit and ScreenCaptureKit"),
]
ROOT = Path(__file__).resolve().parents[2]


def _probe(tmp_path: Path, *arguments: str) -> str:
    binary = tmp_path / "probe"
    sources = ["apple/App/Screenshot.swift", "apple/tests/ScreenshotTests.swift"]
    command = ["xcrun", "swiftc", "-parse-as-library", "-swift-version", "6", *arguments, *sources, "-o", str(binary)]
    subprocess.run(command, cwd=ROOT, check=True, timeout=scaled(120))
    home = tmp_path / "home"
    home.mkdir()
    done = subprocess.run([str(binary), str(home)], capture_output=True, text=True, check=False, timeout=process_hang())
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_a_screenshot_goes_to_the_page_and_leaves_nothing_on_the_disk(tmp_path: Path) -> None:
    target = f"{platform.machine()}-apple-macosx15.0"
    assert "PASS: a screenshot goes to the page and nowhere else" in _probe(tmp_path, "-target", target)


def test_a_phone_hands_over_only_the_screenshot_that_was_tapped(tmp_path: Path) -> None:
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
    )
    assert "PASS: a phone hands over the screenshot that was tapped" in said


def test_only_the_workspaces_own_page_may_ask_for_the_camera(tmp_path: Path) -> None:
    binary = tmp_path / "page-camera"
    sources = [
        "apple/App/Endpoint.swift",
        "apple/App/BrowserNetwork.swift",
        "apple/tests/PageCameraTests.swift",
    ]
    command = ["xcrun", "swiftc", "-parse-as-library", "-swift-version", "6", *sources, "-o", str(binary)]
    subprocess.run(command, cwd=ROOT, check=True, timeout=scaled(120))
    said = subprocess.run([str(binary)], check=True, capture_output=True, text=True, timeout=process_hang()).stdout
    assert "PASS: only the workspace's own page may ask for the camera" in said


def test_only_a_persons_press_takes_one_and_macos_is_told_what_for() -> None:
    navigation = (ROOT / "apple/App/Navigation.swift").read_text(encoding="utf-8")
    gate = navigation.split('if message.name == "heinzelScreenshot" {', 1)[1].split("return\n", 1)[0]
    assert "externalLinks.consumeActivation()" in gate
    app = (ROOT / "apple/App/HeinzelApp.swift").read_text(encoding="utf-8")
    assert "AreaScreenshot.clear()" in app
    assert "CGRequestScreenCaptureAccess" not in app, "the question comes at the first press, never at start"
    info = plistlib.loads((ROOT / "apple/App/Info.plist").read_bytes())
    assert "when you press Screenshot" in info["NSScreenCaptureUsageDescription"]
    phone = plistlib.loads((ROOT / "apple/App/iOS-Info.plist").read_bytes())
    assert "NSPhotoLibraryUsageDescription" not in phone, "Apple's picker needs no access to the library"
