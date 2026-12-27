"""The parts of a Heinzel's page (ADR 0244) in the frame they run in, in Chromium and WebKit, phone and desk."""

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
def test_every_part_of_a_page_stands_in_every_theme_and_keeps_what_a_person_did():
    run = [sys.executable, str(REPO / "scripts" / "web_build.py"), "exec"]
    subprocess.run(
        [*run, "playwright-core", "install", "chromium", "webkit"],
        cwd=REPO,
        capture_output=True,
        check=True,
        timeout=scaled(600),
    )
    result = subprocess.run(
        [*run, "node", "e2e/made-kit.mjs"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(420),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == [
        {"browser": "chromium", "width": 390},
        {"browser": "chromium", "width": 1280},
        {"browser": "webkit", "width": 390},
        {"browser": "webkit", "width": 1280},
    ]
