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
# Chromium alone presses, and that takes as long as everything else it does: a test of its own.
@pytest.mark.parametrize(("engine", "part"), [("chromium", "looks"), ("chromium", "presses"), ("webkit", "looks")])
def test_every_button_in_an_answer_and_on_a_card_does_what_it_says(engine, part):
    run = [sys.executable, str(REPO / "scripts" / "web_build.py"), "exec"]
    subprocess.run(
        [*run, "playwright-core", "install", "chromium", "webkit"],
        cwd=REPO,
        capture_output=True,
        check=True,
        timeout=scaled(600),
    )
    result = subprocess.run(
        [*run, "node", "e2e/chat-cards.mjs", engine, part],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(600),
    )
    assert result.returncode == 0, result.stderr
    seen = json.loads(result.stdout.strip().splitlines()[-1])
    assert seen["states"] > 20
    assert (seen["pressed"] > 80) is (part == "presses")


@pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")
@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_second_card_never_takes_a_press_meant_for_the_first(engine):
    run = [sys.executable, str(REPO / "scripts" / "web_build.py"), "exec"]
    subprocess.run(
        [*run, "playwright-core", "install", engine], cwd=REPO, capture_output=True, check=True, timeout=scaled(600)
    )
    result = subprocess.run(
        [*run, "node", "e2e/cards-second.mjs", engine],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(300),
    )
    assert result.returncode == 0, result.stderr
