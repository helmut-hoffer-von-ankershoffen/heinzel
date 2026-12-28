"""What one process of hz writes goes to the other Macs at once, though another process visits them (ADR 0246)."""

import select
import threading

import pytest

from heinzel.modules.heinzel import _between_rounds
from heinzel.modules.heinzel._between_rounds import Rounds
from heinzel.testing import scaled
from tests.unit.modules.heinzel_between_support import Two, two  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

LONG = 30.0
"""Nothing in here waits as long as this: whoever comes earlier was woken."""


@pytest.fixture(
    params=[pytest.param("told", marks=pytest.mark.skipif(not hasattr(select, "kqueue"), reason="no kqueue")), "looks"]
)
def woken(request, monkeypatch) -> None:
    """The system tells hz of a change, or hz looks at the time of the file itself."""
    monkeypatch.setattr(_between_rounds, "LOOKS", LONG)
    monkeypatch.setattr(_between_rounds, "AT_REST", LONG)
    if request.param == "looks":
        monkeypatch.delattr(select, "kqueue", raising=False)


@pytest.mark.usefixtures("woken")
def test_a_nudge_of_another_process_wakes_the_visits_once(two: Two, monkeypatch):  # noqa: F811
    two.connect()
    here = two.larch.between.rounds
    elsewhere = Rounds(two.larch.between.store, here._visits, lambda: None, two.clock)
    elsewhere.nudge()  # so that the file is there
    here._wake.clear()  # connecting nudged this one itself
    looked, over, times = threading.Semaphore(0), threading.Event(), list[int]()

    def once() -> bool:
        times.append(1)
        looked.release()
        return True

    monkeypatch.setattr(here, "once", once)
    visits = threading.Thread(target=here.run, args=(over.is_set,), daemon=True)
    visits.start()
    try:
        assert looked.acquire(timeout=scaled(5))
        for _ in range(3):
            assert not looked.acquire(timeout=scaled(0.5))  # at rest nothing opens the database
            elsewhere.nudge()
            assert looked.acquire(timeout=scaled(5))
        assert len(times) == 4
    finally:
        over.set()
        here.stop()
        visits.join(scaled(5))
        elsewhere.nudge()  # lets the one who listens end
    assert not visits.is_alive()
