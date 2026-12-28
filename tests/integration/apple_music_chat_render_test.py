"""Render the Music and Chat widget at iPad large and extra large and compare its layout with recorded goldens.

Full, empty and signed-out states in light and dark, with a real album poster. The probe also lays each case out
and checks the visible links: chat rows per size (large 2, extra large 5), the header, footer and sign-in links, all
inside the widget, and at accessibility5 that large drops the artwork. macOS does not grow fonts with Dynamic Type,
so real accessibility text sizes still need the iOS Simulator. Record new goldens after an intended layout change:
`probe ARTWORK GOLDENS --record --out DIRECTORY`, then look at every PNG in DIRECTORY.
"""

import platform
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="Renders SwiftUI with the macOS SDK"),
    pytest.mark.timeout(400),
]
ROOT = Path(__file__).resolve().parents[2]
SHARED = [
    "DeviceActionKey",
    "DeviceAction",
    "PushKeyStore",
    "AttentionState",
    "AttentionClient",
    "DeviceActionSigner",
    "AttentionIntents",
    "LiveActivities",
    "LiveDisplayKey",
    "PushPayload",
    "SoundscapeIntents",
    "SoundscapePlayback",
    "SoundscapeRepeat",
    "AlbumLibrary",
    "NativeRoute",
    "ActivityWidgetData",
    "ActivityCatalog",
    "WidgetCredentialStore",
    "WidgetSnapshotClient",
    "WidgetFencedEnrollment",
    "WidgetEnrollmentTransport",
    "WidgetRenewal",
    *(f"HeinzelCard{name}" for name in ("", "Reading", "Colours", "Icons", "Store", "Client", "Press", "Picker")),
]
CARD_WIDGET = [f"HeinzelCard{name}" for name in ("Plan", "View", "ViewParts", "ViewChart", "ViewPage", "Widget")]
ARTWORK = ROOT / "web/src/sound/album-art/berlin-evening-extended.webp"
GOLDENS = ROOT / "tests/fixtures/apple-music-chat-goldens.json"


def probe_source() -> str:
    """The widget file without its @main bundle, then the probe: private views are visible only in one file."""
    widgets = (ROOT / "apple/Widgets/HeinzelWidgets.swift").read_text(encoding="utf-8")
    entry = "@main\nstruct HeinzelWidgets: WidgetBundle"
    assert widgets.count(entry) == 1
    probe = (ROOT / "tests/fixtures/apple-music-chat-render.swift").read_text(encoding="utf-8")
    return widgets.replace(entry, "struct HeinzelWidgets: WidgetBundle") + "\n" + probe


def test_music_and_chat_layout_matches_the_goldens(tmp_path: Path) -> None:
    source = tmp_path / "MusicChatProbe.swift"
    source.write_text(probe_source(), encoding="utf-8")
    binary = tmp_path / "music-chat-probe"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-wmo",
            "-Onone",
            "-parse-as-library",
            "-swift-version",
            "6",
            "-target",
            f"{platform.machine()}-apple-macosx15.0",
            *(str(ROOT / "apple/Shared" / f"{name}.swift") for name in SHARED),
            *(str(ROOT / "apple/Widgets" / f"{name}.swift") for name in CARD_WIDGET),
            str(source),
            "-o",
            str(binary),
        ],
        check=True,
        timeout=scaled(300),
    )
    result = subprocess.run(
        [str(binary), str(ARTWORK), str(GOLDENS), "--out", str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=scaled(60),
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS music and chat renders 12" in result.stdout
