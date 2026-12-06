"""The Mac menu bar panel's parts: palette contrast, opaque surfaces and PNG snapshots, from a plain Swift probe.

The probe is a plain binary: no app bundle, no network, nothing shown on screen. It renders into an unordered window
and writes images to a fresh directory it is given.
"""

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
SOURCES = ["App/NativePrompt", "App/MenuBarQuickEntryModel", "App/MenuBarPanel", "tests/MenuBarPanelHarness"]
SNAPSHOTS = [
    "quick-entry-empty",
    "quick-entry-typed",
    "countdown-row-head",
    "countdown-row-glyph",
    "header-named",
    "header-plain",
    "notice-offline",
    "actions",
]
PASSES = ["PASS palette-contrast", "PASS opaque-card-light", "PASS opaque-card-dark", "PASS menu bar panel harness"]


def test_menu_bar_panel_is_readable_and_opaque(tmp_path: Path) -> None:
    binary = tmp_path / "menu-bar-panel"
    sources = [f"apple/{name}.swift" for name in SOURCES]
    subprocess.run(
        ["xcrun", "swiftc", "-parse-as-library", "-swift-version", "6", *sources, "-o", str(binary)],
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
