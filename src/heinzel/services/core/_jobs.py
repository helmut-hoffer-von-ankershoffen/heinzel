"""Foreground daemon cadence shared by jobs and heads (ADR 0021)."""

import sys
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta


def _cadence() -> ContextVar[timedelta | None]:
    """Resolve the historical patch point and any resident loop state."""
    resident = sys.modules.get("heinzel.kernel._jobs")
    return getattr(resident, "_tick_interval", default_tick_interval)


default_tick_interval: ContextVar[timedelta | None] = ContextVar("hz_daemon_tick_interval", default=None)


@contextmanager
def using_tick_interval(interval: timedelta) -> Generator[None]:
    """The foreground head's actual tick cadence, scoped to that loop and its calls.

    Yields:
        Nothing; the previous cadence is restored when the loop exits.
    """
    cadence = _cadence()
    token = cadence.set(interval)
    try:
        yield
    finally:
        cadence.reset(token)


def tick_interval() -> timedelta | None:
    """The foreground loop's actual cadence, or None for an independently supervised tick."""
    return _cadence().get()


using_tick_interval.__module__ = "heinzel.kernel._jobs"
tick_interval.__module__ = "heinzel.kernel._jobs"
_resident = sys.modules.get("heinzel.kernel._jobs")
if _resident is not None:
    default_tick_interval = getattr(_resident, "_tick_interval", default_tick_interval)
    using_tick_interval = getattr(_resident, "using_tick_interval", using_tick_interval)
    tick_interval = getattr(_resident, "tick_interval", tick_interval)
