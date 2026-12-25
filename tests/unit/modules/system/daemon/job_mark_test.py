"""A job counts as the background service's only in the child that service started (ADR 0194)."""

import json
import signal
import sys
import time
from datetime import UTC, datetime

import pytest

from heinzel.modules.system.daemon._children import ProcessSpawner
from heinzel.services.core._service_mark import ServiceMark
from heinzel.testing import process_hang, scaled
from tests._installed_plugins import Site

pytestmark = [pytest.mark.unit, pytest.mark.timeout(scaled(120))]  # each run is a start of hz, about a second

JOBS = """
import time
from heinzel import CurrentUser
from heinzel.kernel import Progress
from heinzel.kernel.ai._agent_writes import caller_or_none

@module.job(schedule="@daily", name="who")
def who(current: CurrentUser) -> list[str]:
    '''Who runs it.'''
    return [current.context().authentication, str(caller_or_none().kind)]


def wait(ends):
    Path(WAITS).touch()
    while not ends():
        time.sleep(0.02)


@module.job(schedule="@daily", name="listens")
def listens(progress: Progress) -> str:
    '''Close what it began when it is asked to end.'''
    wait(progress.ending())
    return "closed"


@module.job(schedule="@daily", name="deaf")
def deaf() -> str:
    '''Never ask.'''
    wait(lambda: False)
"""


@pytest.fixture
def site(tmp_path):
    site = Site(tmp_path)
    site.install("own", jobs=f"WAITS = {str(tmp_path / 'waits')!r}\n{JOBS}")
    (tmp_path / "state" / "daemon").mkdir(parents=True, mode=0o700)
    return site


@pytest.fixture
def start(site):
    """Start a run as the background service does."""
    mark = ServiceMark(site.home.parent / "state" / "daemon")
    spawner = ProcessSpawner(command=(sys.executable, "-m", "heinzel"), environment=site.environment, mark=mark)
    started = []

    def start(job):
        started.append(spawner(job, datetime(2026, 12, 25, 10, tzinfo=UTC)))
        return started[-1]

    yield start
    for child in started:
        if child.poll() is None:
            child.kill()
    mark.close()


def until(met):
    deadline = time.monotonic() + process_hang()
    while not (found := met()) and time.monotonic() < deadline:
        time.sleep(scaled(0.05))
    return found


def said(site):
    receipts = sorted(site.home.parent.glob("data/receipts/*.json"), key=lambda path: path.name)  # named by time
    return json.loads(receipts[-1].read_text())["result"] if receipts else None


def test_a_job_the_service_starts_is_the_daemon_s_and_one_typed_by_hand_is_yours(site, start):
    typed = site.python("-m", "heinzel", "system", "daemon", "run-job", "own:who", "--slot", "2026-12-24T10:00:00Z")
    assert typed.returncode == 0, typed.stdout + typed.stderr
    assert said(site) == ["cli", "person"]
    child = start("own:who")
    assert until(lambda: child.poll() is not None)
    assert child.poll() == 0
    assert said(site) == ["daemon", "daemon"]


@pytest.mark.parametrize(("job", "result"), [("own:listens", "closed"), ("own:deaf", None)])
def test_a_run_that_listens_closes_what_it_began_and_every_other_one_ends_at_once(site, start, job, result):
    child = start(job)
    assert until((site.home.parent / "waits").exists)
    child.terminate()
    assert until(lambda: child.poll() is not None)
    assert child.poll() == -signal.SIGTERM
    assert said(site) == result
