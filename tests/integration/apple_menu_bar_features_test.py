"""The menu bar's registry, section merge, needs block and right-click menu model, from a plain Swift probe."""

import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="Requires Swift on macOS"),
    pytest.mark.timeout(240),
]
ROOT = Path(__file__).resolve().parents[2]
PASSES = [
    "PASS registry",
    "PASS sections",
    "PASS needs",
    "PASS menus",
    "PASS recovery truth table",
    "PASS menu bar features",
]


def test_registry_and_menu_model(tmp_path: Path) -> None:
    binary = tmp_path / "menu-bar-features"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-parse-as-library",
            "-swift-version",
            "6",
            "apple/App/MenuBarFeatures.swift",
            "apple/tests/MenuBarFeaturesTests.swift",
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


def test_quick_chat_shortcut_preferences(tmp_path: Path) -> None:
    binary = tmp_path / "quick-chat-shortcut"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-parse-as-library",
            "-swift-version",
            "6",
            "apple/App/MenuPreferences.swift",
            "apple/tests/MenuPreferencesTests.swift",
            "-o",
            str(binary),
        ],
        cwd=ROOT,
        check=True,
        timeout=scaled(120),
    )
    result = subprocess.run([str(binary)], capture_output=True, text=True, check=True, timeout=process_hang())
    assert "PASS conflict-invalid-choice-shutdown" in result.stdout
