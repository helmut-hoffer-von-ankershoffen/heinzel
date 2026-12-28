"""Exercise the Mac tap's PCM buffer, each workspace's yes and another computer's levels, with no capture or app."""

import platform
import plistlib
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.integration, pytest.mark.macos_specific]


def test_system_audio_permission_description_exists():
    with (ROOT / "apple/App/Info.plist").open("rb") as source:
        assert plistlib.load(source)["NSAudioCaptureUsageDescription"].strip()


def test_background_capture_is_ios_app_only():
    with (ROOT / "apple/App/iOS-Info.plist").open("rb") as source:
        info = plistlib.load(source)
    assert info["UIBackgroundModes"] == ["screen-capture", "audio", "remote-notification"]
    assert info["NSScreenCaptureUsageDescription"].strip()
    for target in ("App/Info.plist", "Widgets/Info.plist", "Widgets/iOS-Info.plist"):
        with (ROOT / "apple" / target).open("rb") as source:
            assert "UIBackgroundModes" not in plistlib.load(source)


@pytest.mark.skipif(sys.platform != "darwin", reason="Core Audio requires macOS")
@pytest.mark.timeout(75)
@pytest.mark.parametrize(
    ("fixture", "flags"),
    [
        ("tests/fixtures/apple-audio-samples.swift", []),
        ("apple/tests/SystemAudioConsentTests.swift", ["-parse-as-library"]),
    ],
    ids=["samples", "consent-and-levels"],
)
def test_the_tap_hands_over_what_it_may(tmp_path, fixture, flags):
    probe = tmp_path / "audio-probe"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            *flags,
            "-swift-version",
            "6",
            "-target",
            f"{platform.machine()}-apple-macosx15.0",
            str(ROOT / "apple/App/SystemAudio.swift"),
            str(ROOT / fixture),
            "-o",
            str(probe),
        ],
        check=True,
        timeout=scaled(60),
    )
    subprocess.run([str(probe)], check=True, timeout=process_hang())
