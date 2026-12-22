"""Compile and run the Switch Workspace menu's status entries without launching the app."""

import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="The probe is compiled with the macOS Swift toolchain"),
    pytest.mark.timeout(150),
]


def test_menu_entries_say_what_the_workspaces_list_says(tmp_path: Path) -> None:
    probe = tmp_path / "workspace-menu-entry"
    sources = ["Endpoint", "BrowserNetwork", "WorkspaceDirectory", "WorkspaceDirectoryRow"]
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-swift-version",
            "6",
            "-parse-as-library",
            *(f"apple/App/{name}.swift" for name in sources),
            "apple/tests/WorkspaceMenuEntryTests.swift",
            "-o",
            str(probe),
        ],
        cwd=ROOT,
        check=True,
        timeout=scaled(120),
    )
    subprocess.run([str(probe)], check=True, timeout=process_hang())
