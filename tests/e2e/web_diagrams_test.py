"""Diagrams in a text, drawn as the build makes them and under the page's own policy, in Chromium and WebKit."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.heads import web
from heinzel.heads.web import _updates
from heinzel.testing import scaled

pytestmark = pytest.mark.e2e
REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("web_build", REPO / "scripts" / "web_build.py")
assert spec is not None
assert spec.loader is not None
web_build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(web_build)


@pytest.mark.timeout(600)
def test_the_built_app_stays_within_what_hz_checks_after_an_update():
    static = web_build.ensure_built()
    count = len(list((static / "assets").iterdir()))
    left = _updates.MAX_FILES - count
    assert left >= 10, f"{count} files, {left} slots left after an update: join some (web/vite.config.ts)"
    assert _updates._frontend(static) is not None, "too large, or a name hz refuses"


@pytest.mark.timeout(900)
def test_diagrams_are_drawn_beside_the_page_and_harm_nothing():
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
        [*run, "node", "e2e/diagrams.mjs", web.CSP, *([f"{shots}/diagrams"] if shots else [])],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(600),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == [
        f"{engine}-{size}-{mode}"
        for engine in ("chromium", "webkit")
        for size in ("computer", "phone")
        for mode in ("light", "dark")
    ]
