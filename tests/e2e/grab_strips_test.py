"""Cards with several pages follow the mouse in Chromium and WebKit: Core's own and a plugin's (bead sb4wo)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.e2e
REPO = Path(__file__).resolve().parents[2]


@pytest.mark.timeout(900)
def test_a_strip_of_pages_can_be_grabbed_and_pulled():
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    subprocess.run(
        [*run, "exec", "playwright-core", "install", "chromium", "webkit"],
        cwd=REPO,
        capture_output=True,
        check=True,
        timeout=scaled(600),
    )
    result = subprocess.run(
        [*run, "exec", "node", "e2e/grab-strips.mjs"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(180),
    )
    assert result.returncode == 0, result.stderr
    found = json.loads(result.stdout.strip().splitlines()[-1])
    assert found == {"engines": ["chromium", "webkit"], "strips": ["core", "plugin"], "errors": []}
