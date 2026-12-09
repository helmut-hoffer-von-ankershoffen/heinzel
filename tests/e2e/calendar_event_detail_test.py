"""A calendar event's details: a click or Enter opens them, Escape closes them back to the row; local API mocks."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.e2e
REPO = Path(__file__).resolve().parents[2]


@pytest.mark.timeout(900)
def test_event_details_open_from_the_sidebar_and_the_menu_bar_page_in_chromium_and_webkit(tmp_path):
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    subprocess.run(
        [*run, "exec", "playwright-core", "install", "chromium", "webkit"],
        cwd=REPO,
        capture_output=True,
        check=True,
        timeout=scaled(600),
    )
    shots = Path(os.environ.get("HZ_SCREENSHOTS", tmp_path / "screenshots")) / "calendar-event-detail"
    result = subprocess.run(
        [*run, "exec", "node", "e2e/calendar-event-detail.mjs", str(shots)],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(300),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == {"runs": 8, "failures": []}
