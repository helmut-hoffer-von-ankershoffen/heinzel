"""How a unit test's time is judged: by the CPU time it used, not by the clock on the wall.

A stalled machine adds wall time to whichever test runs at that moment, so a wall-clock limit of 5 s turned tests of
0.06 s red. Each unit test has a budget (`TIMEOUTS["unit"]`, or its own `@pytest.mark.timeout`), and three rules:

- It fails when it used more CPU time than its budget, its own process and the children it waited for together.
- When only its wall time is over the budget, it waited or the machine stalled. It runs once more, alone in its
  worker: over the budget again means the test itself waits, and it fails. Otherwise it passes, and the summary names
  it.
- pytest-timeout ends a hang, with the stacks, at the budget or `UNIT_HANG` seconds, whichever is longer.

Like `_timing`, this module imports nothing of Heinzelmännchen.
"""

import os
from collections.abc import Iterator
from dataclasses import dataclass
from time import perf_counter  # bound here: a test that patches the time module must not change its own measurement
from typing import TYPE_CHECKING

import pytest
from _pytest.runner import runtestprotocol  # what pytest-rerunfailures uses to run a test again

if TYPE_CHECKING:
    from _pytest.terminal import TerminalReporter

__all__ = ["BUDGET", "UNIT_HANG", "pytest_runtest_makereport", "pytest_runtest_protocol", "pytest_terminal_summary"]

UNIT_HANG = 60
"""Seconds of wall time after which a unit test counts as hanging (before `scaled`)."""

BUDGET = pytest.StashKey[float]()
"""The seconds of CPU time a test may use, already scaled; a test without it is not judged here."""

WAITED = "waited"
"""The report property (also in the JUnit file) of a test that was over its budget by wall time only."""

_times = os.times


def _cpu_seconds() -> float:
    """CPU time so far of this process (every thread) and of the children it has waited for."""
    return sum(_times()[:4])


@dataclass(slots=True)
class _Run:
    """One run of a test: when it began, and the test after it (its teardown keeps what that one shares)."""

    nextitem: pytest.Item | None
    wall_start: float
    cpu_start: float
    judged: bool = False

    @property
    def wall(self) -> float:
        return perf_counter() - self.wall_start

    @property
    def cpu(self) -> float:
        return _cpu_seconds() - self.cpu_start


_RUN = pytest.StashKey[_Run]()


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item, nextitem: pytest.Item | None) -> Iterator[None]:
    """Start measuring before the first fixture."""
    if BUDGET in item.stash:
        item.stash[_RUN] = _Run(nextitem, perf_counter(), _cpu_seconds())
    return (yield)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(item: pytest.Item) -> Iterator[None]:
    """Judge a passing test after its call (CPU time) and after its teardown (CPU time, then wall time)."""
    report: pytest.TestReport = yield  # type: ignore[assignment]
    run = item.stash.get(_RUN, None)
    if run is None or run.judged:
        return report  # type: ignore[return-value]
    if not report.passed:
        run.judged = True  # failed or skipped already
        return report  # type: ignore[return-value]
    if report.when == "setup":
        return report  # type: ignore[return-value]
    budget = item.stash[BUDGET]
    if (cpu := run.cpu) > budget:
        run.judged = True
        _fail(report, f"Too slow: {cpu:.1f} s of CPU time, over the limit of {budget:g} s (wall time {run.wall:.1f} s)")
    elif report.when == "teardown":
        run.judged = True  # before the repeat, whose reports come through here too
        if (wall := run.wall) > budget:
            _repeat(item, run.nextitem, report, f"{wall:.1f} s of wall time with {cpu:.1f} s of CPU time")
    return report  # type: ignore[return-value]


def _repeat(item: pytest.Item, nextitem: pytest.Item | None, report: pytest.TestReport, first: str) -> None:
    """Run a test that was over its budget by wall time once more, and fail it when it is again.

    Only the time of the repeat counts: the test passed, so a failure of the repeat is named in the summary.
    """
    budget = item.stash[BUDGET]
    start = perf_counter()
    again = runtestprotocol(item, log=False, nextitem=nextitem)
    wall = perf_counter() - start
    if wall > budget:
        _fail(report, f"Waits too long: {first}, and {wall:.1f} s when repeated; the limit is {budget:g} s")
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
    """Name the tests that waited past their budget once and passed, so that none goes unseen."""
    waited = [
        f"{report.nodeid}: {value}"
        for reports in terminalreporter.stats.values()
        for report in reports
        if isinstance(report, pytest.TestReport) and report.when == "teardown" and report.passed
        for name, value in report.user_properties
        if name == WAITED
    ]
    if waited:
        terminalreporter.section("over the time limit once, by wall time only (a stalled machine, or a wait)")
        for line in waited:
            terminalreporter.line(line)
