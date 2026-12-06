"""Label sites reach whichever recorder is installed, and the default one does nothing (ADR 0184)."""

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager

import pytest

from heinzel.services.core import _activity_recorder as activity
from heinzel.spec._activity import ActivityRecorder, BucketKey, BucketKind, HeadName

pytestmark = pytest.mark.unit


class _Recording:
    def __init__(self) -> None:
        self.events: list[tuple[str, ...]] = []

    @contextmanager
    def _span(self, *what: str) -> Iterator[None]:
        self.events.append(("enter", *what))
        yield
        self.events.append(("exit", *what))

    def label(self, kind: BucketKind, name: str, plugin: str | None = None) -> AbstractContextManager[None]:
        return self._span(kind, name, plugin or "")

    def head(self, name: HeadName) -> AbstractContextManager[None]:
        return self._span("head", name)

    def credit(self, bucket: BucketKey, cpu_seconds: float) -> None:
        self.events.append(("credit", bucket.kind, bucket.name, str(cpu_seconds)))


@pytest.fixture
def recording() -> Iterator[_Recording]:
    recorder = _Recording()
    previous = activity.install(recorder)
    yield recorder
    activity.install(previous)


def test_the_default_recorder_does_nothing() -> None:
    assert isinstance(activity.recorder(), activity.NullRecorder)
    with activity.label("connector", "github", plugin="heinzel-github"), activity.head("mcp"), activity.head("rest"):
        activity.credit(BucketKey("job", "org:calendar-reminders"), 0.5)


def test_label_sites_reach_the_installed_recorder(recording: _Recording) -> None:
    with activity.head("rest"), activity.label("operation", "system.doctor", None):
        activity.credit(BucketKey("job", "org:digest"), 1.25)

    assert recording.events == [
        ("enter", "head", "rest"),
        ("enter", "operation", "system.doctor", ""),
        ("credit", "job", "org:digest", "1.25"),
        ("exit", "operation", "system.doctor", ""),
        ("exit", "head", "rest"),
    ]


def test_install_returns_the_recorder_it_replaces() -> None:
    first: ActivityRecorder = _Recording()
    previous = activity.install(first)
    try:
        assert activity.install(previous) is first
    finally:
        activity.install(previous)
    assert activity.recorder() is previous
