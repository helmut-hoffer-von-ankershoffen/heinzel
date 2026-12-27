"""Every answer and every card in a chat with a Heinzel: each button is pressed once, in Chromium and WebKit."""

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
@pytest.mark.e2e_early
@pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")
@pytest.mark.timeout(900)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_every_button_in_an_answer_and_on_a_card_does_what_it_says(engine):
    run = [sys.executable, str(REPO / "scripts" / "web_build.py"), "exec"]
    subprocess.run(
        [*run, "playwright-core", "install", "chromium", "webkit"],
        cwd=REPO,
        capture_output=True,
        check=True,
        timeout=scaled(600),
    )
    result = subprocess.run(
        [*run, "node", "e2e/chat-cards.mjs", engine],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(600),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1])["states"] > 20
