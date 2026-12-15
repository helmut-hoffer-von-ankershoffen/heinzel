"""A plugin view paints while its stylesheet is still loading, then takes its styles (kmc9s); local routes only."""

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
def test_plugin_view_paints_while_its_stylesheet_is_pending_on_desktop_and_phone(tmp_path):
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    subprocess.run(
        [*run, "exec", "playwright-core", "install", "chromium"],
        cwd=REPO,
        capture_output=True,
        check=True,
        timeout=scaled(600),
    )
    shots = Path(os.environ.get("HZ_SCREENSHOTS", tmp_path / "screenshots"))
    result = subprocess.run(
        [*run, "exec", "node", "e2e/plugin-view-style.mjs", str(shots)],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(180),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == [
        {"viewport": viewport, "painted": True} for viewport in ("desktop", "phone")
    ]
