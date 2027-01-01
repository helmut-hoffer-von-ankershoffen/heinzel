"""Where a long-lived hz process spends its CPU time: labels, the sampler and its overhead guard (ADR 0184).

Label sites set what runs on their thread in a plain dict keyed by thread id: two dict operations, as `Kernel.call` is
hot. A sampler thread wakes about ten times a second, reads each thread's CPU clock and charges the time since its last
look to the thread's label. A thread without one, such as the asyncio loop, is charged to the first `heinzel` or plugin
module on its stack, of which only the module name is kept, or else to the library it runs in. Time no thread explains
is `native/unattributed`; the sampler's own is `diagnostics (this view)`. Without per-thread clocks, the process's CPU
time is shared among the threads that are not waiting, and the result is marked `estimated`.

The web server, the background service's supervisor and an MCP server call `sampling(...)` around their serving;
one-shot command line runs don't, so they are never sampled.
"""

import contextlib
import logging
import os
import sys
import threading
import time
import weakref
from collections.abc import Callable, Generator, Mapping
from datetime import UTC, datetime
from importlib.metadata import entry_points
from pathlib import Path
from types import TracebackType
from typing import Protocol

from heinzel.services.core import _activity_recorder as recorder
from heinzel.services.core._activity_clock import EstimatedClock, LinuxClock, ThreadClock, thread_clock
from heinzel.services.core._activity_ring import Ring
from heinzel.services.core._activity_store import (
    own_peak_rss_mb,
    process_facts,
    read_report,
    remove_snapshot,
    write_snapshot,
)
from heinzel.services.core._logging import log_event
from heinzel.spec._activity import (
    WINDOWS,
    ActivityRecorder,
    ActivityReport,
    BucketKey,
    BucketKind,
    HeadName,
    ProcessActivity,
    ProcessFacts,
    ProcessRole,
    SamplerMode,
    SamplerState,
)

__all__ = [
    "DIAGNOSTICS",
    "NATIVE",
    "RATES",
    "OverheadGuard",
    "Sampler",
    "SamplingRecorder",
    "activity_report",
    "attribute",
    "plugin_packages",
    "running",
    "sampling",
]

_log = logging.getLogger("heinzel.kernel._activity")

DIAGNOSTICS = BucketKey("internal", "diagnostics (this view)")
NATIVE = BucketKey("native", "native/unattributed")
RATES = (0.1, 0.2, 0.5)
"""Seconds between samples: the normal rate, then halved twice by the overhead guard."""
SLOW_PERCENT = 1.0
PAUSE_PERCENT = 2.0
GUARD_SECONDS = 60.0
WRITE_SECONDS = 10.0
_PLUGIN_GROUP = "heinzel.modules"
_WAITING = frozenset({"threading", "selectors", "queue", "socket", "ssl", "subprocess", "concurrent.futures.thread"})
"""Modules whose innermost frame means a thread waits; only the estimated clock needs to guess that."""
_DEPTH = {"kernel": 1, "spec": 1, "ports": 1, "heads": 2, "services": 2, "modules": 3}
"""How many public parts of a `heinzel` module name an area: `hz kernel`, `hz heads.web`, `hz modules.system.daemon`."""

type Label = tuple[BucketKind, str, str | None]


# Labels -----------------------------------------------------------------------------------------------------------


class _Label:
    """Set a thread's label on entry and put back the one before on exit: one dict read, two dict writes."""

    __slots__ = ("_ident", "_label", "_previous", "_store")

    def __init__(self, store: dict[int, Label], label: Label) -> None:
        self._store = store
        self._label: Label = label
        self._previous: Label | None = None
        self._ident = 0

    def __enter__(self) -> None:
        ident = self._ident = threading.get_ident()
        previous = self._previous = self._store.get(ident)
        label = self._label
        # A job's function runs through `Kernel.call`: the job stays the bucket, and learns its plugin.
        if previous is not None and previous[0] == "job" and label[0] == "operation":
            label = (previous[0], previous[1], previous[2] or label[2])
        self._store[ident] = label

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        if self._previous is None:
            self._store.pop(self._ident, None)
        else:
            self._store[self._ident] = self._previous


class _Head:
    __slots__ = ("_head", "_ident", "_previous", "_store")

    def __init__(self, store: dict[int, HeadName], head: HeadName) -> None:
        self._store = store
        self._head: HeadName = head
        self._previous: HeadName | None = None
        self._ident = 0

    def __enter__(self) -> None:
        ident = self._ident = threading.get_ident()
        self._previous = self._store.get(ident)
        self._store[ident] = self._head

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        if self._previous is None:
            self._store.pop(self._ident, None)
        else:
            self._store[self._ident] = self._previous


