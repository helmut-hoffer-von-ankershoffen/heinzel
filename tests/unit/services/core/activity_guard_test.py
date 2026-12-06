"""The overhead guard slows the sampler twice, then pauses it and says so (ADR 0184)."""

from pathlib import Path

import pytest

from heinzel.services.core._activity import GUARD_SECONDS, RATES, OverheadGuard, Sampler
from heinzel.services.core._activity_clock import EstimatedClock

pytestmark = pytest.mark.unit


def mode(guard: OverheadGuard) -> str:
    """The guard's mode as a plain string, read afresh after each period."""
    return guard.mode


class Run:
    """The guard on a fake clock: `spend(percent)` passes one guard period at that cost."""

    def __init__(self) -> None:
        self.now = 0.0
        self.own = 0.0
        self.guard = OverheadGuard(self.now, self.own)

    def spend(self, percent: float, seconds: float = GUARD_SECONDS) -> None:
        self.now += seconds
        self.own += seconds * percent / 100
        self.guard.observe(self.now, self.own)


def test_cheap_sampling_keeps_the_normal_rate() -> None:
    run = Run()
    for _ in range(5):
        run.spend(0.3)

    assert (mode(run.guard), run.guard.interval) == ("running", RATES[0])
    assert run.guard.percent == pytest.approx(0.3)


def test_above_one_percent_halves_the_rate_twice() -> None:
    run = Run()
    run.spend(1.5)
    assert (mode(run.guard), run.guard.interval) == ("slowed", 0.2)
    run.spend(1.5)
    assert (mode(run.guard), run.guard.interval) == ("slowed", 0.5)
    run.spend(1.5)  # above one but not two percent at the slowest rate: it stays there
    assert (mode(run.guard), run.guard.interval) == ("slowed", 0.5)


def test_above_two_percent_at_the_slowest_rate_pauses() -> None:
    run = Run()
    run.spend(3.0)
    run.spend(3.0)
    assert mode(run.guard) == "slowed"
    run.spend(2.5)

    assert mode(run.guard) == "paused"
    run.spend(0.0)
    assert mode(run.guard) == "paused"


def test_a_short_burst_is_judged_only_after_a_whole_period() -> None:
    run = Run()
    run.spend(50.0, seconds=5.0)

    assert mode(run.guard) == "running"
    assert run.guard.percent == pytest.approx(50.0)
    run.spend(0.0, seconds=GUARD_SECONDS - 5.0)
    assert mode(run.guard) == "slowed"  # 2.5 s of CPU in 60 s is above one percent


def test_the_sampler_state_reports_the_guard(tmp_path: Path) -> None:
    sampler = Sampler("daemon", tmp_path, clock=EstimatedClock(), plugins={})
    assert sampler.state().state == "off"  # not started

    sampler._thread = object()  # type: ignore[assignment]
    sampler.guard = OverheadGuard(0.0, 0.0)
    for now in (60.0, 120.0, 180.0):
        sampler.guard.observe(now, now * 0.03)
    state = sampler.state()

    assert (state.state, state.interval_ms, state.precision) == ("paused", 0, "estimated")
    assert state.overhead_percent == pytest.approx(3.0)
