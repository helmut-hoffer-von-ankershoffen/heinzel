"""How a unit or integration test's time is judged: by the CPU time it used, not by the clock on the wall.

A stalled machine adds wall time to whichever test runs at that moment, so a wall-clock limit of 5 s turned tests of
0.06 s red. Each unit test has a budget (`TIMEOUTS["unit"]`, or its own `@pytest.mark.timeout`), and three rules:

- It fails when it used more CPU time than its budget, its own process and the children it waited for together.
- When only its wall time is over the budget, it waited or the machine stalled. It runs once more, with every fixture
  set up anew: over the budget again and it fails. Otherwise it passes, and the summary names it. The same holds for
  CPU time that a thread or child from before the test may have used.
- pytest-timeout ends a hang, with the stacks, at the budget or `UNIT_HANG` seconds, whichever is longer.

An integration test has the same rules with one difference (`PARALLEL`): it may start processes that work side by side,
so CPU time over its budget counts only when its wall time is over it as well. A limit on such a process is there for
a hang alone (`_timing.process_hang`).

Like `_timing`, this module imports nothing of Heinzelmännchen.
"""

import os
import threading
from collections.abc import Generator
from dataclasses import dataclass, field

# Bound here: a test that patches the time module must not change its own measurement.
from time import perf_counter, process_time, thread_time
from typing import TYPE_CHECKING

import pytest
from _pytest.runner import runtestprotocol  # what pytest-rerunfailures uses to run a test again

if TYPE_CHECKING:
    from _pytest.terminal import TerminalReporter

__all__ = [
    "BUDGET",
    "PARALLEL",
    "UNIT_HANG",
    "pytest_runtest_makereport",
    "pytest_runtest_protocol",
    "pytest_terminal_summary",
    "pytest_timeout_set_timer",
]

UNIT_HANG = 60
"""Seconds of wall time after which a unit or integration test counts as hanging (before `scaled`)."""

BUDGET = pytest.StashKey[float]()
"""The seconds of CPU time a test may use, already scaled; a test without it is not judged here."""

PARALLEL = pytest.StashKey[bool]()
"""Whether the test may use more CPU time than wall time: then only wall time puts it over its budget."""

WAITED = "waited"
"""The report property (also in the JUnit file) of a test that was over its budget once and passed."""

_times = os.times
_waitid = getattr(os, "waitid", None)
_THREADS = pytest.StashKey[int]()
_TIMER = pytest.StashKey[object]()


def _children_seconds() -> float:
    """CPU time of the children this process has waited for so far."""
    times = _times()
    return times.children_user + times.children_system


def _has_children() -> bool:
    """Whether this process has a child, running or not waited for; looks without collecting it."""
    if _waitid is None:
        return False
    try:
        _waitid(os.P_ALL, 0, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    except ChildProcessError:
        return False
    return True


@dataclass(slots=True)
class _Clock:
    """What has been used since it was made, on the thread that made it."""

    wall_start: float = field(default_factory=perf_counter)
    process_start: float = field(default_factory=process_time)
    thread_start: float = field(default_factory=thread_time)
    children_start: float = field(default_factory=_children_seconds)

    @property
    def wall(self) -> float:
        return perf_counter() - self.wall_start

    @property
    def cpu(self) -> float:
        return process_time() - self.process_start + _children_seconds() - self.children_start

    def certain_cpu(self, *, threads: bool, children: bool) -> float:
        """The CPU time that is the test's own for certain, when `threads` or `children` from before it exist."""
        own = thread_time() - self.thread_start if threads else process_time() - self.process_start
        return own if children else own + _children_seconds() - self.children_start

    def __str__(self) -> str:
        return f"{self.wall:.1f} s of wall time with {self.cpu:.1f} s of CPU time"


@dataclass(slots=True)
class _Run:
    """The first run of a test."""

    nextitem: pytest.Item | None  # its teardown keeps the fixtures that one shares
    threads: bool  # threads from before the test
    children: bool  # children from before the test
    clock: _Clock = field(default_factory=_Clock)
    judged: bool = False


_RUN = pytest.StashKey[_Run]()


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item, nextitem: pytest.Item | None) -> Generator[None, object, object]:
    """Start measuring before the first fixture."""
    if BUDGET in item.stash:
        usual = item.config.stash.setdefault(_THREADS, threading.active_count())  # as the first test found it
        item.stash[_RUN] = _Run(nextitem, threading.active_count() > usual, _has_children())
    return (yield)


