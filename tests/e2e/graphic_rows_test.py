"""A graphic widget with compact rows in Chromium and WebKit, desktop and phone, default and Paper, light and dark."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.kernel import boot
from heinzel.testing import scaled
from heinzel.testing.heads import operate

pytestmark = pytest.mark.e2e
REPO = Path(__file__).resolve().parents[2]


@pytest.mark.timeout(900)
def test_graphic_rows_render_on_desktop_and_phone_in_every_theme(tmp_path):
    themes = tmp_path / "themes.json"
    themes.write_text(json.dumps(operate("web", boot(), "system.theme.list").payload), encoding="utf-8")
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
        [*run, "exec", "node", "e2e/graphic-rows.mjs", str(themes), *([f"{shots}/graphic-rows"] if shots else [])],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(300),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == [
        {"browser": engine, "viewport": viewport, "theme": theme, "mode": mode}
        for engine in ("chromium", "webkit")
        for viewport in ("desktop", "phone")
        for theme in ("default", "paper")
        for mode in ("light", "dark")
    ]
