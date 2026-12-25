"""A job counts as the background service's only in the child that service started (ADR 0194)."""

import json
import sys
import time

import pytest

from heinzel.modules.system.daemon._children import ProcessSpawner
from heinzel.services.core._service_mark import ServiceMark
from heinzel.testing import process_hang, scaled
from tests._installed_plugins import Site

pytestmark = [pytest.mark.unit, pytest.mark.timeout(scaled(120))]  # each run is a start of hz, about a second

JOBS = """
from heinzel import CurrentUser
from heinzel.kernel.ai._agent_writes import caller_or_none

@module.job(schedule="@daily", name="who")
def who(current: CurrentUser) -> list[str]:
    '''Who runs it.'''
    return [current.context().authentication, str(caller_or_none().kind)]
"""


@pytest.fixture
def site(tmp_path):
    site = Site(tmp_path)
    site.install("own", jobs=JOBS)
    (tmp_path / "state" / "daemon").mkdir(parents=True, mode=0o700)
    return site


def said(site):
    receipt = max(site.home.parent.glob("data/receipts/*.json"), key=lambda path: path.name)  # named by time
    return json.loads(receipt.read_text())["result"]


def test_a_job_the_service_starts_is_the_daemon_s_and_one_typed_by_hand_is_yours(site):
    from datetime import UTC, datetime

    typed = site.python("-m", "heinzel", "system", "daemon", "run-job", "own:who", "--slot", "2026-12-24T10:00:00Z")
    assert typed.returncode == 0, typed.stdout + typed.stderr
    assert said(site) == ["cli", "person"]
    mark = ServiceMark(site.home.parent / "state" / "daemon")
    command = (sys.executable, "-m", "heinzel")
    try:
        child = ProcessSpawner(command=command, environment=site.environment, mark=mark)(
            "own:who", datetime(2026, 12, 25, 10, tzinfo=UTC)
        )
        deadline = time.monotonic() + process_hang()
        while child.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
    finally:
        mark.close()
    assert child.poll() == 0
    assert said(site) == ["daemon", "daemon"]
