"""Per-thread CPU clocks, and the estimated path as a first-class result where there is none (ADR 0184)."""

import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.services.core import _activity_clock as clocks
from heinzel.services.core._activity import NATIVE, Sampler
from heinzel.services.core._activity_clock import EstimatedClock, LinuxClock, MachClock, thread_clock
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


def test_a_system_without_a_thread_clock_gets_the_estimated_one() -> None:
    assert isinstance(thread_clock("plan9"), EstimatedClock)


def test_a_missing_mach_library_falls_back_to_the_estimated_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(library: str = "") -> MachClock:
        raise OSError(library)

    monkeypatch.setattr(clocks, "MachClock", missing)

    assert thread_clock("darwin").precision == "estimated"


def test_a_clock_that_cannot_read_this_thread_is_not_trusted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(LinuxClock, "cpu", lambda self, ident: None)

    assert thread_clock("linux").precision == "estimated"


def test_a_missing_library_is_refused(tmp_path: Path) -> None:
    with pytest.raises(OSError):  # noqa: PT011 - the one error thread_clock catches
        MachClock(str(tmp_path / "missing.dylib"))


def test_linux_never_asks_posix_to_dereference_an_expired_handle(monkeypatch: pytest.MonkeyPatch) -> None:
    worker = threading.Thread(target=lambda: None)
    worker.start()
    worker.join()
    assert worker.ident is not None

    def unsafe(ident: int) -> int:
        pytest.fail(f"looked up a stale POSIX handle {ident}")

    monkeypatch.setattr(time, "pthread_getcpuclockid", unsafe, raising=False)
    assert LinuxClock().cpu(worker.ident) is None


def test_linux_clock_samples_native_ids_once_and_tolerates_a_departing_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[int] = []

    def read(clock_id: int) -> float:
        seen.append(clock_id)
        if len(seen) > 1:
            raise ProcessLookupError
        return 2.5

    monkeypatch.setattr(time, "clock_gettime", read)
    sample = LinuxClock().reader()
    assert sample(threading.get_ident()) == 2.5
    assert sample(threading.get_ident()) is None
    assert sample(0) is None
    assert len(seen) == 2
    assert all(clock & 7 == 6 and ~(clock >> 3) == threading.get_native_id() for clock in seen)


@pytest.mark.skipif(sys.platform not in {"darwin", "linux"}, reason="exact thread clocks on macOS and Linux")
def test_the_exact_clock_tells_a_busy_thread_from_a_waiting_one() -> None:
    clock = thread_clock()
    assert clock.precision == "exact"
    stop = threading.Event()

    def busy() -> None:
        while not stop.is_set():
            sum(range(1000))

    workers = [threading.Thread(target=busy), threading.Thread(target=stop.wait)]
    for worker in workers:
        worker.start()
    try:
        before = [clock.cpu(worker.ident or 0) for worker in workers]
        time.sleep(scaled(0.3))
        after = [clock.cpu(worker.ident or 0) for worker in workers]
    finally:
        stop.set()
        for worker in workers:
            worker.join()
    assert None not in before
    assert None not in after
    busy_cpu, waiting_cpu = (b - a for a, b in zip(before, after, strict=True))  # type: ignore[operator]
    assert busy_cpu > 0.05
    assert waiting_cpu < 0.02
    assert clock.cpu(workers[0].ident or 0) is None  # a thread that ended has no clock


def _frame(module: str) -> SimpleNamespace:
    return SimpleNamespace(f_globals={"__name__": module}, f_back=None)