class SamplingRecorder:
    """The recorder the sampler installs: labels and heads per thread id, credits straight into the ring."""

    def __init__(self, credit: Callable[[BucketKey, float], None]) -> None:
        self.labels: dict[int, Label] = {}
        self.heads: dict[int, HeadName] = {}
        self._credit = credit

    def label(self, kind: BucketKind, name: str, plugin: str | None = None) -> contextlib.AbstractContextManager[None]:
        """Charge the current thread's CPU time to this bucket while the block runs; an inner label wins."""
        return _Label(self.labels, (kind, name, plugin))

    def head(self, name: HeadName) -> contextlib.AbstractContextManager[None]:
        """Charge the current thread's CPU time to this head while the block runs."""
        return _Head(self.heads, name)

    def credit(self, bucket: BucketKey, cpu_seconds: float) -> None:
        """Add CPU time measured elsewhere to `bucket` now."""
        self._credit(bucket, cpu_seconds)


# Attribution ------------------------------------------------------------------------------------------------------


class Frame(Protocol):
    """What attribution reads of a frame: the module it runs in and its caller."""

    @property
    def f_globals(self) -> Mapping[str, object]: ...

    @property
    def f_back(self) -> "Frame | None": ...


def _module(frame: Frame) -> str | None:
    name = frame.f_globals.get("__name__")
    return name if isinstance(name, str) and name else None


def _area(module: str, depth: int) -> str:
    public = [part for part in module.split(".") if not part.startswith("_")]
    return ".".join(public[:depth]) or module.split(".", 1)[0]


def attribute(frame: Frame | None, plugins: Mapping[str, str]) -> BucketKey:
    """The bucket of an unlabelled thread: the first hz or plugin module from the innermost frame out, else a library.

    `plugins` maps a plugin's top-level package to its distribution. Only module names are kept, never more.
    """
    library: str | None = None
    while frame is not None:
        module = _module(frame)
        if module is not None:
            top = module.partition(".")[0]
            if top == "heinzel":
                rest = module.removeprefix("heinzel.")
                return BucketKey("internal", f"hz {_area(rest, _DEPTH.get(rest.partition('.')[0], 1))}")
            if top in plugins:
                return BucketKey("internal", _area(module, 2), plugins[top])
            library = library or top
        frame = frame.f_back
    return BucketKey("library", f"library {library or 'python'}")


def _waiting(frame: Frame | None) -> bool:
    return frame is None or _module(frame) in _WAITING


def plugin_packages() -> dict[str, str]:
    """Each installed plugin's top-level package and its distribution, from the entry points hz discovers."""
    found: dict[str, str] = {}
    with contextlib.suppress(Exception):
        for entry_point in entry_points(group=_PLUGIN_GROUP):
            top = entry_point.value.partition(":")[0].partition(".")[0]
            if top and top != "heinzel":
                found[top] = entry_point.dist.name if entry_point.dist else entry_point.name
    return found


# The overhead guard -----------------------------------------------------------------------------------------------


class OverheadGuard:
    """Keep the sampler's own CPU under one percent of a core: slow down twice, then pause and say so.

    Each period of `GUARD_SECONDS` at one rate is judged on its own; a period above `SLOW_PERCENT` halves the rate
    (or, at the slowest, slows it to the last), and one above `PAUSE_PERCENT` at the slowest rate pauses the sampler.
    """

    def __init__(self, now: float, own_cpu: float) -> None:
        self._level = 0
        self._paused = False
        self._since = (now, own_cpu)
        self.percent = 0.0

    @property
    def interval(self) -> float:
        """Seconds until the next sample."""
        return RATES[self._level]

    @property
    def mode(self) -> SamplerMode:
        """`paused`, `slowed` below the normal rate, or `running`."""
        return "paused" if self._paused else "slowed" if self._level else "running"

    def observe(self, now: float, own_cpu: float) -> None:
        """Account the sampler's own CPU seconds so far, `own_cpu`, at monotonic time `now`."""
        if self._paused:
            return
        started, spent = self._since
        elapsed = now - started
        if elapsed <= 0:
            return
        self.percent = round(max(0.0, own_cpu - spent) / elapsed * 100, 3)
        if elapsed < GUARD_SECONDS:
            return
        slowest = self._level == len(RATES) - 1
        if slowest and self.percent > PAUSE_PERCENT:
            self._paused = True
            log_event(_log, "activity.sampler.paused", level=logging.WARNING, overhead_percent=self.percent)
        elif not slowest and self.percent > SLOW_PERCENT:
            self._level += 1
            log_event(_log, "activity.sampler.slowed", interval_ms=round(self.interval * 1000))
        self._since = (now, own_cpu)


