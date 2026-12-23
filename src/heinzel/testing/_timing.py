"""The test levels and their deadlines: no Heinzelmännchen import, so depending on them depends on nothing else."""

import math
import os

__all__ = ["CATEGORIES", "TIMEOUTS", "TIMEOUT_SCALE_VARIABLE", "process_hang", "scaled", "timeout_scale"]

CATEGORIES = ("unit", "integration", "e2e")  # also the order they run in: fastest first, so failures show early
TIMEOUTS = {"unit": 5, "integration": 15, "e2e": 120}  # seconds per test unless a test sets @pytest.mark.timeout
TIMEOUT_SCALE_VARIABLE = "HZ_TEST_TIMEOUT_SCALE"  # CI sets it (about 3) on slow hosted macOS runners; unset means 1


def timeout_scale() -> float:
    """The factor for every wall-clock limit in tests: the variable's value, or 1 when unset, invalid or below 1."""
    try:
        scale = float(os.environ.get(TIMEOUT_SCALE_VARIABLE, "1"))
    except ValueError:
        return 1.0
    return scale if math.isfinite(scale) and scale >= 1 else 1.0


def scaled(seconds: float) -> float:
    """A subprocess or readiness limit multiplied by `timeout_scale()`; use it instead of a bare number of seconds."""
    return seconds * timeout_scale()


def process_hang() -> float:
    """The limit for a process a unit or integration test runs to its end: only a hang reaches it.

    A slow process counts toward the CPU time of its test (`_limits`), so its own limit says nothing about speed and a
    stalled machine never cuts it off. It is shorter than the test's own hang limit, so its output is still shown.
    """
    return scaled(50)
