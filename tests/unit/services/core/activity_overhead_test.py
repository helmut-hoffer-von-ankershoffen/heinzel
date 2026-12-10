"""The sampler's own cost stays under the overhead guard's limit of one percent of a core (ADR 0184)."""

import threading
import time
from pathlib import Path

import pytest

from heinzel.services.core._activity import SLOW_PERCENT, sampling

pytestmark = [pytest.mark.unit, pytest.mark.perf]

SECONDS = 3.0
THREADS = 12


def test_sampling_a_busy_process_costs_under_one_percent(tmp_path: Path) -> None:
    stop = threading.Event()

    def busy() -> None:
        while not stop.is_set():
            sum(range(1000))

    workers = [threading.Thread(target=busy)] + [threading.Thread(target=stop.wait) for _ in range(THREADS)]
    for worker in workers:
        worker.start()
    try:
        with sampling("web", tmp_path, enabled=True) as sampler:
            assert sampler is not None
            time.sleep(SECONDS)
            state = sampler.state()
    finally:
        stop.set()
        for worker in workers:
            worker.join()

    assert state.state == "running"
    assert state.interval_ms == 100
    assert 0 < state.overhead_percent < SLOW_PERCENT
