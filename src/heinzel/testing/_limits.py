"""How a unit or integration test's time is judged: by the CPU time it used, not by the clock on the wall.

A stalled machine adds wall time to whichever test runs at that moment, so a wall-clock limit of 5 s turned tests of
0.06 s red. Each unit test has a budget (`TIMEOUTS["unit"]`, or its own `@pytest.mark.timeout`), and three rules:

- It fails when it used more CPU time than its budget, its own process and the children it waited for together.
- When only its wall time is over the budget, it waited or the machine stalled. It runs once more, with every fixture
  set up anew: over the budget again and it fails. Otherwise it passes, and the summary names it. The same holds for
  CPU time that a thread or child from before the test may have used. On a person's machine that is busy (`BUSY`) the
  second time proves no wait either: the test is named, and CI, where the machine is its own, refuses it.
- pytest-timeout ends a hang, with the stacks, at the budget or `UNIT_HANG` seconds, whichever is longer.

An integration test has the same rules with one difference (`PARALLEL`): it may start processes that work side by side,
so CPU time over its budget counts only when its wall time is over it as well. A limit on such a process is there for
a hang alone (`_timing.process_hang`).

A test that stays under its budget but above `CLOSE` of it is named in the summary: it may fail on a slower machine.
In a project that sets `hz_cheap_tests` it fails above `REFUSED` when the test itself is new or changed, on a person's
own machine (`_must_be_cheap`).

Like `_timing`, this module imports nothing of Heinzelmännchen.
"""

import os
import subprocess
import sys
import threading
from collections.abc import Generator
from dataclasses import dataclass, field
from pathlib import Path

# Bound here: a test that patches the time module must not change its own measurement.
from time import perf_counter, process_time, thread_time
from typing import TYPE_CHECKING

import pytest
from _pytest.runner import runtestprotocol  # what pytest-rerunfailures uses to run a test again

from heinzel.testing._definition import definition

if TYPE_CHECKING:
    from _pytest.terminal import TerminalReporter

