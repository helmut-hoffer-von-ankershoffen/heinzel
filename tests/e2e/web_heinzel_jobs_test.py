"""A Heinzel gets a job on its page, runs it and is read (ADR 0194), in Chromium and WebKit, phone and desk."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from heinzel.testing import scaled
from tests.e2e._driver import run_driver

pytestmark = pytest.mark.e2e
REPO = Path(__file__).resolve().parents[2]


# Both engines run on Linux; the hosted Mac's browser lanes are at their share, and nothing here is a Mac's.
@pytest.mark.e2e_early
@pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")
@pytest.mark.timeout(900)
def test_a_heinzel_gets_a_job_runs_it_and_shows_what_it_saw():
    run = [sys.executable, str(REPO / "scripts" / "web_build.py"), "exec"]
    subprocess.run(
        [*run, "playwright-core", "install", "chromium", "webkit"],
        cwd=REPO,
        capture_output=True,
        check=True,
        timeout=scaled(600),
    )
    result = run_driver([*run, "node", "e2e/heinzel-jobs.mjs"], cwd=REPO, limit=scaled(420))
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == [
        {"browser": "chromium", "width": 390, "mode": "light"},
        {"browser": "chromium", "width": 1280, "mode": "dark"},
        {"browser": "webkit", "width": 390, "mode": "dark"},
        {"browser": "webkit", "width": 1280, "mode": "light"},
    ]


def test_a_journey_that_is_cut_off_says_where_it_stood_and_leaves_nothing_running(tmp_path):
    """The steps it wrote are in the failure, and what it started has ended with it."""
    child = "import time; time.sleep(600)"
    journey = (
        "import subprocess, sys, time\n"
        f"child = subprocess.Popen([sys.executable, '-c', {child!r}])\n"
        "print(f'{child.pid} webkit 390: opens', file=sys.stderr, flush=True)\n"
        "time.sleep(600)\n"
    )
    with pytest.raises(pytest.fail.Exception, match="webkit 390: opens") as cut:
        run_driver([sys.executable, "-c", journey], cwd=tmp_path, limit=scaled(5))
    started = int(str(cut.value).split(" webkit 390")[0].split()[-1])
    until = time.monotonic() + scaled(10)
    while _runs(started):  # gone as soon as the system has taken note of its end
        assert time.monotonic() < until, "what the journey started runs on"
        time.sleep(scaled(0.05))


def _runs(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True
