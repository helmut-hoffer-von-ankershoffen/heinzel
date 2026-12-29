"""Cards on Today, the left menu and the chat's top row come along with a finger and the mouse (bead uyydq)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled

REPO = Path(__file__).resolve().parents[2]
# The hosted Mac's browser lanes are at their share, and the Linux lanes run both engines.
pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes"),
]


@pytest.mark.e2e_early
@pytest.mark.timeout(900)
def test_what_a_hand_pulls_comes_along_and_goes_or_springs_back():
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    subprocess.run(
        [*run, "exec", "playwright-core", "install", "chromium", "webkit"],
        cwd=REPO,
        capture_output=True,
        check=True,
        timeout=scaled(600),
    )
    shots = [os.environ["HZ_SCREENSHOTS"]] if os.environ.get("HZ_SCREENSHOTS") else []
    result = subprocess.run(
        [*run, "exec", "node", "e2e/cards-follow.mjs", *shots],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(280),
    )
    assert result.returncode == 0, result.stderr
    found = json.loads(result.stdout.strip().splitlines()[-1])
    hands = ["390-touch", "390-mouse", "1280-touch", "1280-mouse", "1280-mouse-still"]
    assert found["errors"] == []
    assert sorted(found["walked"]) == sorted(f"{engine}-{hand}" for engine in ("chromium", "webkit") for hand in hands)
