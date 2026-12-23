"""An update plan that waits until a time far ahead (the clock was ahead when it was made) ends after a cap."""

from datetime import UTC, datetime, timedelta

import pytest

from heinzel.modules.system.updater._schedule_plan import RETRY_AFTER_FAILURE, Plan, step

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)


def _plan(**fields: object) -> Plan:
    return Plan(core="9.9.9", **fields)  # type: ignore[arg-type]


def test_a_retry_a_year_ahead_ends_after_the_longest_real_wait():
    plan = _plan(window_at=NOW + timedelta(days=365), retry_at=NOW + timedelta(days=365))
    assert step(plan, NOW, busy=False) is False
    assert plan.retry_at == NOW + RETRY_AFTER_FAILURE
    assert plan.window_at == NOW + RETRY_AFTER_FAILURE
    later = NOW + RETRY_AFTER_FAILURE
    assert step(plan, later, busy=False) is False  # the countdown starts
    assert plan.apply_at is not None


def test_a_real_wait_is_left_alone():
    plan = _plan(window_at=NOW + timedelta(hours=5), retry_at=NOW + timedelta(hours=5))
    step(plan, NOW, busy=False)
    assert plan.retry_at == NOW + timedelta(hours=5)
    assert plan.window_at == NOW + timedelta(hours=5)


def test_postponing_a_few_times_is_a_real_wait():
    plan = _plan(window_at=NOW + timedelta(hours=20))
    step(plan, NOW, busy=False)
    assert plan.window_at == NOW + timedelta(hours=20)
