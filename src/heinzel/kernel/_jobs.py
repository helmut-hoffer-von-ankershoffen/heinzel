"""Jobs compiled from data rather than declared in code: workflow contracts (ADR 0021).

Historical import path of `heinzel.services.core._jobs`: `CompiledJobs`, `JobInactive` and `NothingDue` keep this
module as their `__module__`, and `_tick_interval` here is the cadence patch point the service reads at call time.
"""

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import timedelta

from heinzel.kernel._lets import JobLet
from heinzel.services.core._jobs import CompiledJobs, JobInactive, NothingDue, tick_interval, using_tick_interval
from heinzel.services.core._jobs import default_tick_interval as _default_tick_interval

_tick_interval = _default_tick_interval

__all__ = [
    "CompiledJobs",
    "ContextVar",
    "Generator",
    "JobInactive",
    "JobLet",
    "NothingDue",
    "contextmanager",
    "dataclass",
    "tick_interval",
    "timedelta",
    "using_tick_interval",
]
