"""Verify that Apple connection diagnostics and alert delivery use the same permission decision."""

import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="Requires the Apple UserNotifications framework"),
]


def test_workspace_alert_access(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    binary = tmp_path / "workspace-alert-access"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-whole-module-optimization",  # one compiler process: less CPU time than one for each file
            "-parse-as-library",
            "-swift-version",
            "6",
            "apple/App/Endpoint.swift",
            "apple/App/BrowserNetwork.swift",
            "apple/App/WorkspaceNotifications.swift",
            # Notices answer pushes too (ADR 0176): the push registration and the payload it opens.
            "apple/App/PushNotifications.swift",
            "apple/Shared/AttentionClient.swift",
            "apple/Shared/AttentionState.swift",
            "apple/Shared/PushContent.swift",
            "apple/Shared/PushKeyStore.swift",
            "apple/Shared/PushPayload.swift",
            "apple/Shared/DeviceAction.swift",
            "apple/Shared/DeviceActionKey.swift",
            "apple/Shared/DeviceActionSigner.swift",
            "apple/tests/WorkspaceAlertAccessTests.swift",
            "-o",
            str(binary),
        ],
        cwd=root,
        check=True,
        timeout=scaled(90),
    )
    said = subprocess.run([str(binary)], check=True, capture_output=True, text=True, timeout=process_hang()).stdout
    assert "PASS: a page made anew keeps its place" in said
    assert "PASS: only what the page asked for sounds in front" in said
    assert "PASS: a refusal ends the countdown, whoever hears it first" in said
