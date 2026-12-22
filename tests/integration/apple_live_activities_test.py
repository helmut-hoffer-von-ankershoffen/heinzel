"""Compile and run the Live Activity probe (ADR 0182): Python's sealed state opens with CryptoKit; no app launches."""

import base64
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305

from heinzel.testing import process_hang, scaled

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="The probe is compiled with the macOS Swift toolchain"),
    pytest.mark.timeout(75),
]


def _base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def test_the_fixture_is_what_python_seals() -> None:
    """The format of ADR 0182, written down independently of the Swift code the probe checks it with."""
    fixture = json.loads((ROOT / "apple/tests/fixtures/live-sealed.json").read_text(encoding="utf-8"))
    key = hashlib.sha256(fixture["label"].encode()).digest()
    nonce = bytes.fromhex(fixture["nonce"])
    bound = "\0".join(["heinzel-live-v1", fixture["kind"], fixture["scope"], fixture["id"]]).encode()
    plain = json.dumps(fixture["content"], separators=(",", ":")).encode()

    assert fixture["state"] == {
        "e": _base64url(nonce + ChaCha20Poly1305(key).encrypt(nonce, plain, bound)),
        "k": _base64url(hashlib.sha256(b"heinzel-live-hint\0" + key).digest()[:12]),
    }


def test_live_activity_state_opens_only_for_its_activity(tmp_path: Path) -> None:
    probe = tmp_path / "live-activities"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-swift-version",
            "6",
            "-enable-bare-slash-regex",
            str(ROOT / "apple/Shared/LiveActivities.swift"),
            str(ROOT / "apple/Shared/LiveDisplayKey.swift"),
            str(ROOT / "apple/Shared/NativeRoute.swift"),
            str(ROOT / "apple/Shared/PushPayload.swift"),
            str(ROOT / "apple/Shared/AttentionState.swift"),
            str(ROOT / "apple/App/AttentionNotifications.swift"),
            str(ROOT / "apple/tests/LiveActivityTests.swift"),
            "-o",
            str(probe),
        ],
        check=True,
        timeout=scaled(60),
    )
    done = subprocess.run(
        [str(probe), str(ROOT / "apple/tests/fixtures/live-sealed.json")],
        check=True,
        capture_output=True,
        text=True,
        timeout=process_hang(),
    )
    assert "live activity probe passed" in done.stdout
