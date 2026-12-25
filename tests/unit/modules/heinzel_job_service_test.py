"""Whether jobs start by themselves now: what the background service itself says, wherever it runs (ADR 0194)."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel.kernel import DaemonAttestation, HeinzelError
from heinzel.modules.heinzel._job_operations import _service_runs
from heinzel.modules.system.daemon import DaemonService

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 25, 12, tzinfo=UTC)
SUPERVISOR = {"pid": 1, "since": "2026-12-25T09:00:00+00:00", "version": "1"}


@pytest.mark.parametrize(
    ("ago", "more", "paused", "starts"),
    [
        (timedelta(seconds=30), {}, False, True),  # installed or in a terminal: it is the same heartbeat
        (timedelta(seconds=30), {}, True, False),
        (timedelta(seconds=30), {"stopped_at": "now"}, False, False),
        (timedelta(seconds=30), {"mode": "tick"}, False, False),
        (timedelta(minutes=10), {}, False, False),
    ],
)
def test_a_service_that_is_alive_starts_jobs_wherever_it_runs(ago, more, paused, starts):
    beat = {"mode": "resident", "last_tick": (NOW - ago).isoformat(), "supervisor": SUPERVISOR, "tasks": []} | more
    service = SimpleNamespace(paused=paused, _read_state=lambda _: beat, _clock=lambda: NOW)
    assert DaemonService.serving(service) is starts


@pytest.mark.parametrize(
    ("serving", "status", "runs"),
    [
        (True, {"installed": False}, True),
        (False, {"installed": False}, False),
        (False, {"installed": True, "loaded": True, "paused": False}, True),  # one that says nothing between two looks
        (False, {"installed": True, "loaded": True, "paused": True}, False),
        (False, {"installed": True, "loaded": False}, False),
        (False, HeinzelError("unreadable"), False),
    ],
)
def test_jobs_start_by_themselves_only_with_a_service(serving, status, runs):
    def look():
        if isinstance(status, Exception):
            raise status
        return SimpleNamespace(**status)

    daemon = DaemonAttestation(status=look, serving=lambda: serving)
    kernel = SimpleNamespace(provides=lambda _: True, resolve=lambda _: daemon)
    assert _service_runs(kernel) is runs
    older = SimpleNamespace(status=daemon.status)  # of an hz in memory that knows no `serving`
    assert _service_runs(SimpleNamespace(provides=lambda _: True, resolve=lambda _: older)) is (runs and not serving)
