"""The one bar above a chat, the panel that looks inside it and the connectors in Settings, in Chromium and WebKit."""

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
@pytest.mark.timeout(1500)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_person_looks_inside_a_chat(engine):
    run = [sys.executable, str(REPO / "scripts" / "web_build.py"), "exec"]
    subprocess.run(
        [*run, "playwright-core", "install", "chromium", "webkit"],
        cwd=REPO,
        capture_output=True,
        check=True,
        timeout=scaled(600),
    )
    result = subprocess.run(
        [*run, "node", "e2e/chat-inside.mjs", ",".join(f"{engine}-{width}" for width in (390, 820, 1280))],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(780),
    )
    assert result.returncode == 0, result.stderr
    assert set(json.loads(result.stdout.strip().splitlines()[-1])) == {
        f"{engine} {width} {mode}" for width in (390, 820, 1280) for mode in ("light", "dark")
    }
