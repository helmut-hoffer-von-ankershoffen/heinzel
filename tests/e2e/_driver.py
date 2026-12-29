"""Run a browser journey within its limit; one that is cut off tells what it wrote and leaves nothing running."""

import contextlib
import os
import signal
import subprocess
from pathlib import Path

import pytest

from heinzel.testing import scaled


def run_driver(command: list[str], *, cwd: Path, limit: float) -> subprocess.CompletedProcess[str]:
    """The ended journey, or a failure with everything it wrote until `limit` seconds were over."""
    # Its own session, so a timeout stops the whole group: pnpm, node and the browsers node started.
    driver = subprocess.Popen(
        command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True
    )
    try:
        stdout, stderr = driver.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        stdout, stderr = _stopped(driver)
        pytest.fail(f"the journey did not end in {limit:g} s:\n{stdout}\n{stderr}")
    except BaseException:
        _stopped(driver)
        raise
    return subprocess.CompletedProcess(command, driver.returncode, stdout, stderr)


def _stopped(driver: subprocess.Popen[str]) -> tuple[str, str]:
    """SIGTERM first (Playwright closes the browsers it launched on it), then SIGKILL to whatever still holds a pipe."""
    with contextlib.suppress(ProcessLookupError):  # the group ended between the timeout and the stop
        os.killpg(driver.pid, signal.SIGTERM)
    try:
        return driver.communicate(timeout=scaled(10))
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(driver.pid, signal.SIGKILL)
        return driver.communicate()
