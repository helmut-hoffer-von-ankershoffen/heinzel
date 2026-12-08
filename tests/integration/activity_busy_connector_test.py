"""A connector that keeps the CPU busy is the top bucket of the process, under its plugin (ADR 0184).

The real sampler thread, the real per-thread clock, the kernel's label sites and the snapshot a Doctor reads.
"""

import os
import stat
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from heinzel import Config, Document, Documents, Kernel, Module, OperationLet
from heinzel.services.core._activity import Sampler, activity_report, running, sampling
from heinzel.services.core._activity_store import snapshot_path, write_snapshot
from heinzel.spec._activity import ProcessActivity, ProcessFacts, SamplerState
from heinzel.testing import scaled

pytestmark = pytest.mark.integration

BUSY_CPU_SECONDS = 0.6


class Busy:
    """A test-only documents adapter that spins on the CPU before it answers."""

    def read(self, ref: str) -> Document:
        start = time.thread_time()
        while time.thread_time() - start < BUSY_CPU_SECONDS:
            sum(range(1000))
        return Document(ref=ref, title="busy", text="")


def connectors() -> Module:
    module = Module("spinner", "Provides a busy documents adapter for tests.")
    module.provides("documents", modes={"read"}, hosts=["busy.example.test"], name="busy")(Busy)
    return module


def readers() -> Module:
    module = Module("desk", "Reads documents.", requires=["documents:read"])

    @module.operation
    def show(documents: Documents, ref: str) -> Document:
        """Read one document."""
        return documents.read(ref)

    return module


def _kernel(make_kernel: Callable[..., Kernel]) -> Kernel:
    return make_kernel(
        spinner=connectors(), desk=readers(), config=Config(files=(), data={"capabilities": {"documents": ["busy"]}})
    )


def _wait_for_the_baseline(sampler: Sampler) -> None:
    """Return once the sampler thread took its first sample.

    Time a thread burns before that sample is charged to no thread, so it lands in `native/unattributed`. On a loaded
    runner the sampler thread started late, the connector had spun for most of its time by then, and the native bucket
    outranked it. A real process starts its sampler before it serves anything.
    """
    deadline = time.monotonic() + scaled(30)
    while not any(window.covered_seconds > 0 for window in sampler.activity().windows):
        assert time.monotonic() < deadline, "the sampler took no first sample"
        time.sleep(scaled(0.01))


def test_a_busy_connector_is_the_top_bucket_with_its_plugin(make_kernel: Callable[..., Kernel], tmp_path: Path) -> None:
    kernel = _kernel(make_kernel)
    show = next(let for record, let in kernel.lets(OperationLet) if record.qualname == "desk" and let.name == "show")

    with sampling("web", tmp_path, enabled=True) as sampler:
        assert sampler is not None
        assert running() is sampler
        _wait_for_the_baseline(sampler)
        worker = threading.Thread(target=lambda: kernel.invoke(show, ref="a"))
        worker.start()
        worker.join(scaled(30))
        time.sleep(scaled(0.3))  # the next samples
        sampler.write()
        path = snapshot_path(tmp_path, os.getpid())
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        report = activity_report(tmp_path)

    assert not path.exists()  # a stopped process leaves no snapshot
    assert running() is None
    [process] = report.processes
    assert process.facts.pid == os.getpid()
    assert process.facts.role == "web"
    assert process.sampler.state == "running"
    minute = next(window for window in process.windows if window.seconds == 60)
    top = minute.buckets[0]
    assert (top.kind, top.name, top.plugin) == ("connector", "busy", "heinzel-test")
    assert top.cpu_percent > 0
    if process.sampler.precision == "exact":
        assert top.share > 0.6
    assert 0 < minute.covered_seconds <= 60


def test_switched_off_the_process_says_so_and_nothing_is_sampled(tmp_path: Path) -> None:
    with sampling("mcp", tmp_path, enabled=False) as sampler:
        assert sampler is None
        report = activity_report(tmp_path)

    [process] = report.processes
    assert (process.sampler.state, process.sampler.interval_ms, process.windows[0].buckets) == ("off", 0, [])
    assert not snapshot_path(tmp_path, os.getpid()).exists()


def test_a_snapshot_of_a_process_that_is_gone_is_dropped(tmp_path: Path) -> None:
    reused = ProcessActivity(
        facts=ProcessFacts(
            role="daemon",
            name="hz",
            pid=os.getpid(),  # alive, but started at another time: the PID was reused
            started_at=datetime(2001, 1, 1, tzinfo=UTC),
            uptime_seconds=1,
            threads=1,
            children=0,
            rss_mb=1,
        ),
        sampler=SamplerState(state="running", interval_ms=100, overhead_percent=0, precision="exact"),
        sampled_at=datetime(2001, 1, 1, tzinfo=UTC),
    )
    write_snapshot(tmp_path, reused)

    report = activity_report(tmp_path)

    assert report.processes == []
    assert report.problems == []
    assert not snapshot_path(tmp_path, os.getpid()).exists()
