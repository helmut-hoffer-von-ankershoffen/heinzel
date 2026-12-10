"""The test levels and their deadlines: no Heinzelmännchen import, so depending on them depends on nothing else."""

import os

__all__ = ["CATEGORIES", "TIMEOUTS", "TIMEOUT_SCALE_VARIABLE", "scaled", "timeout_scale"]

CATEGORIES = ("unit", "integration", "e2e")  # also the order they run in: fastest first, so failures show early
TIMEOUTS = {"unit": 5, "integration": 15, "e2e": 120}  # seconds per test unless a test sets @pytest.mark.timeout
TIMEOUT_SCALE_VARIABLE = "HZ_TEST_TIMEOUT_SCALE"  # CI sets it (about 3) on slow hosted macOS runners; unset means 1


def timeout_scale() -> float:
    """The factor for every wall-clock limit in tests: the variable's value, or 1 when unset, invalid or below 1."""
    try:
        scale = float(os.environ.get(TIMEOUT_SCALE_VARIABLE, "1"))
    except ValueError:
        return 1.0
    return scale if scale >= 1 and scale == scale and scale != float("inf") else 1.0  # noqa: PLR0124 - NaN check


def scaled(seconds: float) -> float:
    """A subprocess or readiness limit multiplied by `timeout_scale()`; use it instead of a bare number of seconds."""
    return seconds * timeout_scale()
