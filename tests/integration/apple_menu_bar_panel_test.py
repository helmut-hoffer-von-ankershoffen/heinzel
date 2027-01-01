"""The Mac menu bar window's parts: palette contrast, opaque surfaces and image snapshots, from a plain Swift probe.

The probe is a plain binary: no app bundle, no network, nothing shown on screen. It renders into an unordered window
and writes images to a fresh directory it is given.
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="Requires SwiftUI on macOS"),
    pytest.mark.timeout(240),
]
SOURCES = [
    "App/NativePrompt",
    "App/MenuBarQuickEntryModel",
    "App/MenuBarFeatures",
    "App/MenuBarPanelFrame",
    "App/MenuBarPageHealth",
    "App/MenuBarPanel",
    "App/MenuBarContextMenu",
    "App/MenuBarSettings",
    "App/MenuPreferences",
    "tests/MenuBarPageReopen",
    "tests/MenuBarPanelHarness",
]
SNAPSHOTS = [
    "quick-chat",
    "quick-chat-attachment",
    "chat-column-empty",
    "chat-column-typed",
    "window-three-next",
    "window-two",
    "window-one",
    "window-countdown-row",
    "needs-schedule",
    "needs-draft-late",
    "needs-both",
    "needs-failed",
    "needs-more",
    "window-no-heinzels",
    "window-offline",
    "window-offline-with-draft",
    "window-loading",
    "window-nine-heinzels",
    "header-focus",
    "recipient-menu",
    "settings",
    "settings-hidden-highlight",
    "settings-offline",
    "settings-scrolled",
    "settings-short-screen",
    "countdown-row-head",
    "countdown-row-glyph",
    "header-named",
    "header-plain",
    "notice-offline",
    "menu-bar-icon",
    "menu-bar-time-left",
    "page-unavailable",
    "header-attention",
]
LIGHT_ONLY = ["window-sending", "window-sent", "window-failed"]
PASSES = [
    "PASS palette-contrast",
    "PASS page messages",
    "PASS page reopen",
    "PASS page failures named",
    "PASS header-hit-area",
    "PASS opaque-card-light",
    "PASS opaque-card-dark",
    "PASS return-sends",
    "PASS escape-closes",
    "PASS settings sections",
    "PASS settings versions",
    "PASS settings scrolls",
    "PASS menu bar panel harness",
]


def test_text_is_never_smaller_than_eleven_points() -> None:
    source = (ROOT / "apple/App/MenuBarPanel.swift").read_text(encoding="utf-8")
    sizes = [int(size) for size in re.findall(r"\.system\(size: (\d+)", source)]
    assert sizes
    assert min(sizes) >= 11, sorted(set(sizes))


def test_menu_bar_panel_is_readable_and_opaque(tmp_path: Path) -> None:
    binary = tmp_path / "menu-bar-panel"
    sources = [f"apple/{name}.swift" for name in SOURCES]
    subprocess.run(
        ["xcrun", "swiftc", "-wmo", "-Onone", "-parse-as-library", "-swift-version", "6", *sources, "-o", str(binary)],
        cwd=ROOT,
        check=True,
        timeout=scaled(180),
    )
    out = tmp_path / "out"
    result = subprocess.run([str(binary), str(out)], capture_output=True, text=True, check=True, timeout=scaled(60))
    for line in PASSES:
        assert line in result.stdout, result.stdout
    for name in SNAPSHOTS:
        for mode in ("light", "dark"):
            assert (out / f"{name}-{mode}.png").stat().st_size > 0, f"{name}-{mode}"
    for name in LIGHT_ONLY:
        assert (out / f"{name}-light.png").stat().st_size > 0, name