@pytest.hookimpl(optionalhook=True, tryfirst=True)
def pytest_timeout_set_timer(item: pytest.Item, settings: object) -> None:
    """Remember the settings of pytest-timeout's timer for the repeat; its own implementation follows."""
    item.stash[_TIMER] = settings


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(item: pytest.Item) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    """Judge a passing test after its call (CPU time) and after its teardown (CPU time, then wall time)."""
    report = yield
    run = item.stash.get(_RUN, None)
    if run is None or run.judged:
        return report
    if not report.passed:
        run.judged = True  # failed or skipped already
        return report
    if report.when == "setup":
        return report
    budget = item.stash[BUDGET]
    used = run.clock.certain_cpu(threads=run.threads, children=run.children)
    if _counted(item, run.clock.wall, used) > budget:
        run.judged = True
        _fail(report, f"Too slow: {run.clock}; the limit is {budget:g} s of CPU time")
    elif report.when == "teardown":
        run.judged = True  # before the repeat, whose reports come through here too
        if _over(item, run.clock.wall, run.clock.cpu) > budget:
            _repeat(item, run, report)
    return report


def _counted(item: pytest.Item, wall: float, cpu: float) -> float:
    """The CPU time that proves a test too slow; with processes side by side never more than it took."""
    return min(wall, cpu) if item.stash.get(PARALLEL, False) else cpu


def _over(item: pytest.Item, wall: float, cpu: float) -> float:
    """What may be over the budget without a fault of the test, so that a repeat has to tell."""
    return wall if item.stash.get(PARALLEL, False) else max(wall, cpu)


def _repeat(item: pytest.Item, run: _Run, report: pytest.TestReport) -> None:
    """Run a test that may have been over its budget through no fault of its own once more; over it again, it fails.

    Only the time of the repeat counts: the test passed, so a quick failure of the repeat is named in the summary. One
    that the hang limit cut off is never quick: the timer starts anew, and it is no shorter than the budget.
    """
    budget = item.stash[BUDGET]
    first = str(run.clock)
    # pytest sets fixtures up only for a fresh request, and makes one itself only once the first run has returned.
    fresh_request = getattr(item, "_initrequest", None)
    if fresh_request is None:
        _fail(report, f"Over the limit of {budget:g} s: {first}; this kind of test can't be repeated to tell a stall")
        return
    fresh_request()
    settings = item.stash.get(_TIMER, None)
    if settings is not None and not getattr(settings, "func_only", False):  # else the repeat's call sets its own
        item.config.hook.pytest_timeout_cancel_timer(item=item)
        item.config.hook.pytest_timeout_set_timer(item=item, settings=settings)
    clock = _Clock()
    again = runtestprotocol(item, log=False, nextitem=run.nextitem)
    second, wall, cpu = str(clock), clock.wall, clock.cpu
    if _over(item, wall, cpu) > budget:
        kind = "Too slow" if cpu > budget else "Waits too long"
        _fail(report, f"{kind}: {first}, and {second} when repeated; the limit is {budget:g} s")
        return
    outcome = f"failed when repeated: {error}" if (error := _error(again)) else f"{wall:.1f} s when repeated"
    report.user_properties.append((WAITED, f"{first}, {outcome}"))


def _error(reports: list[pytest.TestReport]) -> str:
    """The last line of the first failure among `reports`; empty when there is none."""
    failed = next((report for report in reports if report.failed), None)
    return "" if failed is None else (failed.longreprtext.strip().splitlines() or ["no message"])[-1]


def _fail(report: pytest.TestReport, message: str) -> None:
    report.outcome = "failed"
    report.longrepr = message


def pytest_terminal_summary(terminalreporter: "TerminalReporter") -> None:
    """Name the tests that were over their budget once and passed, so that none goes unseen."""
    waited = [
        f"{report.nodeid}: {value}"
        for reports in terminalreporter.stats.values()
        for report in reports
        if isinstance(report, pytest.TestReport) and report.when == "teardown" and report.passed
        for name, value in report.user_properties
        if name == WAITED
    ]
    if waited:
        terminalreporter.section("over the time limit once, not when repeated (a stalled machine, or a leftover)")
        for line in waited:
            terminalreporter.line(line)
