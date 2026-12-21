"""The login probes run once for every caller of one page load (bead lrvz9: the doctor view stayed on Loading)."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from heinzel.modules.system.runner import _claude, _probe
from heinzel.modules.system.runner._claude import auth_status
from heinzel.modules.system.runner._process import Outcome

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def fresh():
    _probe.forget()
    yield
    _probe.forget()


def slow_probe(monkeypatch, seconds: float) -> list[float]:
    """`claude auth status` as the slow CLI of a busy machine; the list holds the start time of each run."""
    starts: list[float] = []
    real = _claude._auth_status

    def slow(executable, execute):
        starts.append(time.monotonic())
        time.sleep(seconds)
        return real(executable, lambda *a, **k: Outcome(stdout='{"loggedIn": true}', stderr="", returncode=0))

    monkeypatch.setattr(_claude, "_auth_status", slow)
    return starts


def test_callers_of_one_page_load_share_a_single_probe(monkeypatch):
    starts = slow_probe(monkeypatch, 0.3)
    # The doctor asks twice (AI access, runner) and each settings section once, all at the same time.
    begun = time.monotonic()
    with ThreadPoolExecutor(max_workers=4) as pool:
        checks = list(pool.map(lambda _: auth_status("/bin/claude")[0], range(4)))
    elapsed = time.monotonic() - begun
    assert len(starts) == 1
    assert {check.detail for check in checks} == {"logged in"}
    assert elapsed < 0.6  # four serial probes would take 1.2 seconds


def test_an_answer_is_reused_until_it_is_stale(monkeypatch):
    starts = slow_probe(monkeypatch, 0)
    clock = [100.0]
    answer = _probe.remembered("k", lambda: starts.append(1) or "a", clock=lambda: clock[0])
    assert _probe.remembered("k", lambda: "b", clock=lambda: clock[0]) == answer == "a"
    clock[0] += _probe.TTL + 1
    assert _probe.remembered("k", lambda: "c", clock=lambda: clock[0]) == "c"


def test_a_test_double_is_never_remembered():
    runs = threading.Event()

    def execute(command, **_):
        runs.set()
        return Outcome(stdout='{"loggedIn": false}', stderr="", returncode=1)

    assert auth_status("/bin/claude", execute)[0].status.name == "DEGRADED"
    runs.clear()
    auth_status("/bin/claude", execute)
    assert runs.is_set()
