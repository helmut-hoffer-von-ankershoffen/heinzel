"""The page of a Heinzel in each of its states, and what a press there does, in Chromium and WebKit, phone to desk."""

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
def test_the_page_of_a_heinzel_says_what_it_does_and_changes_at_a_press(engine):
    run = [sys.executable, str(REPO / "scripts" / "web_build.py"), "exec"]
    subprocess.run(
        [*run, "playwright-core", "install", "chromium", "webkit"],
        cwd=REPO,
        capture_output=True,
        check=True,
        timeout=scaled(600),
    )
    result = subprocess.run(
        [*run, "node", "e2e/heinzel-page.mjs", ",".join(f"{engine}-{width}" for width in (390, 820, 1280))],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(420),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == [
        {"browser": engine, "width": width, "mode": mode} for width in (390, 820, 1280) for mode in ("light", "dark")
    ]


@pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")
@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_heinzel_that_changed_is_seen_at_once_at_every_place_and_in_every_window(engine):
    run = [sys.executable, str(REPO / "scripts" / "web_build.py"), "exec"]
    subprocess.run(
        [*run, "playwright-core", "install", engine], cwd=REPO, capture_output=True, check=True, timeout=scaled(600)
    )
    result = subprocess.run(
        [*run, "node", "e2e/shows-itself.mjs", engine],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(300),
    )
    assert result.returncode == 0, result.stderr
    assert list(json.loads(result.stdout.strip().splitlines()[-1])) == [
        "hat",
        "hat-undone",
        "shirt",
        "beard",
        "name",
        "tags",
        "elsewhere",
        "on a phone",
    ]