__all__ = [
    "BUDGET",
    "BUSY",
    "CLOSE",
    "PARALLEL",
    "REFUSED",
    "UNIT_HANG",
    "pytest_addoption",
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

CLOSE = 0.3
"""The share of its budget above which a test may fail elsewhere. GitHub's Linux takes 1.6 to 3.2 times the CPU time of
the Mac a test is written on: two tests at 33 and 38 percent there were over the limit on GitHub (22 December 2026)."""

REFUSED = 0.4
"""The share of its budget a new or changed test may use where it is written. A busy Mac takes half as much CPU time
again for the same test, so this is about `CLOSE` there."""

BUSY = 1.5
"""Runnable processes per CPU above which a machine is busy. At a load of 45 on 18 CPUs a `make -n` that needs 0.2 s of
CPU time took 9 s (22 December 2026)."""

NEAR = "close_to_its_limit"
"""The report property (also in the JUnit file) of a test that used more than `CLOSE` of its budget."""

CHEAP = "hz_cheap_tests"
"""The pytest setting that refuses a new or changed test above `REFUSED` of its budget."""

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


def pytest_addoption(parser: pytest.Parser) -> None:
    """Let a project refuse tests that come close to their limit."""
    parser.addini(
        CHEAP, f"Refuse a new or changed test above {REFUSED:.0%} of its CPU limit.", type="bool", default=False
    )


def _hosted() -> bool:
    """Whether this is a CI runner, whose own speed is what the limit has to hold against."""
    return bool(os.environ.get("CI"))


def _here(share: float) -> float:
    """`share` as measured on a Mac; twice that on a runner or a person's Linux: nothing much slower comes after it."""
    return 2 * share if _hosted() or sys.platform == "linux" else share


def _busy() -> str:
    """How busy a person's machine is when a wait can't be told from it; empty on a runner and on a calm machine."""
    if _hosted() or not hasattr(os, "getloadavg"):
        return ""
    load, cpus = os.getloadavg()[0], os.cpu_count() or 1
    return f"load {load:.0f} on {cpus} CPUs" if load > BUSY * cpus else ""


def _git(folder: Path, *arguments: str) -> str | None:
    """What git says in `folder`, also when it found nothing (1); None when it can't answer."""
    try:
        done = subprocess.run(  # noqa: S603 - fixed arguments
            ["git", *arguments],  # noqa: S607 - whichever git the person uses
            cwd=folder,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode in (0, 1) else None


def _new_or_changed(root: Path, path: Path, function: str, owner: str | None = None) -> bool:
    """Whether the merge base with `origin/main` has no test like this one in any file; False if that is unknown.

    A comment beside the test, an edit elsewhere in its file and a move to another file leave it as it was.
    """
    name = owner or function
    now = definition(path.read_text(encoding="utf-8"), name)
    base = _git(root, "merge-base", "HEAD", "origin/main")
    if not now or not base:
        return False
    files = _git(root, "grep", "-l", "--full-name", "--fixed-strings", f"def {function}(", base.strip(), "--", "*.py")
    if files is None:
        return False
    before = [_git(root, "show", file) for file in files.splitlines()]
    return all(text is not None and definition(text, name) != now for text in before)


def _must_be_cheap(item: pytest.Item) -> bool:
    """Whether a test close to its limit fails: where the project asks for it, and the test is new or changed.

    Only on a person's own machine, where it is still being written, and never under coverage, which costs time itself.
    """
    coverage = sys.modules.get("coverage")
    if not item.config.getini(CHEAP) or _hosted() or (coverage and coverage.Coverage.current()):
        return False
    if (function := getattr(item, "originalname", None)) is None:
        return False  # no test function
    owner = getattr(item, "cls", None)
    return _new_or_changed(item.config.rootpath, item.path, function, owner and owner.__name__)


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
        elif (counted := _counted(item, run.clock.wall, used)) > _here(CLOSE) * budget:
            _warn(item, run, report, counted)
    return report


def _counted(item: pytest.Item, wall: float, cpu: float) -> float:
    """The CPU time that proves a test too slow; with processes side by side never more than it took."""
    return min(wall, cpu) if item.stash.get(PARALLEL, False) else cpu


def _over(item: pytest.Item, wall: float, cpu: float) -> float:
    """What may be over the budget without a fault of the test, so that a repeat has to tell."""
    return wall if item.stash.get(PARALLEL, False) else max(wall, cpu)


@dataclass(frozen=True, slots=True)
class _Second:
    """What the repeat of a test used, and its reports."""

    said: str
    wall: float
    cpu: float
    reports: list[pytest.TestReport]


def _again(item: pytest.Item, run: _Run) -> _Second | None:
    """Run the test once more, with every fixture set up anew and a full hang limit; None for a kind that can't."""
    # pytest sets fixtures up only for a fresh request, and makes one itself only once the first run has returned.
    fresh_request = getattr(item, "_initrequest", None)
    if fresh_request is None:
        return None
    fresh_request()
    settings = item.stash.get(_TIMER, None)
    if settings is not None and not getattr(settings, "func_only", False):  # else the repeat's call sets its own
        item.config.hook.pytest_timeout_cancel_timer(item=item)
        item.config.hook.pytest_timeout_set_timer(item=item, settings=settings)
    clock = _Clock()
    reports = runtestprotocol(item, log=False, nextitem=run.nextitem)
    return _Second(str(clock), clock.wall, clock.cpu, reports)


def _warn(item: pytest.Item, run: _Run, report: pytest.TestReport, used: float) -> None:
    """Name a test that came close to its budget; a new or changed one fails, when a repeat needs as much."""
    budget = item.stash[BUDGET]
    said = f"{used:.1f} s of CPU time, {used / budget:.0%} of its limit of {budget:g} s"
    most = _here(REFUSED) * budget
    if used > most and _must_be_cheap(item) and (second := _again(item, run)) is not None:
        needed = _counted(item, second.wall, second.cpu)
        if needed > most:
            _fail(
                report,
                f"Too close to its limit: {said}, and {needed:.1f} s when repeated. GitHub's Linux takes up to three "
                f"times as long, so a test that origin/main does not have like this may use {_here(REFUSED):.0%}. "
                "Let it do less for the same proof. If the change is not yours, fetch origin/main first.",
            )
            return
    report.user_properties.append((NEAR, said))


def _repeat(item: pytest.Item, run: _Run, report: pytest.TestReport) -> None:
    """Run a test that may have been over its budget through no fault of its own once more; over it again, it fails.

    Only the time of the repeat counts: the test passed, so a quick failure of the repeat is named in the summary. One
    that the hang limit cut off is never quick: the timer starts anew, and it is no shorter than the budget.
    """
    budget = item.stash[BUDGET]
    first = str(run.clock)
    if (again := _again(item, run)) is None:
        _fail(report, f"Over the limit of {budget:g} s: {first}; this kind of test can't be repeated to tell a stall")
        return
    over, by_itself = _over(item, again.wall, again.cpu) > budget, again.cpu > budget
    busy = _busy() if over and not by_itself else ""
    if over and not busy:
        kind = "Too slow" if by_itself else "Waits too long"
        _fail(report, f"{kind}: {first}, and {again.said} when repeated; the limit is {budget:g} s")
        return
    error = _error(again.reports)
    outcome = f"failed when repeated: {error}" if error else f"{again.wall:.1f} s when repeated"
    if busy:
        outcome += f"; the machine is too busy to tell ({busy}), CI will"
    report.user_properties.append((WAITED, f"{first}, {outcome}"))


def _error(reports: list[pytest.TestReport]) -> str:
    """The last line of the first failure among `reports`; empty when there is none."""
    failed = next((report for report in reports if report.failed), None)
    return "" if failed is None else (failed.longreprtext.strip().splitlines() or ["no message"])[-1]


def _fail(report: pytest.TestReport, message: str) -> None:
    report.outcome = "failed"
    report.longrepr = message


def pytest_terminal_summary(terminalreporter: "TerminalReporter") -> None:
    """Name the tests that were over their budget once and passed, and those close to it, so that none goes unseen."""
    titles = {
        WAITED: "over the time limit once, not when repeated (a stalled or busy machine, or a leftover)",
        NEAR: f"above {_here(CLOSE):.0%} of their CPU limit: they may fail on a slower machine",
    }
    lines: dict[str, list[str]] = {title: [] for title in titles}
    for reports in terminalreporter.stats.values():
        for report in reports:
            if isinstance(report, pytest.TestReport) and report.when == "teardown" and report.passed:
                for name, value in report.user_properties:
                    if name in lines:
                        lines[name].append(f"{report.nodeid}: {value}")
    for name, title in titles.items():
        if lines[name]:
            terminalreporter.section(title)
            for line in lines[name]:
                terminalreporter.line(line)
