"""Labels and synthetic stacks decide which bucket a thread's CPU time goes to (ADR 0184)."""

import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.services.core import _activity_recorder as activity
from heinzel.services.core._activity import (
    DIAGNOSTICS,
    NATIVE,
    Frame,
    Sampler,
    SamplingRecorder,
    attribute,
)
from heinzel.spec._activity import BucketKey, Precision

pytestmark = pytest.mark.unit

PLUGINS = {"heinzel_github": "heinzel-github"}


def stack(*modules: str) -> Frame:
    """A synthetic stack, outermost module first; the innermost frame is returned, as `sys._current_frames` does."""
    frame: Frame | None = None
    for module in modules:
        frame = SimpleNamespace(f_globals={"__name__": module}, f_back=frame)
    assert frame is not None
    return frame


@pytest.mark.parametrize(
    ("modules", "expected"),
    [
        (("threading", "heinzel.kernel._kernel", "json.decoder"), BucketKey("internal", "hz kernel")),
        (("heinzel.heads.web._serve", "uvicorn.server", "asyncio.base_events"), BucketKey("internal", "hz heads.web")),
        (
            ("heinzel.kernel._kernel", "heinzel.modules.system.daemon._service", "re"),
            BucketKey("internal", "hz modules.system.daemon"),
        ),
        (
            ("heinzel.kernel._kernel", "heinzel_github._client", "httpx._client"),
            BucketKey("internal", "heinzel_github", "heinzel-github"),
        ),
        (("threading", "concurrent.futures.thread", "numpy.linalg"), BucketKey("library", "library numpy")),
        ((), BucketKey("library", "library python")),
    ],
)
def test_an_unlabelled_thread_goes_to_its_first_hz_or_plugin_module(
    modules: tuple[str, ...], expected: BucketKey
) -> None:
    assert attribute(stack(*modules) if modules else None, PLUGINS) == expected


def test_only_the_module_name_is_kept_of_a_frame() -> None:
    frame = SimpleNamespace(
        f_globals={"__name__": "heinzel.services.core._x", "secret": "token", "__file__": "/home/someone/x.py"},
        f_back=None,
    )

    assert attribute(frame, {}) == BucketKey("internal", "hz services.core")


@pytest.fixture
def recorder() -> SamplingRecorder:
    return SamplingRecorder(lambda key, seconds: None)


def test_a_label_is_set_for_the_block_and_the_one_before_comes_back(recorder: SamplingRecorder) -> None:
    me = threading.get_ident()
    with recorder.label("operation", "system.doctor"):
        with recorder.label("connector", "github", "heinzel-github"):
            assert recorder.labels[me] == ("connector", "github", "heinzel-github")
        assert recorder.labels[me] == ("operation", "system.doctor", None)
    assert me not in recorder.labels


def test_a_label_is_restored_when_the_block_fails(recorder: SamplingRecorder) -> None:
    with pytest.raises(RuntimeError), recorder.head("mcp"):
        raise RuntimeError

    assert threading.get_ident() not in recorder.heads


def test_a_jobs_operation_keeps_the_job_and_gives_it_the_plugin(recorder: SamplingRecorder) -> None:
    me = threading.get_ident()
    with recorder.label("job", "github:sync"), recorder.label("operation", "github", "heinzel-github"):
        assert recorder.labels[me] == ("job", "github:sync", "heinzel-github")
        with recorder.label("connector", "github", "heinzel-github"):
            assert recorder.labels[me][0] == "connector"


def test_labels_are_per_thread(recorder: SamplingRecorder) -> None:
    seen: list[object] = []
    with recorder.label("operation", "here"):
        thread = threading.Thread(target=lambda: seen.append(recorder.labels.get(threading.get_ident())))
        thread.start()
        thread.join()
    assert seen == [None]


def test_kernel_operation_owner_names_module_and_plugin() -> None:
    recorder = SamplingRecorder(lambda key, seconds: None)
    previous = activity.install(recorder)
    try:
        with activity.operation("heinzel-github:github.issues"):
            assert recorder.labels[threading.get_ident()] == ("operation", "github.issues", "heinzel-github")
        with activity.operation("heinzel:system.doctor"):
            assert recorder.labels[threading.get_ident()] == ("operation", "system.doctor", None)
        with activity.operation(None):
            assert threading.get_ident() not in recorder.labels
    finally:
        activity.install(previous)


