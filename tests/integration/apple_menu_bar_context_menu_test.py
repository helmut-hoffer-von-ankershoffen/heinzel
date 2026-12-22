"""The native right-click and Dock menus render the registry's rows with the right state, wiring and ids."""

import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="Requires AppKit on macOS"),
    pytest.mark.timeout(240),
]
ROOT = Path(__file__).resolve().parents[2]
SOURCES = ["App/MenuBarFeatures", "App/MenuBarContextMenu", "tests/MenuBarContextMenuTests"]
PASSES = [
    "PASS rendered menu",
    "PASS picked",
    "PASS disabled rows",
    "PASS dock menu",
    "PASS secondary click",
    "PASS menu bar context menu",
]


def test_context_and_dock_menus(tmp_path: Path) -> None:
    binary = tmp_path / "menu-bar-context-menu"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-parse-as-library",
            "-swift-version",
            "6",
            *[f"apple/{n}.swift" for n in SOURCES],
            "-o",
            str(binary),
        ],
        cwd=ROOT,
        check=True,
        timeout=scaled(120),
    )
    result = subprocess.run([str(binary)], capture_output=True, text=True, check=True, timeout=process_hang())
    for line in PASSES:
        assert line in result.stdout, result.stdout
