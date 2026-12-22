"""The Mac app decodes the server's meeting answer: the shared fixtures, and the words for the status item."""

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
    "PASS decode full",
    "PASS decode old and private",
    "PASS spoken",
    "PASS shared fixtures",
    "PASS meeting cards",
]


def test_every_shared_fixture_decodes_and_speaks(tmp_path: Path) -> None:
    binary = tmp_path / "meeting-cards"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-parse-as-library",
            "-swift-version",
            "6",
            "apple/Shared/MeetingCards.swift",
            "apple/tests/MeetingCardsTests.swift",
            "-o",
            str(binary),
        ],
        cwd=ROOT,
        check=True,
        timeout=scaled(120),
    )
    fixtures = ROOT / "tests/fixtures/meetings"
    result = subprocess.run(
        [str(binary), str(fixtures)], capture_output=True, text=True, check=True, timeout=process_hang()
    )
    for line in PASSES:
        assert line in result.stdout, result.stdout
    assert f"PASS shared fixtures {len(list(fixtures.glob('*.json')))}" in result.stdout
    assert len(list(fixtures.glob("*.json"))) >= 10