class FakeClock:
    """Per-thread CPU seconds the test sets."""

    precision: Precision = "exact"

    def __init__(self) -> None:
        self.cpu_of: dict[int, float] = {}

    def cpu(self, ident: int) -> float | None:
        return self.cpu_of.get(ident)


class Fakes:
    def __init__(self) -> None:
        self.now = 0.0
        self.process = 0.0
        self.own = 0.0
        self.frames: dict[int, Frame] = {}


@pytest.fixture
def fakes() -> Fakes:
    return Fakes()


@pytest.fixture
def sampler(fakes: Fakes, tmp_path: Path) -> tuple[Sampler, FakeClock]:
    clock = FakeClock()
    sampler = Sampler(
        "web",
        tmp_path,
        clock=clock,
        monotonic=lambda: fakes.now,
        process_time=lambda: fakes.process,
        own_time=lambda: fakes.own,
        frames=lambda: fakes.frames,
        plugins=PLUGINS,
    )
    return sampler, clock


def test_cpu_deltas_go_to_labels_stacks_native_and_the_sampler_itself(
    sampler: tuple[Sampler, FakeClock], fakes: Fakes
) -> None:
    run, clock = sampler
    busy, loop, idle, own = 11, 12, 13, 14
    run._own_ident = own
    fakes.frames = {
        busy: stack("heinzel.kernel._kernel"),
        loop: stack("asyncio.base_events", "heinzel_github._poll"),
        idle: stack("threading"),
        own: stack("heinzel.services.core._activity"),
    }
    clock.cpu_of = {busy: 1.0, loop: 1.0, idle: 1.0}
    run.tick()  # first look: nothing to charge yet

    run.recorder.labels[busy] = ("connector", "github", "heinzel-github")
    run.recorder.heads[busy] = "mcp"
    fakes.now, fakes.process, fakes.own = 1.0, 0.7, 0.01
    clock.cpu_of = {busy: 1.4, loop: 1.1, idle: 1.0}
    run.tick()

    window = run.ring.window(60, 1.0)
    shares = {(bucket.kind, bucket.name, bucket.plugin): bucket.share for bucket in window.buckets}
    assert shares == {
        ("connector", "github", "heinzel-github"): pytest.approx(0.4 / 0.7, abs=1e-3),
        ("native", NATIVE.name, None): pytest.approx(0.19 / 0.7, abs=1e-3),
        ("internal", "heinzel_github", "heinzel-github"): pytest.approx(0.1 / 0.7, abs=1e-3),
        ("internal", DIAGNOSTICS.name, None): pytest.approx(0.01 / 0.7, abs=1e-3),
    }
    assert [head.head for head in window.heads] == ["mcp"]
    assert window.heads[0].share == pytest.approx(0.4 / 0.7, abs=1e-3)
    assert window.cpu_percent == 70


def test_a_thread_that_ended_is_forgotten(sampler: tuple[Sampler, FakeClock], fakes: Fakes) -> None:
    run, clock = sampler
    fakes.frames = {21: stack("heinzel.kernel._kernel")}
    clock.cpu_of = {21: 5.0}
    run.tick()
    fakes.frames = {}
    run.tick()

    assert run._last == {}


def test_a_thread_born_between_samples_is_counted_from_its_start(
    sampler: tuple[Sampler, FakeClock], fakes: Fakes
) -> None:
    run, clock = sampler
    fakes.frames = {31: stack("heinzel.kernel._kernel")}
    clock.cpu_of = {31: 9.0}
    run.tick()  # the baseline: a thread already running is counted only from here
    fakes.frames[32] = stack("heinzel.kernel._kernel")
    clock.cpu_of = {31: 9.0, 32: 0.25}
    fakes.now, fakes.process = 1.0, 0.25
    run.tick()

    assert [(b.name, b.share) for b in run.ring.window(60, 1.0).buckets] == [("hz kernel", 1.0)]
