"""Notification replacement parity through independent fixture invocation backends."""

from datetime import UTC, datetime

import pytest

from heinzel import Module, NoticeKind, Notifications, OperationLet
from heinzel.modules.system.notify import NotifyService, NotifySettings
from heinzel.modules.system.notify._native import Native
from heinzel.testing.heads import FakeKernel, RealKernelFixture

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("backend", [FakeKernel, RealKernelFixture])
@pytest.mark.parametrize("ambiguous", [False, True])
@pytest.mark.parametrize("job", [False, True])
def test_replacement_uses_only_unique_callback_owners(settings, backend, ambiguous, job):
    def no_native(*args, **kwargs):
        pytest.fail("Native notifications must never run")

    service = NotifyService(
        settings,
        NotifySettings(native=False, working_hours=False),
        {},
        clock=lambda: datetime(2026, 11, 25, 12, tzinfo=UTC),
        notifier=Native("stub", "/unused", detail="test stub", runner=no_native),
    )
    module = Module("forecast", "Forecast fixture.")

    def report(notifications: Notifications, key: str):
        """Record the latest forecast."""
        return notifications.emit(
            NoticeKind.PLUGIN,
            "Forecast",
            route="/",
            command="hz forecast",
            key=key,
            replaces="forecast:Berlin",
            urgent=True,
        )

    if job:
        module.job(schedule="*/5 * * * *")(report)
    else:
        module.operation(report)
    declarations = {"forecast": module.lets}
    if ambiguous:
        declarations["duplicate"] = module.lets
    outer = Module("outer", "Nested invocation fixture.")

    @outer.operation
    def nested():
        """Invoke a nested producer and then resume the outer producer."""
        first = kernel.call(report, key="first")
        second = kernel.call(report, key="second")
        restored = report(service, "outer")
        return first, second, restored

    declarations["outer"] = outer.lets
    kernel = backend(settings=settings, lets=declarations, services={Notifications: service})
    operation = next(item for item in outer.lets if isinstance(item, OperationLet))
    first, second, restored = kernel.invoke(operation)
    assert first is not None
    assert second is not None
    assert restored is not None
    assert first.id != second.id
    expected = None if ambiguous else "head-fixture:forecast"
    assert first.producer == second.producer == expected
    assert first.replaces == second.replaces == (None if ambiguous else "forecast:Berlin")
    history = {notice.id: notice for notice in service.store.read()}
    assert (history[first.id].resolved_at is not None) is (not ambiguous)
    assert history[second.id].resolved_at is None
    assert restored.producer == "head-fixture:outer"
    assert history[restored.id].resolved_at is None
    unowned = report(service, "outside")
    assert unowned is not None
    assert unowned.producer is None
    assert unowned.replaces is None
