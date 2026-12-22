"""Compile and run the Send to Heinzel probe (ADR 0183): manifest, outbox and Mac payloads; no app launches."""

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
    pytest.mark.timeout(75),
]


def test_the_share_extension_and_app_agree(tmp_path: Path) -> None:
    probe = tmp_path / "share-outbox"
    sources = (
        "Shared/ShareOutbox.swift",
        "Shared/PushPayload.swift",
        "Shared/DeviceActionSigner.swift",
        "Shared/DeviceAction.swift",
        "App/MacSharePayload.swift",
        "tests/ShareOutboxTests.swift",
    )
    subprocess.run(
        ["xcrun", "swiftc", "-swift-version", "6", "-enable-bare-slash-regex"]
        + [str(ROOT / "apple" / source) for source in sources]
        + ["-o", str(probe)],
        check=True,
        timeout=scaled(60),
    )
    done = subprocess.run(
        [str(probe), str(tmp_path / "outbox")], check=True, capture_output=True, text=True, timeout=process_hang()
    )
    assert "share outbox probe passed" in done.stdout
