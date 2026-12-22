"""Compile and run the local workspace starter's state machine against a fake service, without launching the app."""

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


def test_the_starter_starts_restarts_and_waits_for_the_workspace_with_exact_errors(tmp_path: Path) -> None:
    probe = tmp_path / "workspace-starter"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-swift-version",
            "6",
            "-parse-as-library",
            "apple/App/WorkspaceStarter.swift",
            "apple/tests/WorkspaceStarterTests.swift",
            "-o",
            str(probe),
        ],
        cwd=ROOT,
        check=True,
        timeout=scaled(120),
    )
    result = subprocess.run([str(probe)], check=True, capture_output=True, text=True, timeout=process_hang())
    assert "PASS: the workspace starter" in result.stdout
