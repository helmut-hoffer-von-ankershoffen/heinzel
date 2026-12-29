"""Exercise the Mac tap's PCM buffer, each workspace's yes and another computer's levels, with no capture or app."""

import platform
import plistlib
import re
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


HELPER = "withdrawSystemAudio(from: "


def _function(source: str, name: str) -> str:
    """The function as it stands in the app, up to the brace that closes it."""
    start = source.index(f"    private func {name}(")
    return source[start : source.index("\n    }\n", start) + 7]


def _app() -> str:
    return (ROOT / "apple/App/HeinzelApp.swift").read_text(encoding="utf-8")


@pytest.mark.skipif(sys.platform != "darwin", reason="Core Audio requires macOS")
@pytest.mark.timeout(75)
def test_a_refused_switch_leaves_no_yes(tmp_path):
    source = _app()
    cut = _function(source, "finishPendingSwitch") + _function(source, "withdrawSystemAudio")
    fixture = (ROOT / "tests/fixtures/apple-system-audio-withdraw.swift").read_text(encoding="utf-8")
    program = tmp_path / "withdraw.swift"
    program.write_text(fixture.replace("    // THE APP'S OWN FUNCTIONS\n", cut), encoding="utf-8")
    probe = tmp_path / "probe"
    target = f"{platform.machine()}-apple-macosx15.0"
    command = ["xcrun", "swiftc", "-parse-as-library", "-swift-version", "6", "-target", target]
    subprocess.run(
        [*command, str(ROOT / "apple/App/SystemAudio.swift"), str(program), "-o", str(probe)],
        check=True,
        timeout=scaled(60),
    )
    done = subprocess.run(
        [str(probe)],
        env={"HOME": str(tmp_path), "CFFIXED_USER_HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
        timeout=process_hang(),
    )
    assert done.returncode == 0, done.stderr
    assert "PASS: a refused switch leaves no yes" in done.stdout


def test_every_way_out_of_a_workspace_takes_the_yes_along():
    source = _app()
    assert f"{HELPER}endpoint.origin)" in _function(source, "disconnect")
    assert f"{HELPER}removed.origin)" in _function(source, "forgetSingle")
    # Each place that acts on a refused sign-in, and each that marks a workspace as needing one.
    refusals = [found.start() for found in re.finditer(r"\.revokesAccess\b|\.refuses == true", source)]
    assert len(refusals) == 4
    for at in refusals:
        assert HELPER in source[at : at + 160], source[at - 200 : at + 160]
    connect = source.split("do { try await target.verify() }", 1)[1].split("private func installWorkspace", 1)[0]
    for caught in connect.split("catch ConnectionError.authentication")[1:]:
        assert f"{HELPER}target.origin)" in caught[:260], caught[:260]
    # A fresh link may lead to another machine, though nothing was refused: the draft says so, whatever its source.
    assert "pastedLink: true)" in _function(source, "connectDraft")
    assert f"if selection.pastedLink {{ {HELPER}target.origin) }}" in _function(source, "installWorkspace")
    assert "menuRevision: menuRevision, pastedLink: pastedLink)" in connect
    # One helper does it, so a new place has one thing to call.
    assert source.count(").withdraw()") == 1
    assert "SystemAudioConsent(origin: origin).withdraw()" in _function(source, "withdrawSystemAudio")
