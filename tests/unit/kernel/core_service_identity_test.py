"""Moving core implementations does not duplicate types or shared operation context."""

import pickle

import pytest

from heinzel.kernel import Kernel
from heinzel.kernel import _logging as published_logging
from heinzel.kernel import _notifications as published_notices
from heinzel.kernel import _progress as published_progress
from heinzel.kernel import _prompter as published_prompter
from heinzel.kernel import _telemetry as published_telemetry
from heinzel.kernel._compose import ServiceSet
from heinzel.services.core import _logging as logging_service
from heinzel.services.core import _notifications as notices_service
from heinzel.services.core import _progress as progress_service
from heinzel.services.core import _prompter as prompter_service
from heinzel.spec import _telemetry as telemetry_spec

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("published", "implementation", "model_names"),
    [
        (published_progress, progress_service, ("Progress",)),
        (published_prompter, prompter_service, ("Prompter", "ScriptExhausted", "ScriptedPrompter")),
        (published_logging, logging_service, ("JsonFormatter", "TextFormatter", "Step")),
        (
            published_notices,
            notices_service,
            ("NoticeKind", "Delivery", "NoticeHelper", "CapabilityState", "ResolveWhen", "Notice", "Notifications"),
        ),
        (published_telemetry, telemetry_spec, ("TelemetryEntry", "TelemetryRead", "TelemetryLog")),
    ],
)
def test_core_service_facades_preserve_exports_and_class_metadata(published, implementation, model_names):
    for name in published.__all__:
        assert getattr(published, name) is getattr(implementation, name)
    for name in model_names:
        model = getattr(implementation, name)
        assert model.__module__ == published.__name__
        expected = f"c{published.__name__}\n{name}\np0\n.".encode()
        assert pickle.dumps(model, protocol=0) == expected
        assert pickle.loads(expected) is model  # noqa: S301 - fixed class reference in test


def test_logging_correlation_has_one_scope_across_the_old_and_new_modules():
    assert logging_service.correlation_id() is None
    with published_logging.correlate("outer"):
        assert logging_service.correlation_id() == "outer"
        with logging_service.correlate("inner"):
            assert published_logging.correlation_id() == "inner"
        assert logging_service.correlation_id() == "outer"
    assert published_logging.correlation_id() is None


def test_notification_producer_has_one_scope_across_the_old_and_new_modules():
    assert notices_service.Notifications._current_producer() is None
    with published_notices.notice_producer_scope("heinzel:example"):
        assert notices_service.Notifications._current_producer() == "heinzel:example"
        with notices_service.notice_producer_scope("heinzel:other"):
            assert published_notices.Notifications._current_producer() == "heinzel:other"
        assert notices_service.Notifications._current_producer() == "heinzel:example"
    assert published_notices.Notifications._current_producer() is None


@pytest.mark.parametrize("kind", [progress_service.Progress, prompter_service.Prompter])
def test_interaction_services_keep_per_kernel_defaults_and_host_override_lifetimes(settings, kind):
    created = []

    def factory():
        instance = kind()
        created.append(instance)
        return instance

    defaults = [Kernel(settings), Kernel(settings)]
    assert defaults[0].resolve(kind) is not defaults[1].resolve(kind)
    services = ServiceSet(factories={kind: factory})
    first = Kernel(settings, services=services)
    second = Kernel(settings, services=services)
    assert created == []
    original = first.resolve(kind)
    assert first.resolve(kind) is original
    assert second.resolve(kind) is not original
    replacement = kind()
    first.bind(kind, replacement)
    assert first.resolve(kind) is replacement
    assert len(created) == 2
    supplied = kind()
    explicit = Kernel(settings, services=ServiceSet(instances={kind: supplied}, factories={kind: factory}))
    assert explicit.resolve(kind) is supplied
    assert len(created) == 2


def test_moved_prompter_preserves_secret_boundary_and_answer_isolation():
    prompt = prompter_service.ScriptedPrompter(["example-secret"])
    prompt.presets = {"token": "must-not-be-used"}
    with pytest.raises(ValueError, match="secrets are never keyed"):
        prompt.text("Token", key="token")
    assert prompt.secret("Token") == "example-secret"
    assert prompt.answered == {}
    assert all("example-secret" not in line for line in prompt.transcript)
    prompt.answered["role"] = "reader"
    assert published_prompter.Prompter().answered == {}
