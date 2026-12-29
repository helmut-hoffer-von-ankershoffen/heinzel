"""The Mac app asks macOS for the place only when it is of use, takes a no, and tells hz a rounded one (ADR 0251)."""

import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="Requires Core Location"),
]
ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.timeout(120)  # A cold Swift compiler.
def test_the_app_asks_macos_seldom_and_never_after_a_no(tmp_path: Path) -> None:
    _run(tmp_path, ["apple/App/WhereIAm.swift", "apple/tests/WhereIAmTests.swift"])


@pytest.mark.timeout(120)  # A cold Swift compiler.
def test_a_crossing_is_told_once_and_the_exact_middle_never(tmp_path: Path) -> None:
    """The places the person named (ADR 0264), with a made-up hz and a made-up system."""
    own = ["apple/App/NamedPlaces.swift", "apple/tests/NamedPlacesTests.swift"]
    _run(tmp_path, ["apple/App/WhereIAm.swift", *own])


def _run(tmp_path: Path, sources: list[str]) -> None:
    binary = tmp_path / "test"
    subprocess.run(
        ["xcrun", "swiftc", "-parse-as-library", "-swift-version", "6", *sources, "-o", str(binary)],
        cwd=ROOT,
        check=True,
        timeout=scaled(90),
    )
    result = subprocess.run([str(binary)], capture_output=True, text=True, check=False, timeout=process_hang())
    assert result.returncode == 0, result.stderr
