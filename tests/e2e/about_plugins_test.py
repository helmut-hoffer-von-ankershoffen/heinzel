"""The About dialog's Plugins table: first-party tags line up at the Source column's right edge; local API mocks."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.e2e
REPO = Path(__file__).resolve().parents[2]


@pytest.mark.timeout(600)
def test_about_plugin_tags_line_up_on_desktop_and_phone_in_chromium_and_webkit(tmp_path):
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    subprocess.run(
        [*run, "exec", "playwright-core", "install", "chromium", "webkit"],
        cwd=REPO,
        capture_output=True,
        check=True,
        timeout=scaled(600),
    )
    shots = Path(os.environ.get("HZ_SCREENSHOTS", tmp_path / "screenshots"))
    result = subprocess.run(
        [*run, "exec", "node", "e2e/about-plugins.mjs", str(shots)],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(180),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == [
        {"browser": engine, "viewport": viewport, "tags": 3}
        for engine in ("chromium", "webkit")
        for viewport in ("desktop", "phone")
    ]
