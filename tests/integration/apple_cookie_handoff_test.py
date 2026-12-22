"""Compile and run the cookie hand-off probe (bead qb6uo): Python's signed, sealed batch opens with CryptoKit
from a pinned Mac key, once; the Mac end seals only to its pinned phone key."""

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


def test_the_app_opens_and_stores_the_cookies_hz_sealed_for_it(tmp_path: Path) -> None:
    probe = tmp_path / "cookie-handoff"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-swift-version",
            "6",
            "-enable-bare-slash-regex",
            str(ROOT / "apple/Shared/CookieHandoff.swift"),
            str(ROOT / "apple/Shared/CookieHandoffTrust.swift"),
            str(ROOT / "apple/Shared/PushPayload.swift"),
            str(ROOT / "apple/Shared/PushKeyStore.swift"),
            str(ROOT / "apple/Shared/PushContent.swift"),
            str(ROOT / "apple/Shared/DeviceActionSigner.swift"),
            str(ROOT / "apple/Shared/DeviceAction.swift"),
            str(ROOT / "apple/tests/CookieHandoffTests.swift"),
            "-o",
            str(probe),
        ],
        check=True,
        timeout=scaled(60),
    )
    done = subprocess.run(
        [str(probe), str(ROOT / "apple/tests/fixtures/cookie-handoff-sealed.json")],
        check=True,
        capture_output=True,
        text=True,
        timeout=process_hang(),
    )
    assert "cookie handoff probe passed" in done.stdout
