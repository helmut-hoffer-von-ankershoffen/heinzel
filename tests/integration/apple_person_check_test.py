"""The Mac app's own program asks macOS for the person when hz starts it so (ADR 0199). No window is opened here."""

import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "darwin", reason="LocalAuthentication is macOS's"),
]


def test_the_program_reads_what_it_was_started_for_and_prints_macos_s_answer(tmp_path: Path) -> None:
    binary = tmp_path / "person-check"
    sources = ["apple/App/PersonCheck.swift", "apple/tests/PersonCheckTests.swift"]
    words = ["xcrun", "swiftc", "-parse-as-library", "-swift-version", "6", *sources, "-o", str(binary)]
    subprocess.run(words, cwd=ROOT, check=True, timeout=scaled(90))
    done = subprocess.run([str(binary)], capture_output=True, text=True, check=False, timeout=process_hang())
    assert (done.returncode, done.stdout.split()) == (0, ["ready", "-1004"]), done.stderr
