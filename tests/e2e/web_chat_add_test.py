"""Photos, files, a folder and a connector go with a message (ADR 0214), on a phone, an iPad and a desk; and the box
one writes it in gives the words its whole width."""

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


# Both engines run on Linux; the hosted Mac's browser lanes are at their share, and nothing here is a Mac's.
@pytest.mark.e2e_early
@pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")
@pytest.mark.timeout(900)
def test_what_the_plus_adds_goes_with_the_message_and_stays_in_its_bubble():
    run = [sys.executable, str(REPO / "scripts" / "web_build.py"), "exec"]
    subprocess.run(
        [*run, "playwright-core", "install", "chromium", "webkit"],
        cwd=REPO,
        capture_output=True,
        check=True,
        timeout=scaled(600),
    )
    result = subprocess.run(
        [*run, "node", "e2e/chat-add.mjs"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(420),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == [
        {"browser": "chromium", "width": 390, "mode": "light"},
        {"browser": "chromium", "width": 820, "mode": "dark"},
        {"browser": "chromium", "width": 1280, "mode": "light"},
        {"browser": "webkit", "width": 390, "mode": "dark"},
        {"browser": "webkit", "width": 820, "mode": "light"},
        {"browser": "webkit", "width": 1280, "mode": "dark"},
    ]


@pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")
@pytest.mark.timeout(900)
def test_the_words_have_the_whole_width_of_the_message_box(tmp_path):
    """At 320 to 1280 px, light, dark and Paper, at rest and with all that can stand in the box at once."""
    themes = tmp_path / "themes.json"
    themes.write_text(json.dumps(operate("web", boot(), "system.theme.list").payload), encoding="utf-8")
    run = [sys.executable, str(REPO / "scripts" / "web_build.py"), "exec"]
    subprocess.run(
        [*run, "playwright-core", "install", "chromium", "webkit"],
        cwd=REPO,
        capture_output=True,
        check=True,
        timeout=scaled(600),
    )
    shots = os.environ.get("HZ_SCREENSHOTS")
    result = subprocess.run(
        [*run, "node", "e2e/chat-box.mjs", str(themes), *([f"{shots}/chat-box"] if shots else [])],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(420),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == ["chromium", "webkit"]
