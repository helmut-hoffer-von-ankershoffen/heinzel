"""Jobs compiled from data rather than declared in code: workflow contracts (ADR 0021)."""

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import timedelta

from heinzel.kernel._lets import JobLet
from heinzel.services.core._jobs import default_tick_interval as _default_tick_interval
from heinzel.services.core._jobs import tick_interval, using_tick_interval

_tick_interval = _default_tick_interval

__all__ = [
    "CompiledJobs",
    "ContextVar",
    "Generator",
    "JobInactive",
    "JobLet",
    "contextmanager",
    "dataclass",
    "tick_interval",
    "timedelta",
    "using_tick_interval",
]


@dataclass(frozen=True, kw_only=True, slots=True)
class CompiledJobs:
    """Jobs compiled from data the module reads, rather than declared in code, e.g. workflow contracts (ADR 0021).

    One module provides it, as a service whose factory compiles them (`module.service(CompiledJobs, compile)`): in
    the core, `workflow`, the single compiler of every contract source. The daemon runs them beside the declared
    `JobLet`s as `<providing module>:<job>`, each job acting as a `Requester` of kind `job` of that module, which
    `Kernel.handle_for` serves with read handles only.
    """

    jobs: tuple[JobLet, ...] = ()


@dataclass(frozen=True, kw_only=True, slots=True)
class JobInactive:
    """A job with no configured work: report a skipped tick without persisting a receipt (ADR 0081)."""

    reason: str