def test_the_estimated_path_shares_process_time_among_threads_that_do_not_wait(tmp_path: Path) -> None:
    state = SimpleNamespace(now=0.0, process=0.0, own=0.0)
    frames = {
        1: _frame("heinzel.kernel._kernel"),
        2: _frame("selectors"),
        3: _frame("heinzel_github._x"),
        4: _frame("x"),
    }
    sampler = Sampler(
        "mcp",
        tmp_path,
        clock=EstimatedClock(),
        monotonic=lambda: state.now,
        process_time=lambda: state.process,
        own_time=lambda: state.own,
        frames=lambda: frames,
        plugins={"heinzel_github": "heinzel-github"},
    )
    sampler._own_ident = 4
    sampler.recorder.labels[3] = ("connector", "github", "heinzel-github")
    state.now, state.process, state.own = 1.0, 0.5, 0.1
    sampler.tick()

    window = sampler.ring.window(60, 1.0)
    shares = {bucket.name: bucket.share for bucket in window.buckets}
    assert shares == {"hz kernel": 0.4, "github": 0.4, "diagnostics (this view)": 0.2}
    assert NATIVE.name not in shares  # estimated: all process time is shared out
    assert sampler.state().precision == "estimated"


def test_the_estimated_path_with_every_thread_waiting_is_native(tmp_path: Path) -> None:
    state = SimpleNamespace(now=0.0, process=0.0)
    sampler = Sampler(
        "web",
        tmp_path,
        clock=EstimatedClock(),
        monotonic=lambda: state.now,
        process_time=lambda: state.process,
        frames=lambda: {1: _frame("threading")},
        plugins={},
    )
    state.now, state.process = 1.0, 0.2
    sampler.tick()

    assert [(b.name, b.share) for b in sampler.ring.window(60, 1.0).buckets] == [(NATIVE.name, 1.0)]


class _Worker:
    ident = 21

    def __init__(self, tid: int) -> None:
        self.native_id = tid
        self.alive = True

    def is_alive(self) -> bool:
        return self.alive


def test_linux_does_not_read_a_replacement_for_a_departed_frame(tmp_path, monkeypatch):
    first, replacement = _Worker(71), _Worker(72)
    registry = [first]
    reads = []
    monkeypatch.setattr(clocks, "threading", SimpleNamespace(enumerate=lambda: registry))
    monkeypatch.setattr(clocks, "time", SimpleNamespace(clock_gettime=reads.append))

    def capture():
        frames = {first.ident: _frame("heinzel.kernel._kernel")}
        first.alive = False
        registry[:] = [replacement]
        return frames

    Sampler("web", tmp_path, clock=LinuxClock(), frames=capture, plugins={}).tick()
    assert reads == []


@pytest.mark.parametrize("old_cpu", [0.125, 0.75])
def test_linux_a_new_thread_does_not_inherit_the_last_threads_cpu(tmp_path, monkeypatch, old_cpu):
    state = SimpleNamespace(now=0.0, process=0.0, cpu=old_cpu)
    registry = [_Worker(71)]
    monkeypatch.setattr(clocks, "threading", SimpleNamespace(enumerate=lambda: registry))
    monkeypatch.setattr(clocks, "time", SimpleNamespace(clock_gettime=lambda _clock: state.cpu))
    sampler = Sampler(
        "web",
        tmp_path,
        clock=LinuxClock(),
        frames=lambda: {21: _frame("heinzel.kernel._kernel")},
        monotonic=lambda: state.now,
        process_time=lambda: state.process,
        plugins={},
    )
    sampler.tick()
    registry[0].alive = False
    registry[:] = [_Worker(71)]  # Even the numeric native thread id may be recycled.
    state.now, state.process, state.cpu = 1.0, 0.5, 0.5
    sampler.tick()
    assert [(b.name, b.share) for b in sampler.ring.window(60, 1.0).buckets] == [("hz kernel", 1.0)]


def test_linux_a_frame_without_a_managed_thread_is_unattributed(tmp_path, monkeypatch):
    state = SimpleNamespace(now=0.0, process=0.0)
    monkeypatch.setattr(clocks, "threading", SimpleNamespace(enumerate=list))
    sampler = Sampler(
        "web",
        tmp_path,
        clock=LinuxClock(),
        frames=lambda: {21: _frame("heinzel.kernel._kernel")},
        monotonic=lambda: state.now,
        process_time=lambda: state.process,
        plugins={},
    )
    state.now, state.process = 1.0, 0.5
    sampler.tick()
    assert [(b.name, b.share) for b in sampler.ring.window(60, 1.0).buckets] == [(NATIVE.name, 1.0)]