# The sampler ------------------------------------------------------------------------------------------------------


class Sampler:
    """Samples this process's threads into a ring, guards its own cost and writes the snapshot every ten seconds."""

    def __init__(  # noqa: PLR0913 - the seams tests replace, all by keyword
        self,
        role: ProcessRole,
        state_dir: Path,
        *,
        clock: ThreadClock | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        process_time: Callable[[], float] = time.process_time,
        own_time: Callable[[], float] = time.thread_time,
        frames: Callable[[], Mapping[int, Frame]] = sys._current_frames,  # noqa: SLF001  # pyright: ignore[reportPrivateUsage] - the sampler hook
        plugins: Mapping[str, str] | None = None,
    ) -> None:
        self.role: ProcessRole = role
        self.state_dir = state_dir
        self.clock = clock if clock is not None else thread_clock()
        self._monotonic = monotonic
        self._process_time = process_time
        self._own_time = own_time
        self._frames = frames
        self._plugins = dict(plugin_packages() if plugins is None else plugins)
        start = monotonic()
        self.ring = Ring(start)
        self.guard = OverheadGuard(start, 0.0)
        self.recorder = SamplingRecorder(lambda key, seconds: self.ring.credit(self._monotonic(), key, seconds))
        self._keys: dict[Label, BucketKey] = {}
        self._last: dict[int, float] = {}
        self._threads: weakref.WeakValueDictionary[int, threading.Thread] = weakref.WeakValueDictionary()
        self._ticked = False
        self._own_ident: int | None = None
        self._own_start = 0.0
        self._own_last = 0.0
        self._last_tick = start
        self._last_process = process_time()
        self._last_write = start - WRITE_SECONDS
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._previous: ActivityRecorder | None = None
        self.problem: str | None = None

    def _key(self, label: Label) -> BucketKey:
        key = self._keys.get(label)
        if key is None:
            key = self._keys[label] = BucketKey(*label)
        return key

    def _cpu_delta(self, ident: int, cpu: float, worker: threading.Thread | None) -> float:
        # The OS and Python can both recycle ids. Only the same living thread owns its baseline.
        if worker is not None and self._threads.get(ident) is not worker:
            self._last.pop(ident, None)
            self._threads[ident] = worker
        # A thread first seen after the first sample started since the last one.
        last = self._last.get(ident, 0.0 if self._ticked else cpu)
        self._last[ident] = cpu
        return cpu - last

    def tick(self) -> None:
        """Take one sample: each thread's CPU time since the last one, charged to its label or its stack."""
        now = self._monotonic()
        process = self._process_time()
        process_delta = max(0.0, process - self._last_process)
        covered = max(0.0, now - self._last_tick)
        self._last_process, self._last_tick = process, now
        linux = self.clock.reader() if isinstance(self.clock, LinuxClock) else None
        frames = self._frames()
        labels, heads = self.recorder.labels, self.recorder.heads
        work: list[tuple[BucketKey, HeadName | None, float]] = []
        exact = self.clock.precision == "exact"
        busy: list[tuple[BucketKey, HeadName | None]] = []
        attributed = 0.0
        for ident, frame in frames.items():
            if ident == self._own_ident:
                # Its own clock works everywhere, so the sampler's cost is exact even when the rest is estimated.
                own = self._own_time()
                delta = max(0.0, own - self._own_last)
                self._own_last = own
                attributed += delta
                work.append((DIAGNOSTICS, None, delta))
                continue
            label = labels.get(ident)
            if not exact:
                if label is not None or not _waiting(frame):
                    busy.append((self._key(label) if label else attribute(frame, self._plugins), heads.get(ident)))
                continue
            cpu = linux(ident) if linux is not None else self.clock.cpu(ident)
            if cpu is None:
                continue
            delta = self._cpu_delta(ident, cpu, linux.threads[ident] if linux is not None else None)
            if delta <= 0:
                continue
            key = self._key(label) if label is not None else attribute(frame, self._plugins)
            attributed += delta
            work.append((key, heads.get(ident), delta))
        for ident in self._last.keys() - frames.keys():
            del self._last[ident]
        if busy:
            share = max(0.0, process_delta - attributed) / len(busy)
            work.extend((key, head, share) for key, head in busy)
            attributed = max(attributed, process_delta)
        if process_delta > attributed:
            work.append((NATIVE, None, process_delta - attributed))
        self.ring.record(now, work, process_delta, covered)
        self._ticked = True

    def state(self) -> SamplerState:
        """How the sampler runs now."""
        mode = self.guard.mode if self._thread is not None else "off"
        interval = 0 if mode in {"paused", "off"} else round(self.guard.interval * 1000)
        return SamplerState(
            state=mode, interval_ms=interval, overhead_percent=self.guard.percent, precision=self.clock.precision
        )

    def activity(self, facts: ProcessFacts | None = None) -> ProcessActivity:
        """This process's activity now; facts are read cheaply, without children or open files, unless given."""
        now = self._monotonic()
        return ProcessActivity(
            facts=facts or process_facts(self.role, _pid(), peak_rss_mb=own_peak_rss_mb()),
            windows=[self.ring.window(seconds, now) for seconds in WINDOWS],
            sampler=self.state(),
            sampled_at=datetime.now(UTC),
        )

    def write(self) -> None:
        """Write the snapshot; a failure is logged and kept as a problem, never raised into the sampler."""
        try:
            write_snapshot(self.state_dir, self.activity())
        except Exception as exc:  # noqa: BLE001 - the sampler outlives a failed write
            self.problem = f"The activity snapshot could not be written: {type(exc).__name__}."
            log_event(_log, "activity.snapshot.failed", level=logging.WARNING, error=type(exc).__name__)
        else:
            self.problem = None

    def _run(self) -> None:
        self._own_ident = threading.get_ident()
        self._own_start = self._own_last = self._own_time()
        self.tick()  # the baseline: every thread born after it is counted from its start
        while not self._stop.wait(self.guard.interval):
            if self.guard.mode != "paused":
                try:
                    self.tick()
                except Exception:  # noqa: BLE001 - one failed sample never stops the sampler
                    log_event(_log, "activity.sample.failed", level=logging.WARNING, exc_info=True)
            now = self._monotonic()
            if now - self._last_write >= WRITE_SECONDS:
                self._last_write = now
                self.write()
            self.guard.observe(now, self._own_time() - self._own_start)

    def start(self) -> None:
        """Install the recorder and start sampling on a daemon thread."""
        if self._thread is not None:
            return
        self._previous = recorder.install(self.recorder)
        self._thread = threading.Thread(target=self._run, name="hz-activity-sampler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop sampling, put back the recorder before and remove the snapshot."""
        thread, self._thread = self._thread, None
        if thread is None:
            return
        self._stop.set()
        thread.join(timeout=2)
        if self._previous is not None:
            recorder.install(self._previous)
        remove_snapshot(self.state_dir, _pid())


def _pid() -> int:
    return os.getpid()


_running: list[Sampler] = []
"""The sampler of this process while one runs: at most one."""


def running() -> Sampler | None:
    """The sampler of this process, if one runs."""
    return _running[0] if _running else None


@contextlib.contextmanager
def sampling(role: ProcessRole, state_dir: Path, *, enabled: bool) -> Generator[Sampler | None]:
    """Sample this long-lived process while the block runs, unless `[hz] activity_sampling` is off.

    Off, the process still writes one snapshot saying so, so Doctor lists it with its facts.

    Yields:
        The sampler, or None when sampling is off or another sampler already runs here.
    """
    if _running:
        yield None
        return
    if not enabled:
        off = Sampler(role, state_dir, clock=EstimatedClock(), plugins={})
        with contextlib.suppress(Exception):
            write_snapshot(state_dir, off.activity())
        try:
            yield None
        finally:
            remove_snapshot(state_dir, _pid())
        return
    sampler = Sampler(role, state_dir)
    _running.append(sampler)
    sampler.start()
    try:
        yield sampler
    finally:
        _running.clear()
        sampler.stop()


def activity_report(state_dir: Path, *, open_files: bool = False) -> ActivityReport:
    """Every living hz process's activity, this one's taken live when it samples (the operation's one call)."""
    sampler = running()
    live = sampler.activity() if sampler is not None and sampler.state_dir == state_dir else None
    report = read_report(state_dir, open_files=open_files, live=live)
    if sampler is not None and sampler.problem:
        report = report.model_copy(update={"problems": [sampler.problem, *report.problems][:20]})
    if sampler is not None and sampler.clock.precision == "estimated":
        note = "This computer gives no per-thread CPU clock to hz: shares are estimated from the process's CPU time."
        report = report.model_copy(update={"problems": [*report.problems, note][:20]})
    return report
