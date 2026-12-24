"""Foreground daemon cadence shared by jobs and heads, and jobs compiled from data (ADR 0021, 0081).

`heinzel.kernel._jobs` stays the published path: `CompiledJobs`, `JobInactive` and `NothingDue` keep it as their
`__module__`, and a process that holds them there keeps its own classes after a wheel swap.
"""

import sys
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import cast

from heinzel.spec._lets import JobLet

_PUBLISHED_MODULE = "heinzel.kernel._jobs"


def _published[T](contract: type[T]) -> type[T]:
    """Keep a resident class authoritative: a process holding the published path keeps one identity."""
    resident = sys.modules.get(_PUBLISHED_MODULE)
    if resident is not None and contract.__name__ in vars(resident):
        return cast("type[T]", vars(resident)[contract.__name__])
    return contract


def _cadence() -> ContextVar[timedelta | None]:
    """Resolve the historical patch point and any resident loop state."""
    resident = sys.modules.get(_PUBLISHED_MODULE)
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


@_published
@dataclass(frozen=True, kw_only=True, slots=True)
class CompiledJobs:
    """Jobs compiled from data the module reads, rather than declared in code, e.g. workflow contracts (ADR 0021).

    One module provides it, as a service whose factory compiles them (`module.service(CompiledJobs, compile)`): in
    the core, `workflow`, the single compiler of every contract source. The daemon runs them beside the declared
    `JobLet`s as `<providing module>:<job>`, each job acting as a `Requester` of kind `job` of that module, which
    `Kernel.handle_for` serves with read handles only.
    """

    __module__ = "heinzel.kernel._jobs"

    jobs: tuple[JobLet, ...] = ()


@_published
@dataclass(frozen=True, kw_only=True, slots=True)
class JobInactive:
    """A job with no configured work: report a skipped tick without persisting a receipt (ADR 0081)."""

    __module__ = "heinzel.kernel._jobs"

    reason: str


@_published
@dataclass(frozen=True, kw_only=True, slots=True)
class NothingDue:
    """A job's answer with the word that nothing is due for it for a while, so its next slots need no run (ADR 0169).

    A run costs one to three seconds of computing time, nearly all of it for starting. A job that looks every five
    minutes whether something waits can say so instead: until then its slots go by, unless a file in `unless` changes.
    The background service then only compares times and files, and runs none of the job's code. It asks the job anyway
    after an hour at most, and after a change of the settings or of what is installed, a resume and a wake from sleep.

    Name every file that could make something due earlier: what the service isn't told, the job finds out only then.
    Settings files need no mention. A run without this answer, as before, is followed by the next at the next slot.
    """

    __module__ = "heinzel.kernel._jobs"

    result: object = None
    """What the job returns otherwise: its receipt's result, or `JobInactive`."""
    until: datetime | None = None
    """When something is due next, with a time zone; None if only a file or a setting can change that."""
    unless: tuple[Path, ...] = ()
    """At most eight files or folders of Heinzelmännchen's own, by full path; one that doesn't exist yet is fine."""
