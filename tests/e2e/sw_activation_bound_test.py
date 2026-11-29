"""A new service worker whose old-cache cleanup never answers does not stall navigations (ADR 0046)."""

import contextlib
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]
BROWSER_CACHE = Path.home() / ("Library/Caches/ms-playwright" if sys.platform == "darwin" else ".cache/ms-playwright")


@pytest.mark.timeout(180)
def test_a_hanging_cleanup_during_an_update_does_not_stall_navigations(tmp_path):
    """WebKit and Chromium answer a navigation while the new build's worker can't list its caches."""
    home = tmp_path / "home"
    home.mkdir()
    env = os.environ.copy()
    env.update(HOME=str(home), PLAYWRIGHT_BROWSERS_PATH=str(BROWSER_CACHE))
    # Its own session, so a timeout stops the whole group: pnpm, node and the browsers node started.
    driver = subprocess.Popen(
        [sys.executable, str(ROOT / "scripts/web_build.py"), "exec", "node", "e2e/sw-activation-bound.mjs"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        stdout, stderr = driver.communicate(timeout=scaled(150))
    except subprocess.TimeoutExpired:
        _stop_group(driver)
        stdout, stderr = driver.communicate()
        pytest.fail(f"the driver did not end in 150 s:\n{stdout}\n{stderr}")
    assert driver.returncode == 0, stdout + "\n" + stderr


def _stop_group(driver: subprocess.Popen[str]) -> None:
    """SIGTERM first (Playwright closes the browsers it launched on it), then SIGKILL to whatever is left."""
    try:
        os.killpg(driver.pid, signal.SIGTERM)
    except ProcessLookupError:  # the group ended between the timeout and the stop
        return
    with contextlib.suppress(subprocess.TimeoutExpired):
        driver.wait(scaled(10))
    with contextlib.suppress(ProcessLookupError):  # the whole group already ended
        os.killpg(driver.pid, signal.SIGKILL)


def test_stopping_a_driver_whose_group_already_ended_does_not_fail():
    """A timeout that races the driver's own end must still report the timeout, not a ProcessLookupError."""
    ended = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
    ended.wait(scaled(10))
    _stop_group(ended)
