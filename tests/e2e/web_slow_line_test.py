"""Words sent over a slow line leave the field at once, wait in the talk and reach hz once each, in their order."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.e2e
REPO = Path(__file__).resolve().parents[2]
WALKS = ("twoWindows", "oneWindow", "stopped", "fileAndReload", "somethingNew", "refused")


# Both engines run on Linux; the hosted Mac's browser lanes are at their share, and nothing here is a Mac's.
@pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")
@pytest.mark.timeout(900)
@pytest.mark.parametrize("which", ["webkit-390", "chromium-1280"])
def test_a_message_sent_over_a_slow_line_is_neither_replaced_nor_sent_twice(which):
    run = [sys.executable, str(REPO / "scripts" / "web_build.py"), "exec"]
    subprocess.run(
        [*run, "playwright-core", "install", "chromium", "webkit"],
        cwd=REPO,
        capture_output=True,
        check=True,
        timeout=scaled(600),
    )
    result = subprocess.run(
        [*run, "node", "e2e/slow-line.mjs", which],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(420),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == [
        f"{walk}, {late} ms late, {which}" for late in (0, 300, 1000) for walk in WALKS
    ]
