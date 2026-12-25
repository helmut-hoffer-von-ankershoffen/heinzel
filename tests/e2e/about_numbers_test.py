"""The (i) that says where a card's numbers come from, in Chromium and WebKit at three widths, light and dark."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.e2e
REPO = Path(__file__).resolve().parents[2]


# Both engines run on Linux; the hosted Mac's browser lanes are at their share, and nothing here is a Mac's.
@pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")
@pytest.mark.timeout(900)
def test_the_sign_stands_in_one_corner_and_opens_its_lines_everywhere():
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    subprocess.run(
        [*run, "exec", "playwright-core", "install", "chromium", "webkit"],
        cwd=REPO,
        capture_output=True,
        check=True,
        timeout=scaled(600),
    )
    shots = os.environ.get("HZ_SCREENSHOTS")
    result = subprocess.run(
        [*run, "exec", "node", "e2e/about-numbers.mjs", *([f"{shots}/about-numbers"] if shots else [])],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(300),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == [
        {"browser": engine, "width": width, "mode": mode}
        for engine in ("chromium", "webkit")
        for width in ("1600", "900", "390")
        for mode in ("light", "dark")
    ]
