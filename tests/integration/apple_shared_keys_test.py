"""Compile and run the Mac app's shared AI key (ADR 0212) on made-up Macs, one made-up cloud and made-up keys.

No real keychain is opened and no hz is started: the probe takes `apple/App/SharedKeys.swift` with stand-ins for iCloud
Keychain, the login keychain and hz.
"""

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
    pytest.mark.timeout(120),
]


def test_a_shared_key_reaches_each_mac_by_a_press_and_leaves_each_when_taken_back(tmp_path: Path) -> None:
    built = tmp_path / "shared-keys"
    sources = [str(ROOT / "apple" / name) for name in ("App/SharedKeys.swift", "tests/SharedKeysTests.swift")]
    subprocess.run(
        ["xcrun", "swiftc", "-parse-as-library", "-swift-version", "6", "-warnings-as-errors", *sources, "-o", built],
        check=True,
        timeout=scaled(100),
    )
    done = subprocess.run([str(built)], capture_output=True, text=True, check=False, timeout=process_hang())
    assert (done.returncode, done.stdout) == (0, "ok\n"), done.stderr
