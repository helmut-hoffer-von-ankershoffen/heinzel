"""Compile and run the push payload probe (ADR 0176): Python's sealed fixture opens with CryptoKit; no app launches."""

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


def test_the_apps_open_what_hz_seals(tmp_path: Path) -> None:
    probe = tmp_path / "push-payload"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-swift-version",
            "6",
            "-enable-bare-slash-regex",
            str(ROOT / "apple/Shared/PushPayload.swift"),
            str(ROOT / "apple/Shared/PushKeyStore.swift"),
            str(ROOT / "apple/Shared/PushContent.swift"),
            str(ROOT / "apple/Shared/DeviceActionSigner.swift"),
            str(ROOT / "apple/Shared/DeviceAction.swift"),
            str(ROOT / "apple/tests/PushPayloadTests.swift"),
            "-o",
            str(probe),
        ],
        check=True,
        timeout=scaled(60),
    )
    done = subprocess.run(
        [str(probe), str(ROOT / "apple/tests/fixtures/push-sealed.json")],
        check=True,
        capture_output=True,
        text=True,
        timeout=process_hang(),
    )
    assert "push payload probe passed" in done.stdout
