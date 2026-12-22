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
from typing import Any, ClassVar

import pytest

from heinzel import Config, Document, Documents, Kernel, Module, OperationLet
from heinzel.services.core._activity import Sampler, activity_report, running, sampling
from heinzel.services.core._activity_store import snapshot_path, write_snapshot
from heinzel.spec._activity import ProcessActivity, ProcessFacts, SamplerState
from heinzel.testing import scaled

pytestmark = pytest.mark.integration

BUSY_CPU_SECONDS = 0.6


class Samples:
    """Counts the samples the sampler thread recorded, so a test waits for one instead of for time to pass."""

    def __init__(self, sampler: Sampler, monkeypatch: pytest.MonkeyPatch) -> None:
        self._count = 0
        self._recorded = threading.Condition()
        record = sampler.ring.record

        def counted(*sample: Any) -> None:
            record(*sample)
            with self._recorded:
                self._count += 1
                self._recorded.notify_all()

        monkeypatch.setattr(sampler.ring, "record", counted)

    def wait_for(self, more: int) -> None:
        """Return once the sampler recorded `more` samples from now on."""
        with self._recorded:
            target = self._count + more
            assert self._recorded.wait_for(lambda: self._count >= target, scaled(30)), "the sampler took no sample"


class Busy:
    """A test-only documents adapter that spins on the CPU, then answers once the sampler has seen it.

    The sampler reads the clocks of living threads only: what a thread burns after its last sample and before it ends
    is `native/unattributed`. On a loaded runner the sampler woke so late that this was most of the connector's time.
    The first sample recorded after the spin may have read the clock during it; the second read it afterwards.
    """

    samples: ClassVar[Samples]

    def read(self, ref: str) -> Document:
        start = time.thread_time()
        while time.thread_time() - start < BUSY_CPU_SECONDS:
            sum(range(1000))
        self.samples.wait_for(2)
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


def test_a_busy_connector_is_the_top_bucket_with_its_plugin(
    make_kernel: Callable[..., Kernel], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kernel = _kernel(make_kernel)
    show = next(let for record, let in kernel.lets(OperationLet) if record.qualname == "desk" and let.name == "show")

    with sampling("web", tmp_path, enabled=True) as sampler:
        assert sampler is not None
        assert running() is sampler
        samples = Samples(sampler, monkeypatch)
        monkeypatch.setattr(Busy, "samples", samples, raising=False)
        # Time burned before the first sample is charged to no thread; a real process samples before it serves.
        samples.wait_for(1)
        worker = threading.Thread(target=lambda: kernel.invoke(show, ref="a"))
        worker.start()
        worker.join(scaled(60))
        assert not worker.is_alive()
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
