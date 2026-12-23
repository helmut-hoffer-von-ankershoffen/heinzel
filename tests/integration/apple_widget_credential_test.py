"""Compile and run the probe of the widgets' credential: its renewal, and what still reads while that has no answer."""

import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="The probe is compiled with the macOS Swift toolchain"),
    pytest.mark.timeout(75),
]
ROOT = Path(__file__).resolve().parents[2]
SOURCES = (
    "apple/Shared/ActivityCatalog.swift",
    "apple/Shared/ActivityWidgetData.swift",
    "apple/Shared/NativeRoute.swift",
    "apple/Shared/WidgetCredentialStore.swift",
    "apple/Shared/WidgetFencedEnrollment.swift",
    "apple/Shared/WidgetViewRotation.swift",
    "apple/tests/WidgetCredentialStoreTests.swift",
)


def test_a_renewal_keeps_the_old_credential_until_the_new_one_is_there(tmp_path: Path) -> None:
    probe = tmp_path / "widget-credentials"
    command = ["xcrun", "swiftc", "-parse-as-library", "-swift-version", "6", *SOURCES, "-o", str(probe)]
    subprocess.run(command, cwd=ROOT, check=True, timeout=scaled(120))
    done = subprocess.run([str(probe)], capture_output=True, text=True, check=False, timeout=process_hang())
    assert done.returncode == 0, done.stderr
    assert "PASS: widget credential fencing and retry" in done.stdout
